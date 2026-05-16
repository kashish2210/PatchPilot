"""
CircleCI Integration
=====================
CircleCI API v2 client for pipeline, workflow, and job management.
"""
from __future__ import annotations

import hashlib
import hmac
import logging

import httpx

from core.config import CircleCIConfig

logger = logging.getLogger("patchpilot.integrations.circleci")


class CircleCIClient:
    """CircleCI API v2 client."""

    def __init__(self, config: CircleCIConfig):
        self.config = config

    @property
    def _headers(self) -> dict[str, str]:
        return {"Circle-Token": self.config.api_token.get_secret_value()}

    def _url(self, path: str) -> str:
        return f"{self.config.api_url}{path}"

    async def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.request(method, self._url(path), headers=self._headers, **kwargs)
            resp.raise_for_status()
            return resp

    def verify_webhook(self, payload: bytes, signature: str) -> bool:
        secret = self.config.webhook_secret.get_secret_value()
        if not secret:
            return True
        expected = hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, signature)

    async def get_pipeline(self, pipeline_id: str) -> dict:
        resp = await self._request("GET", f"/pipeline/{pipeline_id}")
        return resp.json()

    async def list_pipelines(self, project_slug: str, branch: str | None = None) -> list[dict]:
        params: dict = {}
        if branch:
            params["branch"] = branch
        resp = await self._request("GET", f"/project/{project_slug}/pipeline", params=params)
        return resp.json().get("items", [])

    async def get_workflow(self, workflow_id: str) -> dict:
        resp = await self._request("GET", f"/workflow/{workflow_id}")
        return resp.json()

    async def get_workflow_jobs(self, workflow_id: str) -> list[dict]:
        resp = await self._request("GET", f"/workflow/{workflow_id}/job")
        return resp.json().get("items", [])

    async def get_job_details(self, project_slug: str, job_number: int) -> dict:
        resp = await self._request("GET", f"/project/{project_slug}/job/{job_number}")
        return resp.json()

    async def get_job_steps(self, project_slug: str, job_number: int) -> list[dict]:
        details = await self.get_job_details(project_slug, job_number)
        return details.get("steps", [])

    async def get_step_output(self, url: str) -> str:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(url, headers=self._headers)
            resp.raise_for_status()
            text = resp.text
            lines = text.split("\n")
            if len(lines) > self.config.max_log_lines:
                text = "\n".join(lines[-self.config.max_log_lines:])
            return text

    async def rerun_workflow(self, workflow_id: str, from_failed: bool = True) -> dict:
        resp = await self._request(
            "POST", f"/workflow/{workflow_id}/rerun",
            json={"from_failed": from_failed},
        )
        return resp.json()

    async def cancel_workflow(self, workflow_id: str) -> dict:
        resp = await self._request("POST", f"/workflow/{workflow_id}/cancel")
        return resp.json()
