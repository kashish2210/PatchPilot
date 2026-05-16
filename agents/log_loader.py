"""
Log Loader Agent
=================
Fetches CI/CD build logs from GitHub Actions, GitLab CI, Jenkins, or CircleCI.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.config import PatchPilotSettings
    from core.state import PipelineRun

logger = logging.getLogger("patchpilot.agents.log_loader")


class LogLoaderAgent:
    """Loads raw build logs from the appropriate CI/CD platform."""

    def __init__(self, settings: PatchPilotSettings):
        self.settings = settings

    async def load(self, run: PipelineRun) -> str:
        """Fetch the raw log for a pipeline run based on its platform."""
        platform = run.platform
        logger.info(f"[{run.run_id}] Loading log from {platform}: {run.build_url}")

        if platform == "github":
            return await self._load_github(run)
        elif platform == "gitlab":
            return await self._load_gitlab(run)
        elif platform == "jenkins":
            return await self._load_jenkins(run)
        elif platform == "circleci":
            return await self._load_circleci(run)
        else:
            raise ValueError(f"Unsupported platform: {platform}")

    async def _load_github(self, run: PipelineRun) -> str:
        """Fetch logs from GitHub Actions."""
        import httpx

        cfg = self.settings.github
        headers = {
            "Authorization": f"token {cfg.token.get_secret_value()}",
            "Accept": "application/vnd.github.v3+json",
        }
        # Get workflow run jobs
        owner, repo = run.repo_full_name.split("/")
        # Extract run_id from build_url if available
        async with httpx.AsyncClient(timeout=cfg.rate_limit_buffer) as client:
            # List jobs for the workflow run
            jobs_url = f"{cfg.api_url}/repos/{owner}/{repo}/actions/runs/{run.build_url.split('/')[-1]}/jobs"
            resp = await client.get(jobs_url, headers=headers)
            resp.raise_for_status()
            jobs = resp.json().get("jobs", [])

            logs = []
            for job in jobs:
                if job.get("conclusion") == "failure":
                    log_url = f"{cfg.api_url}/repos/{owner}/{repo}/actions/jobs/{job['id']}/logs"
                    log_resp = await client.get(log_url, headers=headers)
                    if log_resp.status_code == 200:
                        logs.append(f"=== Job: {job['name']} ===\n{log_resp.text}")

            return "\n\n".join(logs) if logs else "No failure logs found"

    async def _load_gitlab(self, run: PipelineRun) -> str:
        """Fetch logs from GitLab CI/CD."""
        import httpx

        cfg = self.settings.gitlab
        headers = {"PRIVATE-TOKEN": cfg.token.get_secret_value()}
        project_path = run.repo_full_name.replace("/", "%2F")

        async with httpx.AsyncClient(timeout=60) as client:
            # Get pipeline jobs
            jobs_url = f"{cfg.api_url}/projects/{project_path}/pipelines/{run.build_url.split('/')[-1]}/jobs"
            resp = await client.get(jobs_url, headers=headers)
            resp.raise_for_status()
            jobs = resp.json()

            logs = []
            for job in jobs:
                if job.get("status") == "failed":
                    trace_url = f"{cfg.api_url}/projects/{project_path}/jobs/{job['id']}/trace"
                    trace_resp = await client.get(trace_url, headers=headers)
                    if trace_resp.status_code == 200:
                        trace = trace_resp.text
                        if cfg.max_trace_lines:
                            lines = trace.split("\n")
                            trace = "\n".join(lines[-cfg.max_trace_lines:])
                        logs.append(f"=== Job: {job['name']} ===\n{trace}")

            return "\n\n".join(logs) if logs else "No failure logs found"

    async def _load_jenkins(self, run: PipelineRun) -> str:
        """Fetch console output from Jenkins."""
        import httpx

        cfg = self.settings.jenkins
        auth = (cfg.username, cfg.api_token.get_secret_value())

        async with httpx.AsyncClient(timeout=60, verify=cfg.ssl_verify) as client:
            console_url = f"{run.build_url}consoleText"
            resp = await client.get(console_url, auth=auth)
            resp.raise_for_status()
            text = resp.text
            lines = text.split("\n")
            if len(lines) > cfg.max_console_lines:
                text = "\n".join(lines[-cfg.max_console_lines:])
            return text

    async def _load_circleci(self, run: PipelineRun) -> str:
        """Fetch logs from CircleCI."""
        import httpx

        cfg = self.settings.circleci
        headers = {"Circle-Token": cfg.api_token.get_secret_value()}

        async with httpx.AsyncClient(timeout=60) as client:
            # Get workflow jobs
            resp = await client.get(
                f"{cfg.api_url}/workflow/{run.build_url.split('/')[-1]}/job",
                headers=headers,
            )
            resp.raise_for_status()
            jobs = resp.json().get("items", [])

            logs = []
            for job in jobs:
                if job.get("status") == "failed":
                    steps_resp = await client.get(
                        f"{cfg.api_url}/project/{run.repo_full_name}/job/{job['job_number']}",
                        headers=headers,
                    )
                    if steps_resp.status_code == 200:
                        for step in steps_resp.json().get("steps", []):
                            for action in step.get("actions", []):
                                if action.get("status") == "failed" and action.get("output_url"):
                                    out = await client.get(action["output_url"], headers=headers)
                                    logs.append(f"=== Step: {step['name']} ===\n{out.text}")

            return "\n\n".join(logs) if logs else "No failure logs found"
