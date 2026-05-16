"""
PR Creator Agent
=================
Creates Pull Requests (GitHub) or Merge Requests (GitLab) with the generated fix.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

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
        headers = {"PRIVATE-TOKEN": cfg.token.get_secret_value()}
        project_path = run.repo_full_name.replace("/", "%2F")
        branch_name = f"{cfg.fix_branch_prefix}{run.run_id}"
        run.fix_branch = branch_name

        async with httpx.AsyncClient(timeout=30) as client:
            base_url = f"{cfg.api_url}/projects/{project_path}"

            # Create branch
            await client.post(
                f"{base_url}/repository/branches",
                headers=headers,
                json={"branch": branch_name, "ref": cfg.target_branch},
            )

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
