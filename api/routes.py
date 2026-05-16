"""
API Routes
===========
REST endpoints for pipeline status, history, manual triggers, and health checks.
"""
from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from core.config import get_settings
from core.state import PipelineStatus, get_state
from core.supervisor import Supervisor

logger = logging.getLogger("patchpilot.api.routes")
router = APIRouter(prefix="/api", tags=["api"])

_supervisor: Supervisor | None = None


def get_supervisor() -> Supervisor:
    global _supervisor
    if _supervisor is None:
        _supervisor = Supervisor()
    return _supervisor


# ── Request / Response Models ─────────────────────────────────────────


class ManualTriggerRequest(BaseModel):
    """Request body for manually triggering a pipeline analysis."""
    platform: str  # github, gitlab, jenkins, circleci
    repo_full_name: str  # e.g. "owner/repo"
    branch: str = "main"
    build_url: str = ""
    commit_sha: str = ""
    workflow_name: str = ""
    job_name: str = ""


class RetryRequest(BaseModel):
    """Request body for retrying a failed pipeline run."""
    run_id: str


class RunSummary(BaseModel):
    """Compact representation of a pipeline run for list views."""
    run_id: str
    status: str
    platform: str
    repo_full_name: str
    branch: str
    workflow_name: str
    severity: Optional[str] = None
    category: Optional[str] = None
    root_cause: Optional[str] = None
    confidence: Optional[float] = None
    pr_url: str = ""
    duration_seconds: float = 0.0
    created_at: str = ""
    error_message: str = ""


# ── Health & Info ─────────────────────────────────────────────────────


@router.get("/health")
async def health_check():
    """Liveness probe — returns 200 if the service is up."""
    return {"status": "healthy", "service": "patchpilot"}


@router.get("/info")
async def app_info():
    """Application metadata and enabled integrations."""
    settings = get_settings()
    return {
        "app": settings.app_name,
        "version": "0.1.0",
        "primary_ai": settings.primary_provider.value,
        "fallback_ai": settings.fallback_provider.value,
        "integrations": settings.get_enabled_integrations(),
        "sandbox_enabled": settings.sandbox.enabled,
        "dry_run": settings.pipeline.dry_run,
    }


# ── Pipeline Runs ────────────────────────────────────────────────────


@router.get("/runs")
async def list_runs(
    limit: int = Query(default=50, ge=1, le=200),
    status: Optional[str] = Query(default=None),
):
    """List recent pipeline runs, optionally filtered by status."""
    state = get_state()
    filter_status = None
    if status:
        try:
            filter_status = PipelineStatus(status)
        except ValueError:
            raise HTTPException(400, f"Invalid status: {status}")

    runs = state.list_runs(limit=limit, status=filter_status)
    return {
        "count": len(runs),
        "runs": [_to_summary(r) for r in runs],
    }


@router.get("/runs/{run_id}")
async def get_run(run_id: str):
    """Get full details for a specific pipeline run."""
    state = get_state()
    run = state.get_run(run_id)
    if not run:
        raise HTTPException(404, f"Run {run_id} not found")
    return run.model_dump(mode="json")


@router.get("/stats")
async def get_stats():
    """Aggregate statistics across all pipeline runs."""
    state = get_state()
    return state.get_stats()


# ── Manual Trigger ────────────────────────────────────────────────────


@router.post("/trigger")
async def trigger_pipeline(req: ManualTriggerRequest):
    """Manually trigger a pipeline analysis for a specific build."""
    state = get_state()
    supervisor = get_supervisor()

    run = state.create_run(
        platform=req.platform,
        repo_full_name=req.repo_full_name,
        branch=req.branch,
        build_url=req.build_url,
        commit_sha=req.commit_sha,
        workflow_name=req.workflow_name,
        job_name=req.job_name,
    )

    # Fire-and-forget in background
    import asyncio
    asyncio.create_task(supervisor.run_pipeline(run))

    return {
        "status": "triggered",
        "run_id": run.run_id,
        "message": f"Pipeline analysis started for {req.repo_full_name}",
    }


# ── Retry ─────────────────────────────────────────────────────────────


@router.post("/retry")
async def retry_run(req: RetryRequest):
    """Retry a previously failed pipeline run."""
    state = get_state()
    original = state.get_run(req.run_id)
    if not original:
        raise HTTPException(404, f"Run {req.run_id} not found")
    if original.status not in (PipelineStatus.FAILED, PipelineStatus.SKIPPED):
        raise HTTPException(400, f"Run {req.run_id} is {original.status.value}, not retryable")

    supervisor = get_supervisor()
    new_run = state.create_run(
        platform=original.platform,
        repo_full_name=original.repo_full_name,
        branch=original.branch,
        build_url=original.build_url,
        commit_sha=original.commit_sha,
        workflow_name=original.workflow_name,
        job_name=original.job_name,
    )

    import asyncio
    asyncio.create_task(supervisor.run_pipeline(new_run))

    return {
        "status": "retrying",
        "original_run_id": req.run_id,
        "new_run_id": new_run.run_id,
    }


# ── Config (read-only view) ──────────────────────────────────────────


@router.get("/config")
async def get_config():
    """Return non-sensitive configuration summary."""
    settings = get_settings()
    return {
        "primary_ai": settings.primary_provider.value,
        "fallback_ai": settings.fallback_provider.value,
        "gemini_model": settings.gemini.model,
        "groq_model": settings.groq.model,
        "sandbox": {
            "enabled": settings.sandbox.enabled,
            "timeout": settings.sandbox.timeout,
            "memory_limit": settings.sandbox.memory_limit,
            "network_enabled": settings.sandbox.network_enabled,
        },
        "pipeline": {
            "max_retries": settings.pipeline.max_retries,
            "auto_merge": settings.pipeline.auto_merge,
            "dry_run": settings.pipeline.dry_run,
            "severity_threshold": settings.pipeline.severity_threshold,
        },
        "integrations": settings.get_enabled_integrations(),
    }


# ── Helpers ───────────────────────────────────────────────────────────


def _to_summary(run) -> dict:
    triage = run.triage_result
    return RunSummary(
        run_id=run.run_id,
        status=run.status.value,
        platform=run.platform,
        repo_full_name=run.repo_full_name,
        branch=run.branch,
        workflow_name=run.workflow_name,
        severity=triage.severity.value if triage else None,
        category=triage.category if triage else None,
        root_cause=triage.root_cause if triage else None,
        confidence=triage.confidence if triage else None,
        pr_url=run.pr_url,
        duration_seconds=run.duration_seconds,
        created_at=run.created_at.isoformat(),
        error_message=run.error_message,
    ).model_dump()
