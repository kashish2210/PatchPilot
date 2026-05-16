"""
Jenkins Integration
====================
Full-featured Jenkins REST API client supporting:
- Username/API token authentication with crumb (CSRF) handling
- Job and build management
- Console output retrieval
- Parameterized build triggering
- Multibranch pipeline support
- Build artifact download
- Queue monitoring
"""
from __future__ import annotations

import logging
import xml.etree.ElementTree as ET
from typing import Any

import httpx

from core.config import JenkinsConfig

logger = logging.getLogger("patchpilot.integrations.jenkins")


class JenkinsClient:
    """Comprehensive Jenkins REST API client."""

    def __init__(self, config: JenkinsConfig):
        self.config = config
        self._crumb: dict[str, str] | None = None

    @property
    def _auth(self) -> tuple[str, str]:
        return (self.config.username, self.config.api_token.get_secret_value())

    def _url(self, path: str) -> str:
        base = self.config.url.rstrip("/")
        return f"{base}{path}"

    async def _get_crumb(self, client: httpx.AsyncClient) -> dict[str, str]:
        """Fetch CSRF crumb from Jenkins."""
        if self._crumb:
            return self._crumb
        if not self.config.use_crumb:
            return {}
        try:
            resp = await client.get(
                self._url("/crumbIssuer/api/json"),
                auth=self._auth,
            )
            if resp.status_code == 200:
                data = resp.json()
                self._crumb = {data["crumbRequestField"]: data["crumb"]}
                return self._crumb
        except Exception:
            logger.debug("Crumb issuer not available")
        return {}

    async def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        async with httpx.AsyncClient(
            timeout=30, verify=self.config.ssl_verify
        ) as client:
            headers = kwargs.pop("headers", {})
            crumb = await self._get_crumb(client)
            headers.update(crumb)

            resp = await client.request(
                method, self._url(path), auth=self._auth, headers=headers, **kwargs
            )
            resp.raise_for_status()
            return resp

    # -- System Info -------------------------------------------------------

    async def get_info(self) -> dict:
        resp = await self._request("GET", "/api/json")
        return resp.json()

    async def is_healthy(self) -> bool:
        try:
            resp = await self._request("GET", "/api/json?tree=mode")
            return resp.status_code == 200
        except Exception:
            return False

    # -- Job Operations ----------------------------------------------------

    async def list_jobs(self, folder: str = "") -> list[dict]:
        path = f"/job/{folder}/api/json" if folder else "/api/json"
        resp = await self._request("GET", path, params={"tree": "jobs[name,url,color,lastBuild[number,result]]"})
        return resp.json().get("jobs", [])

    async def get_job(self, job_name: str) -> dict:
        job_path = self._job_path(job_name)
        resp = await self._request("GET", f"{job_path}/api/json")
        return resp.json()

    async def get_job_config_xml(self, job_name: str) -> str:
        job_path = self._job_path(job_name)
        resp = await self._request("GET", f"{job_path}/config.xml")
        return resp.text

    async def enable_job(self, job_name: str):
        await self._request("POST", f"{self._job_path(job_name)}/enable")

    async def disable_job(self, job_name: str):
        await self._request("POST", f"{self._job_path(job_name)}/disable")

    # -- Build Operations --------------------------------------------------

    async def get_build(self, job_name: str, build_number: int) -> dict:
        job_path = self._job_path(job_name)
        resp = await self._request("GET", f"{job_path}/{build_number}/api/json")
        return resp.json()

    async def get_last_build(self, job_name: str) -> dict:
        job_path = self._job_path(job_name)
        resp = await self._request("GET", f"{job_path}/lastBuild/api/json")
        return resp.json()

    async def get_last_failed_build(self, job_name: str) -> dict:
        job_path = self._job_path(job_name)
        resp = await self._request("GET", f"{job_path}/lastFailedBuild/api/json")
        return resp.json()

    async def get_console_output(self, job_name: str, build_number: int) -> str:
        """Get full console output for a build."""
        job_path = self._job_path(job_name)
        resp = await self._request("GET", f"{job_path}/{build_number}/consoleText")
        text = resp.text
        lines = text.split("\n")
        if len(lines) > self.config.max_console_lines:
            text = "\n".join(lines[-self.config.max_console_lines:])
        return text

    async def get_progressive_console(
        self, job_name: str, build_number: int, start: int = 0
    ) -> tuple[str, int, bool]:
        """Get progressive console output. Returns (text, next_start, more_data)."""
        job_path = self._job_path(job_name)
        resp = await self._request(
            "GET", f"{job_path}/{build_number}/logText/progressiveText",
            params={"start": start},
        )
        more = resp.headers.get("X-More-Data", "false").lower() == "true"
        next_start = int(resp.headers.get("X-Text-Size", start))
        return resp.text, next_start, more

    # -- Build Triggering --------------------------------------------------

    async def trigger_build(self, job_name: str, parameters: dict | None = None) -> str:
        """Trigger a build, optionally with parameters. Returns queue URL."""
        job_path = self._job_path(job_name)
        if parameters:
            resp = await self._request(
                "POST", f"{job_path}/buildWithParameters", params=parameters,
            )
        else:
            resp = await self._request("POST", f"{job_path}/build")

        queue_url = resp.headers.get("Location", "")
        logger.info(f"Build triggered for {job_name}: {queue_url}")
        return queue_url

    async def stop_build(self, job_name: str, build_number: int):
        await self._request("POST", f"{self._job_path(job_name)}/{build_number}/stop")

    # -- Build Artifacts ---------------------------------------------------

    async def list_artifacts(self, job_name: str, build_number: int) -> list[dict]:
        build = await self.get_build(job_name, build_number)
        return build.get("artifacts", [])

    async def download_artifact(self, job_name: str, build_number: int, artifact_path: str) -> bytes:
        job_path = self._job_path(job_name)
        resp = await self._request(
            "GET", f"{job_path}/{build_number}/artifact/{artifact_path}",
        )
        return resp.content

    # -- Queue Operations --------------------------------------------------

    async def get_queue(self) -> list[dict]:
        resp = await self._request("GET", "/queue/api/json")
        return resp.json().get("items", [])

    async def get_queue_item(self, queue_id: int) -> dict:
        resp = await self._request("GET", f"/queue/item/{queue_id}/api/json")
        return resp.json()

    async def cancel_queue_item(self, queue_id: int):
        await self._request("POST", f"/queue/cancelItem", params={"id": queue_id})

    # -- Multibranch Pipeline ----------------------------------------------

    async def scan_multibranch(self, job_name: str):
        """Trigger multibranch pipeline index/scan."""
        if self.config.multibranch_support:
            await self._request("POST", f"{self._job_path(job_name)}/build", params={"delay": "0"})

    async def get_multibranch_branches(self, job_name: str) -> list[dict]:
        job_path = self._job_path(job_name)
        resp = await self._request(
            "GET", f"{job_path}/api/json",
            params={"tree": "jobs[name,url,color,lastBuild[number,result]]"},
        )
        return resp.json().get("jobs", [])

    # -- Helpers -----------------------------------------------------------

    def _job_path(self, job_name: str) -> str:
        """Convert job name with slashes to Jenkins URL path (handles folders)."""
        parts = job_name.strip("/").split("/")
        return "/job/" + "/job/".join(parts)

    def should_process_job(self, job_name: str) -> bool:
        """Check if job matches watch/ignore filters."""
        if self.config.ignored_jobs and job_name in self.config.ignored_jobs:
            return False
        if self.config.watched_jobs and job_name not in self.config.watched_jobs:
            return False
        if self.config.watched_folders:
            return any(job_name.startswith(f) for f in self.config.watched_folders)
        return True

    def should_process_result(self, result: str) -> bool:
        """Check if build result matches the filter."""
        return result in self.config.build_result_filter
