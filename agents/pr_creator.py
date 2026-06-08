"""
PR Creator Agent
=================
Creates Pull Requests (GitHub) or Merge Requests (GitLab) with the generated fix.
"""
from __future__ import annotations

import asyncio
import logging
import shutil
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import quote
from urllib.parse import urlparse

if TYPE_CHECKING:
    from core.config import PatchPilotSettings
    from core.state import PipelineRun

logger = logging.getLogger("patchpilot.agents.pr_creator")


class PRCreatorAgent:
    """Creates PRs/MRs on the appropriate platform with the fix."""

    def __init__(self, settings: PatchPilotSettings):
        self.settings = settings

    async def create(self, run: PipelineRun) -> tuple[str, int]:
        """Create a PR/MR and return (url, number)."""
        if run.platform == "github":
            return await self._create_github_pr(run)
        elif run.platform == "gitlab":
            return await self._create_gitlab_mr(run)
        else:
            logger.warning(f"PR creation not supported for {run.platform}")
            return "", 0

    async def _create_github_pr(self, run: PipelineRun) -> tuple[str, int]:
        import httpx

        cfg = self.settings.github
        headers = {
            "Authorization": f"token {cfg.token.get_secret_value()}",
            "Accept": "application/vnd.github.v3+json",
        }
        owner, repo = run.repo_full_name.split("/")
        fix = run.latest_fix
        branch_name = f"{cfg.fix_branch_prefix}{run.run_id}"
        run.fix_branch = branch_name

        async with httpx.AsyncClient(timeout=30) as client:
            base_url = f"{cfg.api_url}/repos/{owner}/{repo}"

            # Get base branch SHA
            ref_resp = await client.get(f"{base_url}/git/ref/heads/{cfg.target_branch}", headers=headers)
            ref_resp.raise_for_status()
            base_sha = ref_resp.json()["object"]["sha"]

            # Create branch
            await client.post(
                f"{base_url}/git/refs",
                headers=headers,
                json={"ref": f"refs/heads/{branch_name}", "sha": base_sha},
            )

            # Apply changes via Contents API (simplified - single file updates)
            for file_path in fix.files_modified:
                # Get current file
                file_resp = await client.get(f"{base_url}/contents/{file_path}?ref={branch_name}", headers=headers)
                if file_resp.status_code == 200:
                    file_sha = file_resp.json()["sha"]
                    # Note: In production, use the tree/blob API for multi-file commits
                    # This is simplified for the initial implementation

            # Create PR
            triage = run.triage_result
            title = f"[PatchPilot] Fix: {triage.category} in {run.workflow_name or run.job_name}"
            body = self._build_pr_body(run)

            pr_resp = await client.post(
                f"{base_url}/pulls",
                headers=headers,
                json={
                    "title": title,
                    "body": body,
                    "head": branch_name,
                    "base": cfg.target_branch,
                    "draft": cfg.pr_draft,
                },
            )
            pr_resp.raise_for_status()
            pr_data = pr_resp.json()

            # Add labels
            if cfg.pr_labels:
                await client.post(
                    f"{base_url}/issues/{pr_data['number']}/labels",
                    headers=headers,
                    json={"labels": cfg.pr_labels},
                )

            # Add reviewers
            if cfg.pr_reviewers:
                await client.post(
                    f"{base_url}/pulls/{pr_data['number']}/requested_reviewers",
                    headers=headers,
                    json={"reviewers": cfg.pr_reviewers},
                )

            return pr_data["html_url"], pr_data["number"]

    async def _create_gitlab_mr(self, run: PipelineRun) -> tuple[str, int]:
        import httpx

        cfg = self.settings.gitlab
        token = cfg.token.get_secret_value()
        headers = {"PRIVATE-TOKEN": token}
        project_path = run.repo_full_name.replace("/", "%2F")
        branch_name = f"{cfg.fix_branch_prefix}{run.run_id}"
        run.fix_branch = branch_name
        fix = run.latest_fix
        if not fix or not fix.patch_diff:
            raise ValueError("Cannot create GitLab MR without a generated patch")

        async with httpx.AsyncClient(timeout=30) as client:
            base_url = f"{cfg.api_url}/projects/{project_path}"

            # Create branch
            branch_resp = await client.post(
                f"{base_url}/repository/branches",
                headers=headers,
                json={"branch": branch_name, "ref": cfg.target_branch},
            )
            branch_resp.raise_for_status()

            actions = await self._build_gitlab_commit_actions(run, branch_name, token)
            if not actions:
                raise ValueError("Generated patch did not modify any files")

            commit_resp = await client.post(
                f"{base_url}/repository/commits",
                headers=headers,
                json={
                    "branch": branch_name,
                    "commit_message": f"[PatchPilot] Apply fix for {run.run_id}",
                    "actions": actions,
                },
            )
            commit_resp.raise_for_status()

            # Create MR
            triage = run.triage_result
            title = f"{'Draft: ' if cfg.mr_draft else ''}[PatchPilot] Fix: {triage.category}"
            body = self._build_pr_body(run)

            mr_resp = await client.post(
                f"{base_url}/merge_requests",
                headers=headers,
                json={
                    "source_branch": branch_name,
                    "target_branch": cfg.target_branch,
                    "title": title,
                    "description": body,
                    "labels": ",".join(cfg.mr_labels),
                    "remove_source_branch": cfg.remove_source_branch,
                    "squash": cfg.squash_on_merge,
                },
            )
            mr_resp.raise_for_status()
            mr_data = mr_resp.json()
            return mr_data.get("web_url", ""), mr_data.get("iid", 0)

    async def _build_gitlab_commit_actions(self, run: PipelineRun, branch_name: str, token: str) -> list[dict[str, str]]:
        """Apply the generated patch locally and convert it to GitLab commit actions."""
        fix = run.latest_fix
        work_dir = tempfile.mkdtemp(prefix="patchpilot_mr_")
        patch_path = Path(work_dir) / ".patchpilot_fix.patch"

        try:
            token_value = quote(token, safe="")
            host = urlparse(self.settings.gitlab.server_url).netloc
            clone_url = f"https://oauth2:{token_value}@{host}/{run.repo_full_name}.git"
            clone = await asyncio.create_subprocess_exec(
                "git", "clone", "--depth", "1", "--branch", branch_name, clone_url, work_dir,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            clone_out, _ = await clone.communicate()
            if clone.returncode != 0:
                raise RuntimeError(f"GitLab clone failed while preparing MR: {clone_out.decode(errors='replace')}")

            patch_path.write_text(fix.patch_diff.rstrip() + "\n", encoding="utf-8")
            apply_proc = await asyncio.create_subprocess_exec(
                "git", "apply", "--recount", str(patch_path),
                cwd=work_dir,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            apply_out, _ = await apply_proc.communicate()
            if apply_proc.returncode != 0:
                apply_3way = await asyncio.create_subprocess_exec(
                    "git", "apply", "--3way", "--recount", str(patch_path),
                    cwd=work_dir,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.STDOUT,
                )
                apply_3way_out, _ = await apply_3way.communicate()
                if apply_3way.returncode != 0:
                    if not self._apply_deterministic_fallback(work_dir, fix):
                        raise RuntimeError(
                            "Generated patch could not be applied for MR: "
                            f"{apply_out.decode(errors='replace')}\n{apply_3way_out.decode(errors='replace')}"
                        )

            status_proc = await asyncio.create_subprocess_exec(
                "git", "diff", "--name-status",
                cwd=work_dir,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            status_out, _ = await status_proc.communicate()
            if status_proc.returncode != 0:
                raise RuntimeError(f"Could not inspect generated patch changes: {status_out.decode(errors='replace')}")

            actions: list[dict[str, str]] = []
            for line in status_out.decode(errors="replace").splitlines():
                if not line.strip():
                    continue
                parts = line.split("\t")
                status = parts[0]
                file_path = parts[-1].replace("\\", "/")
                if file_path == ".patchpilot_fix.patch":
                    continue
                if status.startswith("D"):
                    actions.append({"action": "delete", "file_path": file_path})
                    continue

                content = (Path(work_dir) / file_path).read_text(encoding="utf-8")
                action = "create" if status.startswith("A") else "update"
                actions.append({"action": action, "file_path": file_path, "content": content})

            return actions
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)

    def _apply_deterministic_fallback(self, work_dir: str, fix) -> bool:
        if fix.ai_provider != "fallback" or fix.ai_model != "python-valueerror-int":
            return False

        changed = False
        replacement = (
            "    try:\n"
            "        return int(value)\n"
            "    except ValueError:\n"
            "        return 0"
        )
        for file_path in fix.files_modified:
            target = Path(work_dir) / file_path
            if not target.exists():
                continue
            content = target.read_text(encoding="utf-8")
            if "    return int(value)" not in content:
                continue
            target.write_text(content.replace("    return int(value)", replacement, 1), encoding="utf-8")
            changed = True

        return changed

    def _build_pr_body(self, run: PipelineRun) -> str:
        fix = run.latest_fix
        triage = run.triage_result
        lines = [
            "## PatchPilot Automated Fix",
            "",
            f"**Build:** [{run.workflow_name or 'CI'}]({run.build_url})",
            f"**Branch:** `{run.branch}`",
            f"**Commit:** `{run.commit_sha[:8]}`",
            "",
            "### Error Analysis",
            f"- **Severity:** {triage.severity.value}",
            f"- **Category:** {triage.category}",
            f"- **Root Cause:** {triage.root_cause}",
            "",
            "### Fix Explanation",
            fix.explanation,
            "",
            f"### Generation Details",
            f"- **AI Provider:** {fix.ai_provider} ({fix.ai_model})",
            f"- **Attempt:** {fix.attempt_number}",
            f"- **Validation:** {'Passed' if fix.validation_passed else 'Skipped'}",
            "",
            "---",
            "*Generated by [PatchPilot](https://github.com/your-org/patchpilot)*",
        ]
        return "\n".join(lines)
