from fastapi.testclient import TestClient
import pytest

import api.routes as routes
from agents.log_loader import LogLoaderAgent
from core.config import GitLabConfig, PatchPilotSettings
from core.supervisor import Supervisor
from main import app


client = TestClient(app)


def test_gitlab_webhook_rejects_empty_body():
    response = client.post("/webhook/gitlab", headers={"x-gitlab-token": "test-token"}, content=b"")

    assert response.status_code == 400
    assert response.json() == {"detail": "Webhook request body must be JSON"}


def test_gitlab_webhook_ignores_non_failed_pipeline():
    response = client.post(
        "/webhook/gitlab",
        headers={"x-gitlab-token": "test-token"},
        json={"object_kind": "pipeline", "object_attributes": {"status": "success"}},
    )

    assert response.status_code == 200
    assert response.json() == {"status": "ignored", "event": "pipeline"}


def test_manual_trigger_accepts_raw_log(monkeypatch):
    class DummySupervisor:
        async def run_pipeline(self, run):
            return run

    monkeypatch.setattr(routes, "get_supervisor", lambda: DummySupervisor())

    response = client.post(
        "/api/trigger",
        json={
            "platform": "manual",
            "repo_full_name": "demo/project",
            "branch": "main",
            "raw_log": "Traceback\nValueError: demo failure",
        },
    )

    assert response.status_code == 200
    run_id = response.json()["run_id"]

    detail = client.get(f"/api/runs/{run_id}")
    assert detail.status_code == 200
    assert detail.json()["raw_log"] == "Traceback\nValueError: demo failure"


@pytest.mark.asyncio
async def test_gitlab_job_webhook_maps_build_id(monkeypatch):
    async def no_pipeline(self, run):
        return run

    monkeypatch.setattr(Supervisor, "run_pipeline", no_pipeline)

    supervisor = Supervisor()
    run = await supervisor.handle_webhook(
        "gitlab",
        {
            "object_kind": "build",
            "build_id": 14524372220,
            "build_name": "test-job",
            "build_status": "failed",
            "build_ref": "main",
            "build_sha": "abc123",
            "build_url": "https://gitlab.com/group/project/-/jobs/14524372220",
            "project": {"path_with_namespace": "group/project"},
            "pipeline_id": 2550153781,
        },
    )

    assert run.job_id == "14524372220"
    assert run.workflow_name == "2550153781"
    assert run.job_name == "test-job"


def test_gitlab_permission_error_is_actionable():
    settings = PatchPilotSettings(gitlab=GitLabConfig(token="test-token"))
    loader = LogLoaderAgent(settings)

    class Response:
        status_code = 403

        def raise_for_status(self):
            raise AssertionError("should not call generic status error")

    with pytest.raises(PermissionError, match="PATCHPILOT_GITLAB__TOKEN"):
        loader._raise_gitlab_status(Response(), "fetch job trace")
