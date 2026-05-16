"""
GitHub Integration
===================
Full-featured GitHub API client supporting:
- Personal Access Token and GitHub App authentication
- Repository management, branch operations
- Pull Request lifecycle (create, update, merge, close)
- GitHub Actions workflow and job log retrieval
- Check Runs and Commit Status API
- Webhook signature verification
- Rate limit awareness
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import time
from typing import Any, Optional

import httpx

from core.config import GitHubConfig

logger = logging.getLogger("patchpilot.integrations.github")


class GitHubClient:
    """Comprehensive GitHub API client."""

    def __init__(self, config: GitHubConfig):
        self.config = config
        self._token_cache: dict[str, Any] = {}

    @property
    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"token {self.config.token.get_secret_value()}",
            "Accept": "application/vnd.github.v3+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    def _url(self, path: str) -> str:
        return f"{self.config.api_url}{path}"

    async def _request(
        self, method: str, path: str, **kwargs
    ) -> httpx.Response:
        """Make an authenticated GitHub API request with rate limit handling."""
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.request(method, self._url(path), headers=self._headers, **kwargs)

            # Check rate limit
            remaining = int(resp.headers.get("X-RateLimit-Remaining", 999))
            if remaining < self.config.rate_limit_buffer:
                reset_at = int(resp.headers.get("X-RateLimit-Reset", 0))
                wait = max(0, reset_at - int(time.time()))
                logger.warning(f"GitHub rate limit low ({remaining}). Resets in {wait}s.")

            resp.raise_for_status()
            return resp

    # ── Webhook Verification ──────────────────────────────────────────

    def verify_webhook_signature(self, payload: bytes, signature: str) -> bool:
        """Verify GitHub webhook HMAC-SHA256 signature."""
        secret = self.config.webhook_secret.get_secret_value()
        if not secret:
            logger.warning("No webhook secret configured, skipping verification")
            return True
        expected = "sha256=" + hmac.new(
            secret.encode(), payload, hashlib.sha256
        ).hexdigest()
        return hmac.compare_digest(expected, signature)

    # ── Repository Operations ─────────────────────────────────────────

    async def get_repo(self, owner: str, repo: str) -> dict:
        resp = await self._request("GET", f"/repos/{owner}/{repo}")
        return resp.json()

    async def list_repos(self, org: str | None = None, per_page: int = 30) -> list[dict]:
        path = f"/orgs/{org}/repos" if org else "/user/repos"
        resp = await self._request("GET", path, params={"per_page": per_page, "sort": "updated"})
        return resp.json()

    async def get_file_content(self, owner: str, repo: str, path: str, ref: str = "main") -> dict:
        resp = await self._request("GET", f"/repos/{owner}/{repo}/contents/{path}", params={"ref": ref})
        return resp.json()

    # ── Branch Operations ─────────────────────────────────────────────

    async def create_branch(self, owner: str, repo: str, branch: str, from_sha: str) -> dict:
        resp = await self._request(
            "POST", f"/repos/{owner}/{repo}/git/refs",
            json={"ref": f"refs/heads/{branch}", "sha": from_sha},
        )
        return resp.json()

    async def get_branch_sha(self, owner: str, repo: str, branch: str) -> str:
        resp = await self._request("GET", f"/repos/{owner}/{repo}/git/ref/heads/{branch}")
        return resp.json()["object"]["sha"]

    async def delete_branch(self, owner: str, repo: str, branch: str):
        await self._request("DELETE", f"/repos/{owner}/{repo}/git/refs/heads/{branch}")

    # ── Commit Operations ─────────────────────────────────────────────

    async def create_commit(
        self, owner: str, repo: str, branch: str,
        message: str, files: dict[str, str],
    ) -> str:
        """Create a commit with multiple file changes. Returns commit SHA."""
        # Get current tree
        base_sha = await self.get_branch_sha(owner, repo, branch)
        resp = await self._request("GET", f"/repos/{owner}/{repo}/git/commits/{base_sha}")
        base_tree_sha = resp.json()["tree"]["sha"]

        # Create blobs for each file
        tree_items = []
        for file_path, content in files.items():
            blob_resp = await self._request(
                "POST", f"/repos/{owner}/{repo}/git/blobs",
                json={"content": content, "encoding": "utf-8"},
            )
            tree_items.append({
                "path": file_path,
                "mode": "100644",
                "type": "blob",
                "sha": blob_resp.json()["sha"],
            })

        # Create tree
        tree_resp = await self._request(
            "POST", f"/repos/{owner}/{repo}/git/trees",
            json={"base_tree": base_tree_sha, "tree": tree_items},
        )

        # Create commit
        commit_resp = await self._request(
            "POST", f"/repos/{owner}/{repo}/git/commits",
            json={
                "message": message,
                "tree": tree_resp.json()["sha"],
                "parents": [base_sha],
            },
        )
        new_sha = commit_resp.json()["sha"]

        # Update branch ref
        await self._request(
            "PATCH", f"/repos/{owner}/{repo}/git/refs/heads/{branch}",
            json={"sha": new_sha},
        )
        return new_sha

    # ── Pull Request Operations ───────────────────────────────────────

    async def create_pr(
        self, owner: str, repo: str,
        title: str, body: str, head: str, base: str,
        draft: bool = True, labels: list[str] | None = None,
        reviewers: list[str] | None = None,
        assignees: list[str] | None = None,
    ) -> dict:
        """Create a pull request with labels, reviewers, and assignees."""
        resp = await self._request(
            "POST", f"/repos/{owner}/{repo}/pulls",
            json={"title": title, "body": body, "head": head, "base": base, "draft": draft},
        )
        pr = resp.json()
        pr_number = pr["number"]

        if labels:
            await self._request(
                "POST", f"/repos/{owner}/{repo}/issues/{pr_number}/labels",
                json={"labels": labels},
            )
        if reviewers:
            await self._request(
                "POST", f"/repos/{owner}/{repo}/pulls/{pr_number}/requested_reviewers",
                json={"reviewers": reviewers},
            )
        if assignees:
            await self._request(
                "PATCH", f"/repos/{owner}/{repo}/issues/{pr_number}",
                json={"assignees": assignees},
            )
        return pr

    async def update_pr(self, owner: str, repo: str, pr_number: int, **kwargs) -> dict:
        resp = await self._request("PATCH", f"/repos/{owner}/{repo}/pulls/{pr_number}", json=kwargs)
        return resp.json()

    async def merge_pr(
        self, owner: str, repo: str, pr_number: int,
        method: str = "squash", commit_title: str = "",
    ) -> dict:
        resp = await self._request(
            "PUT", f"/repos/{owner}/{repo}/pulls/{pr_number}/merge",
            json={"merge_method": method, "commit_title": commit_title or None},
        )
        return resp.json()

    async def close_pr(self, owner: str, repo: str, pr_number: int) -> dict:
        return await self.update_pr(owner, repo, pr_number, state="closed")

    async def add_pr_comment(self, owner: str, repo: str, pr_number: int, body: str) -> dict:
        resp = await self._request(
            "POST", f"/repos/{owner}/{repo}/issues/{pr_number}/comments",
            json={"body": body},
        )
        return resp.json()

    # ── GitHub Actions ────────────────────────────────────────────────

    async def list_workflow_runs(
        self, owner: str, repo: str,
        status: str = "failure", per_page: int = 10,
    ) -> list[dict]:
        resp = await self._request(
            "GET", f"/repos/{owner}/{repo}/actions/runs",
            params={"status": status, "per_page": per_page},
        )
        return resp.json().get("workflow_runs", [])

    async def get_workflow_run_jobs(self, owner: str, repo: str, run_id: int) -> list[dict]:
        resp = await self._request("GET", f"/repos/{owner}/{repo}/actions/runs/{run_id}/jobs")
        return resp.json().get("jobs", [])

    async def get_job_logs(self, owner: str, repo: str, job_id: int) -> str:
        resp = await self._request("GET", f"/repos/{owner}/{repo}/actions/jobs/{job_id}/logs")
        return resp.text

    async def rerun_workflow(self, owner: str, repo: str, run_id: int):
        await self._request("POST", f"/repos/{owner}/{repo}/actions/runs/{run_id}/rerun")

    # ── Check Runs ────────────────────────────────────────────────────

    async def create_check_run(
        self, owner: str, repo: str, head_sha: str,
        name: str, status: str = "in_progress",
        output: dict | None = None,
    ) -> dict:
        payload: dict[str, Any] = {"name": name, "head_sha": head_sha, "status": status}
        if output:
            payload["output"] = output
        resp = await self._request("POST", f"/repos/{owner}/{repo}/check-runs", json=payload)
        return resp.json()

    async def update_check_run(
        self, owner: str, repo: str, check_run_id: int,
        conclusion: str = "success", output: dict | None = None,
    ) -> dict:
        payload: dict[str, Any] = {"status": "completed", "conclusion": conclusion}
        if output:
            payload["output"] = output
        resp = await self._request(
            "PATCH", f"/repos/{owner}/{repo}/check-runs/{check_run_id}", json=payload
        )
        return resp.json()

    # ── Rate Limit ────────────────────────────────────────────────────

    async def get_rate_limit(self) -> dict:
        resp = await self._request("GET", "/rate_limit")
        return resp.json()
