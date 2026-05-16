"""
GitLab Integration
===================
Full-featured GitLab API client supporting:
- Personal/Project/Group/OAuth token authentication
- Project and group management
- Merge Request lifecycle (create, update, merge, close)
- CI/CD pipeline and job trace retrieval
- Repository file operations and branch management
- Webhook token verification
"""
from __future__ import annotations

import logging
from typing import Any

import httpx

from core.config import GitLabConfig

logger = logging.getLogger("patchpilot.integrations.gitlab")


class GitLabClient:
    """Comprehensive GitLab API v4 client."""

    def __init__(self, config: GitLabConfig):
        self.config = config

    @property
    def _headers(self) -> dict[str, str]:
        return {"PRIVATE-TOKEN": self.config.token.get_secret_value()}

    def _url(self, path: str) -> str:
        return f"{self.config.api_url}{path}"

    def _encode_project(self, project: str) -> str:
        """URL-encode project path (namespace/project -> namespace%2Fproject)."""
        return project.replace("/", "%2F")

    async def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.request(method, self._url(path), headers=self._headers, **kwargs)
            resp.raise_for_status()
            return resp

    def verify_webhook_token(self, token: str) -> bool:
        secret = self.config.webhook_secret.get_secret_value()
        if not secret:
            return True
        return token == secret

    # -- Project Operations ------------------------------------------------

    async def get_project(self, project: str) -> dict:
        resp = await self._request("GET", f"/projects/{self._encode_project(project)}")
        return resp.json()

    async def list_projects(self, group: str | None = None, per_page: int = 20) -> list[dict]:
        if group:
            resp = await self._request(
                "GET", f"/groups/{self._encode_project(group)}/projects",
                params={"per_page": per_page, "order_by": "last_activity_at"},
            )
        else:
            resp = await self._request("GET", "/projects", params={"membership": True, "per_page": per_page})
        return resp.json()

    # -- Branch Operations -------------------------------------------------

    async def create_branch(self, project: str, branch: str, ref: str) -> dict:
        resp = await self._request(
            "POST", f"/projects/{self._encode_project(project)}/repository/branches",
            json={"branch": branch, "ref": ref},
        )
        return resp.json()

    async def delete_branch(self, project: str, branch: str):
        await self._request(
            "DELETE", f"/projects/{self._encode_project(project)}/repository/branches/{branch}"
        )

    # -- File Operations ---------------------------------------------------

    async def get_file(self, project: str, file_path: str, ref: str = "main") -> dict:
        encoded_path = file_path.replace("/", "%2F")
        resp = await self._request(
            "GET", f"/projects/{self._encode_project(project)}/repository/files/{encoded_path}",
            params={"ref": ref},
        )
        return resp.json()

    async def create_or_update_file(
        self, project: str, file_path: str, content: str,
        branch: str, commit_message: str,
    ) -> dict:
        encoded_path = file_path.replace("/", "%2F")
        pid = self._encode_project(project)
        # Check if file exists
        try:
            await self.get_file(project, file_path, ref=branch)
            action = "PUT"
        except httpx.HTTPStatusError:
            action = "POST"

        resp = await self._request(
            action, f"/projects/{pid}/repository/files/{encoded_path}",
            json={"branch": branch, "content": content, "commit_message": commit_message},
        )
        return resp.json()

    async def create_commit(
        self, project: str, branch: str, message: str,
        actions: list[dict[str, str]],
    ) -> dict:
        """Create a commit with multiple file changes using the Commits API."""
        resp = await self._request(
            "POST", f"/projects/{self._encode_project(project)}/repository/commits",
            json={"branch": branch, "commit_message": message, "actions": actions},
        )
        return resp.json()

    # -- Merge Request Operations ------------------------------------------

    async def create_mr(
        self, project: str, title: str, description: str,
        source_branch: str, target_branch: str,
        labels: list[str] | None = None,
        reviewers: list[int] | None = None,
        assignees: list[int] | None = None,
    ) -> dict:
        payload: dict[str, Any] = {
            "source_branch": source_branch,
            "target_branch": target_branch,
            "title": title,
            "description": description,
            "remove_source_branch": self.config.remove_source_branch,
            "squash": self.config.squash_on_merge,
        }
        if labels:
            payload["labels"] = ",".join(labels)
        if reviewers:
            payload["reviewer_ids"] = reviewers
        if assignees:
            payload["assignee_ids"] = assignees

        resp = await self._request(
            "POST", f"/projects/{self._encode_project(project)}/merge_requests", json=payload,
        )
        return resp.json()

    async def update_mr(self, project: str, mr_iid: int, **kwargs) -> dict:
        resp = await self._request(
            "PUT", f"/projects/{self._encode_project(project)}/merge_requests/{mr_iid}", json=kwargs,
        )
        return resp.json()

    async def merge_mr(self, project: str, mr_iid: int, squash: bool = True) -> dict:
        resp = await self._request(
            "PUT", f"/projects/{self._encode_project(project)}/merge_requests/{mr_iid}/merge",
            json={"squash": squash},
        )
        return resp.json()

    async def add_mr_note(self, project: str, mr_iid: int, body: str) -> dict:
        resp = await self._request(
            "POST", f"/projects/{self._encode_project(project)}/merge_requests/{mr_iid}/notes",
            json={"body": body},
        )
        return resp.json()

    # -- CI/CD Pipeline Operations -----------------------------------------

    async def list_pipelines(
        self, project: str, status: str = "failed", per_page: int = 10,
    ) -> list[dict]:
        resp = await self._request(
            "GET", f"/projects/{self._encode_project(project)}/pipelines",
            params={"status": status, "per_page": per_page, "order_by": "updated_at", "sort": "desc"},
        )
        return resp.json()

    async def get_pipeline(self, project: str, pipeline_id: int) -> dict:
        resp = await self._request(
            "GET", f"/projects/{self._encode_project(project)}/pipelines/{pipeline_id}",
        )
        return resp.json()

    async def get_pipeline_jobs(self, project: str, pipeline_id: int) -> list[dict]:
        resp = await self._request(
            "GET", f"/projects/{self._encode_project(project)}/pipelines/{pipeline_id}/jobs",
        )
        return resp.json()

    async def get_job_trace(self, project: str, job_id: int) -> str:
        """Get the full log trace of a CI job."""
        resp = await self._request(
            "GET", f"/projects/{self._encode_project(project)}/jobs/{job_id}/trace",
        )
        text = resp.text
        if self.config.max_trace_lines:
            lines = text.split("\n")
            if len(lines) > self.config.max_trace_lines:
                text = "\n".join(lines[-self.config.max_trace_lines:])
        return text

    async def retry_pipeline(self, project: str, pipeline_id: int) -> dict:
        resp = await self._request(
            "POST", f"/projects/{self._encode_project(project)}/pipelines/{pipeline_id}/retry",
        )
        return resp.json()

    async def cancel_pipeline(self, project: str, pipeline_id: int) -> dict:
        resp = await self._request(
            "POST", f"/projects/{self._encode_project(project)}/pipelines/{pipeline_id}/cancel",
        )
        return resp.json()

    async def trigger_pipeline(self, project: str, ref: str, variables: dict | None = None) -> dict:
        payload: dict[str, Any] = {"ref": ref}
        if variables:
            payload["variables"] = [{"key": k, "value": v} for k, v in variables.items()]
        resp = await self._request(
            "POST", f"/projects/{self._encode_project(project)}/pipeline", json=payload,
        )
        return resp.json()
