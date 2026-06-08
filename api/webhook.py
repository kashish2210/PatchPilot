"""
Webhook Receivers
==================
Receives and validates webhooks from GitHub, GitLab, Jenkins, and CircleCI.
Dispatches pipeline runs via the Supervisor.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Request

from core.config import get_settings
from core.supervisor import Supervisor

logger = logging.getLogger("patchpilot.api.webhook")
router = APIRouter(prefix="/webhook", tags=["webhooks"])

_supervisor: Supervisor | None = None


def get_supervisor() -> Supervisor:
    global _supervisor
    if _supervisor is None:
        _supervisor = Supervisor()
    return _supervisor


async def parse_json_payload(request: Request) -> dict[str, Any]:
    """Return webhook JSON or a client error for empty/malformed requests."""
    body = await request.body()
    if not body:
        raise HTTPException(status_code=400, detail="Webhook request body must be JSON")

    try:
        payload = await request.json()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Malformed JSON webhook payload") from exc

    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Webhook JSON payload must be an object")

    return payload


# ── GitHub Webhook ────────────────────────────────────────────────────

@router.post("/github")
async def github_webhook(
    request: Request,
    x_hub_signature_256: str = Header(default=""),
    x_github_event: str = Header(default=""),
):
    """Receive GitHub webhook events (workflow_run, check_suite)."""
    settings = get_settings()
    body = await request.body()

    # Verify signature
    secret = settings.github.webhook_secret.get_secret_value()
    if secret:
        expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, x_hub_signature_256):
            raise HTTPException(status_code=401, detail="Invalid signature")

    payload = await parse_json_payload(request)

    # Only process failed workflow runs
    if x_github_event == "workflow_run":
        conclusion = payload.get("workflow_run", {}).get("conclusion")
        action = payload.get("action")
        if action == "completed" and conclusion == "failure":
            # Check if repo is watched
            repo = payload.get("repository", {}).get("full_name", "")
            if settings.github.watched_repos and repo not in settings.github.watched_repos:
                return {"status": "skipped", "reason": "repo not watched"}
            if repo in settings.github.ignored_repos:
                return {"status": "skipped", "reason": "repo ignored"}

            supervisor = get_supervisor()
            run = await supervisor.handle_webhook("github", payload)
            return {"status": "processing", "run_id": run.run_id}

    elif x_github_event == "check_suite":
        conclusion = payload.get("check_suite", {}).get("conclusion")
        if conclusion == "failure":
            supervisor = get_supervisor()
            run = await supervisor.handle_webhook("github", payload)
            return {"status": "processing", "run_id": run.run_id}

    return {"status": "ignored", "event": x_github_event}


# ── GitLab Webhook ────────────────────────────────────────────────────

@router.post("/gitlab")
async def gitlab_webhook(
    request: Request,
    x_gitlab_token: str = Header(default=""),
):
    """Receive GitLab webhook events (pipeline, job)."""
    settings = get_settings()

    # Verify token
    secret = settings.gitlab.webhook_secret.get_secret_value()
    if secret and x_gitlab_token != secret:
        raise HTTPException(status_code=401, detail="Invalid token")

    payload = await parse_json_payload(request)
    object_kind = payload.get("object_kind", "")

    if object_kind == "pipeline":
        status = payload.get("object_attributes", {}).get("status")
        if status == "failed":
            project = payload.get("project", {}).get("path_with_namespace", "")
            if settings.gitlab.watched_projects and project not in settings.gitlab.watched_projects:
                return {"status": "skipped"}
            if project in settings.gitlab.ignored_projects:
                return {"status": "skipped"}

            supervisor = get_supervisor()
            run = await supervisor.handle_webhook("gitlab", payload)
            return {"status": "processing", "run_id": run.run_id}

    elif object_kind == "build":  # Job event
        status = payload.get("build_status")
        if status == "failed":
            supervisor = get_supervisor()
            run = await supervisor.handle_webhook("gitlab", payload)
            return {"status": "processing", "run_id": run.run_id}

    return {"status": "ignored", "event": object_kind}


# ── Jenkins Webhook ───────────────────────────────────────────────────

@router.post("/jenkins")
async def jenkins_webhook(request: Request):
    """Receive Jenkins webhook/notification events."""
    settings = get_settings()
    payload = await parse_json_payload(request)

    build = payload.get("build", {})
    result = build.get("status") or build.get("phase")

    if result in ("FAILURE", "UNSTABLE"):
        job_name = payload.get("name", "") or payload.get("project", {}).get("full_name", "")

        if settings.jenkins.watched_jobs and job_name not in settings.jenkins.watched_jobs:
            return {"status": "skipped"}
        if job_name in settings.jenkins.ignored_jobs:
            return {"status": "skipped"}

        supervisor = get_supervisor()
        run = await supervisor.handle_webhook("jenkins", payload)
        return {"status": "processing", "run_id": run.run_id}

    return {"status": "ignored", "result": result}


# ── CircleCI Webhook ──────────────────────────────────────────────────

@router.post("/circleci")
async def circleci_webhook(
    request: Request,
    circleci_signature: str = Header(default="", alias="circleci-signature"),
):
    """Receive CircleCI webhook events."""
    settings = get_settings()
    body = await request.body()

    # Verify signature
    secret = settings.circleci.webhook_secret.get_secret_value()
    if secret:
        expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        sig_value = circleci_signature.replace("v1=", "")
        if not hmac.compare_digest(expected, sig_value):
            raise HTTPException(status_code=401, detail="Invalid signature")

    payload = await parse_json_payload(request)
    event_type = payload.get("type", "")

    if event_type in ("workflow-completed", "job-completed"):
        happened_at = payload.get("happened_at", "")
        workflow = payload.get("workflow", {})
        if workflow.get("status") == "failed":
            supervisor = get_supervisor()
            run = await supervisor.handle_webhook("circleci", payload)
            return {"status": "processing", "run_id": run.run_id}

    return {"status": "ignored", "event": event_type}
