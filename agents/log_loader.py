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
        token = cfg.token.get_secret_value()
        if not token:
            raise ValueError("GitLab API token is required to fetch failed job logs")

        headers = {"PRIVATE-TOKEN": token}
        project_path = run.repo_full_name.replace("/", "%2F")
        pipeline_id = run.workflow_name or run.build_url.rstrip("/").split("/")[-1]
        job_id = run.job_id
        if not pipeline_id and not job_id:
            raise ValueError("GitLab pipeline id is required to fetch failed jobs")

        async with httpx.AsyncClient(timeout=60) as client:
            if job_id:
                trace = await self._get_gitlab_job_trace(client, cfg.api_url, project_path, job_id, headers)
                if cfg.max_trace_lines:
                    lines = trace.split("\n")
                    trace = "\n".join(lines[-cfg.max_trace_lines:])
                return f"=== Job: {run.job_name or job_id} ===\n{trace}"

            # Get pipeline jobs
            jobs_url = f"{cfg.api_url}/projects/{project_path}/pipelines/{pipeline_id}/jobs"
            resp = await client.get(jobs_url, headers=headers)
            self._raise_gitlab_status(resp, "list pipeline jobs")
            jobs = resp.json()

            logs = []
            for job in jobs:
                if job.get("status") == "failed":
                    trace = await self._get_gitlab_job_trace(
                        client, cfg.api_url, project_path, str(job["id"]), headers
                    )
                    if cfg.max_trace_lines:
                        lines = trace.split("\n")
                        trace = "\n".join(lines[-cfg.max_trace_lines:])
                    logs.append(f"=== Job: {job['name']} ===\n{trace}")

            return "\n\n".join(logs) if logs else "No failure logs found"

    async def _get_gitlab_job_trace(self, client, api_url: str, project_path: str, job_id: str, headers: dict) -> str:
        trace_url = f"{api_url}/projects/{project_path}/jobs/{job_id}/trace"
        trace_resp = await client.get(trace_url, headers=headers)
        self._raise_gitlab_status(trace_resp, "fetch job trace")
        return trace_resp.text

    def _raise_gitlab_status(self, response, action: str) -> None:
        if response.status_code in (401, 403):
            raise PermissionError(
                f"GitLab API refused to {action}. Check PATCHPILOT_GITLAB__TOKEN: "
                "it must be a GitLab personal/project access token with read_api permission "
                "and access to this project."
            )
        response.raise_for_status()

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
