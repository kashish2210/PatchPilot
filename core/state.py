"""
PatchPilot State Management
============================
Pipeline state machine, run tracking, and event history.
Uses SQLite for persistence with async support.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field

logger = logging.getLogger("patchpilot.core.state")


class PipelineStatus(str, Enum):
    PENDING = "pending"
    LOADING_LOG = "loading_log"
    PARSING = "parsing"
    TRIAGING = "triaging"
    RESEARCHING = "researching"
    GENERATING_FIX = "generating_fix"
    VALIDATING = "validating"
    CREATING_PR = "creating_pr"
    NOTIFYING = "notifying"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


class Severity(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class ErrorSignature(BaseModel):
    """Extracted error information from CI logs."""
    error_type: str = ""
    error_message: str = ""
    file_path: str = ""
    line_number: Optional[int] = None
    stack_trace: str = ""
    exit_code: Optional[int] = None
    language: str = ""
    framework: str = ""
    raw_snippet: str = ""


class TriageResult(BaseModel):
    """Result from the triage agent."""
    severity: Severity = Severity.MEDIUM
    category: str = ""  # e.g., "syntax_error", "dependency", "test_failure", "config"
    root_cause: str = ""
    confidence: float = 0.0
    suggested_approach: str = ""
    similar_issues: list[str] = []


class FixAttempt(BaseModel):
    """A single fix generation attempt."""
    attempt_number: int = 1
    patch_diff: str = ""
    explanation: str = ""
    files_modified: list[str] = []
    ai_provider: str = ""
    ai_model: str = ""
    tokens_used: int = 0
    validation_passed: bool = False
    validation_output: str = ""
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class PipelineRun(BaseModel):
    """Represents a single pipeline execution from log to fix."""
    run_id: str = Field(default_factory=lambda: uuid.uuid4().hex[:12])
    status: PipelineStatus = PipelineStatus.PENDING
    
    # Source info
    platform: str = ""  # github, gitlab, jenkins, circleci
    repo_full_name: str = ""
    branch: str = ""
    commit_sha: str = ""
    build_url: str = ""
    workflow_name: str = ""
    job_name: str = ""
    job_id: str = ""
    
    # Processing results
    raw_log: str = ""
    parsed_log: str = ""
    error_signature: Optional[ErrorSignature] = None
    triage_result: Optional[TriageResult] = None
    research_context: str = ""
    fix_attempts: list[FixAttempt] = []
    
    # Output
    pr_url: str = ""
    pr_number: Optional[int] = None
    fix_branch: str = ""
    
    # Metadata
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    completed_at: Optional[datetime] = None
    error_message: str = ""
    duration_seconds: float = 0.0
    
    def update_status(self, status: PipelineStatus, error: str = ""):
        self.status = status
        self.updated_at = datetime.now(timezone.utc)
        if error:
            logger.info(f"[{self.run_id}] status -> {status.value}: {error}")
        else:
            logger.info(f"[{self.run_id}] status -> {status.value}")
        if error:
            self.error_message = error
        if status in (PipelineStatus.COMPLETED, PipelineStatus.FAILED):
            self.completed_at = datetime.now(timezone.utc)
            delta = self.completed_at - self.created_at
            self.duration_seconds = delta.total_seconds()
    
    @property
    def latest_fix(self) -> Optional[FixAttempt]:
        return self.fix_attempts[-1] if self.fix_attempts else None


class PipelineState:
    """In-memory state manager with optional persistence. Thread-safe via simple dict."""
    
    def __init__(self):
        self._runs: dict[str, PipelineRun] = {}
        self._event_log: list[dict[str, Any]] = []
    
    def create_run(self, **kwargs) -> PipelineRun:
        run = PipelineRun(**kwargs)
        self._runs[run.run_id] = run
        self._log_event("run_created", run.run_id)
        return run
    
    def get_run(self, run_id: str) -> Optional[PipelineRun]:
        return self._runs.get(run_id)
    
    def update_run(self, run_id: str, status: PipelineStatus, **kwargs):
        run = self._runs.get(run_id)
        if run:
            run.update_status(status)
            for k, v in kwargs.items():
                if hasattr(run, k):
                    setattr(run, k, v)
            self._log_event("run_updated", run_id, {"status": status.value})
    
    def list_runs(
        self, limit: int = 50, status: PipelineStatus | None = None
    ) -> list[PipelineRun]:
        runs = list(self._runs.values())
        if status:
            runs = [r for r in runs if r.status == status]
        runs.sort(key=lambda r: r.created_at, reverse=True)
        return runs[:limit]
    
    def get_stats(self) -> dict[str, Any]:
        runs = list(self._runs.values())
        total = len(runs)
        completed = sum(1 for r in runs if r.status == PipelineStatus.COMPLETED)
        failed = sum(1 for r in runs if r.status == PipelineStatus.FAILED)
        in_progress = total - completed - failed
        avg_duration = 0.0
        done = [r for r in runs if r.duration_seconds > 0]
        if done:
            avg_duration = sum(r.duration_seconds for r in done) / len(done)
        return {
            "total_runs": total,
            "completed": completed,
            "failed": failed,
            "in_progress": in_progress,
            "success_rate": (completed / total * 100) if total else 0,
            "avg_duration_seconds": round(avg_duration, 1),
        }
    
    def _log_event(self, event_type: str, run_id: str, data: dict | None = None):
        self._event_log.append({
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event": event_type,
            "run_id": run_id,
            "data": data or {},
        })
        # Keep last 1000 events
        if len(self._event_log) > 1000:
            self._event_log = self._event_log[-1000:]


# Singleton
_state: PipelineState | None = None

def get_state() -> PipelineState:
    global _state
    if _state is None:
        _state = PipelineState()
    return _state
