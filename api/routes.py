"""
API Routes
===========
REST endpoints for pipeline status, history, manual triggers, and health checks.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel

from core.config import get_settings
from core.state import PipelineStatus, get_state
from core.supervisor import Supervisor

logger = logging.getLogger("patchpilot.api.routes")
router = APIRouter(prefix="/api", tags=["api"])
ui_router = APIRouter(tags=["ui"])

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
    job_id: str = ""
    raw_log: str = ""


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
        job_id=req.job_id,
        raw_log=req.raw_log,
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
        job_id=original.job_id,
        raw_log=original.raw_log,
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


# ── Config UI ─────────────────────────────────────────────────────────


def _load_env_map(env_path: str = ".env") -> dict[str, str]:
    try:
        raw = Path(env_path).read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    env_map: dict[str, str] = {}
    for line in raw.splitlines():
        if not line or line.lstrip().startswith("#"):
            continue
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        env_map[key.strip()] = value.strip()
    return env_map


def _write_env_map(updates: dict[str, str], env_path: str = ".env") -> None:
    try:
        lines = Path(env_path).read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        lines = []

    seen: set[str] = set()
    new_lines: list[str] = []
    for line in lines:
        if not line or line.lstrip().startswith("#") or "=" not in line:
            new_lines.append(line)
            continue
        key, _ = line.split("=", 1)
        key = key.strip()
        if key in updates:
            new_lines.append(f"{key}={updates[key]}")
            seen.add(key)
        else:
            new_lines.append(line)

    for key, value in updates.items():
        if key not in seen:
            new_lines.append(f"{key}={value}")

    Path(env_path).write_text("\n".join(new_lines) + "\n", encoding="utf-8")


def _bool_to_env(value: bool) -> str:
    return "true" if value else "false"


def _env_to_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _get_form_value(form: dict, key: str, default: str = "") -> str:
    value = form.get(key)
    return value if isinstance(value, str) else default


@ui_router.get("/ui", response_class=HTMLResponse)
async def config_ui():
    settings = get_settings()
    env_map = _load_env_map()

    sections = [
        {
            "title": "General",
            "fields": [
                {"key": "PATCHPILOT_APP_HOST", "label": "App host", "type": "text"},
                {"key": "PATCHPILOT_APP_PORT", "label": "App port", "type": "number"},
                {"key": "PATCHPILOT_LOG_LEVEL", "label": "Log level", "type": "select", "options": ["DEBUG", "INFO", "WARNING", "ERROR"]},
                {"key": "PATCHPILOT_DEBUG", "label": "Debug", "type": "bool"},
                {"key": "PATCHPILOT_SECRET_KEY", "label": "Secret key", "type": "secret"},
            ],
        },
        {
            "title": "AI Providers",
            "fields": [
                {"key": "PATCHPILOT_PRIMARY_PROVIDER", "label": "Primary provider", "type": "select", "options": ["gemini", "groq"]},
                {"key": "PATCHPILOT_FALLBACK_PROVIDER", "label": "Fallback provider", "type": "select", "options": ["gemini", "groq"]},
            ],
        },
        {
            "title": "Gemini",
            "fields": [
                {"key": "PATCHPILOT_GEMINI__API_KEY", "label": "API key", "type": "secret"},
                {"key": "PATCHPILOT_GEMINI__MODEL", "label": "Model", "type": "text"},
                {"key": "PATCHPILOT_GEMINI__PRO_MODEL", "label": "Pro model", "type": "text"},
                {"key": "PATCHPILOT_GEMINI__TEMPERATURE", "label": "Temperature", "type": "number", "step": "0.1"},
            ],
        },
        {
            "title": "Groq",
            "fields": [
                {"key": "PATCHPILOT_GROQ__API_KEY", "label": "API key", "type": "secret"},
                {"key": "PATCHPILOT_GROQ__MODEL", "label": "Model", "type": "text"},
                {"key": "PATCHPILOT_GROQ__FAST_MODEL", "label": "Fast model", "type": "text"},
            ],
        },
        {
            "title": "GitHub",
            "fields": [
                {"key": "PATCHPILOT_GITHUB__ENABLED", "label": "Enabled", "type": "bool"},
                {"key": "PATCHPILOT_GITHUB__TOKEN", "label": "Token", "type": "secret"},
                {"key": "PATCHPILOT_GITHUB__WEBHOOK_SECRET", "label": "Webhook secret", "type": "secret"},
                {"key": "PATCHPILOT_GITHUB__AUTO_CREATE_PR", "label": "Auto create PR", "type": "bool"},
                {"key": "PATCHPILOT_GITHUB__PR_DRAFT", "label": "PR draft", "type": "bool"},
                {"key": "PATCHPILOT_GITHUB__TARGET_BRANCH", "label": "Target branch", "type": "text"},
            ],
        },
        {
            "title": "GitLab",
            "fields": [
                {"key": "PATCHPILOT_GITLAB__ENABLED", "label": "Enabled", "type": "bool"},
                {"key": "PATCHPILOT_GITLAB__TOKEN", "label": "Token", "type": "secret"},
                {"key": "PATCHPILOT_GITLAB__API_URL", "label": "API URL", "type": "text"},
                {"key": "PATCHPILOT_GITLAB__WEBHOOK_SECRET", "label": "Webhook secret", "type": "secret"},
            ],
        },
        {
            "title": "Jenkins",
            "fields": [
                {"key": "PATCHPILOT_JENKINS__ENABLED", "label": "Enabled", "type": "bool"},
                {"key": "PATCHPILOT_JENKINS__URL", "label": "URL", "type": "text"},
                {"key": "PATCHPILOT_JENKINS__USERNAME", "label": "Username", "type": "text"},
                {"key": "PATCHPILOT_JENKINS__API_TOKEN", "label": "API token", "type": "secret"},
            ],
        },
        {
            "title": "CircleCI",
            "fields": [
                {"key": "PATCHPILOT_CIRCLECI__ENABLED", "label": "Enabled", "type": "bool"},
                {"key": "PATCHPILOT_CIRCLECI__API_TOKEN", "label": "API token", "type": "secret"},
            ],
        },
        {
            "title": "Slack",
            "fields": [
                {"key": "PATCHPILOT_SLACK__ENABLED", "label": "Enabled", "type": "bool"},
                {"key": "PATCHPILOT_SLACK__BOT_TOKEN", "label": "Bot token", "type": "secret"},
                {"key": "PATCHPILOT_SLACK__SIGNING_SECRET", "label": "Signing secret", "type": "secret"},
                {"key": "PATCHPILOT_SLACK__DEFAULT_CHANNEL", "label": "Default channel", "type": "text"},
            ],
        },
        {
            "title": "Sandbox",
            "fields": [
                {"key": "PATCHPILOT_SANDBOX__ENABLED", "label": "Enabled", "type": "bool"},
                {"key": "PATCHPILOT_SANDBOX__TIMEOUT", "label": "Timeout (sec)", "type": "number"},
                {"key": "PATCHPILOT_SANDBOX__MEMORY_LIMIT", "label": "Memory limit", "type": "text"},
                {"key": "PATCHPILOT_SANDBOX__NETWORK_ENABLED", "label": "Network enabled", "type": "bool"},
            ],
        },
        {
            "title": "Pipeline",
            "fields": [
                {"key": "PATCHPILOT_PIPELINE__MAX_RETRIES", "label": "Max retries", "type": "number"},
                {"key": "PATCHPILOT_PIPELINE__AUTO_MERGE", "label": "Auto merge", "type": "bool"},
                {"key": "PATCHPILOT_PIPELINE__DRY_RUN", "label": "Dry run", "type": "bool"},
                {"key": "PATCHPILOT_PIPELINE__SEVERITY_THRESHOLD", "label": "Severity threshold", "type": "select", "options": ["low", "medium", "high", "critical"]},
            ],
        },
    ]

    def get_value(key: str) -> str:
        if key in env_map:
            return env_map[key]
        return ""

    ui_html = f"""
<!doctype html>
<html lang=\"en\">
<head>
  <meta charset=\"utf-8\" />
  <meta name=\"viewport\" content=\"width=device-width, initial-scale=1\" />
  <title>PatchPilot Config</title>
  <style>
    @import url('https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@400;600;700&family=IBM+Plex+Mono:wght@400;600&display=swap');
    :root {{
      --bg-1: #0f172a;
      --bg-2: #1f2937;
      --card: #0b1220;
      --accent: #22d3ee;
      --accent-2: #f59e0b;
      --text: #e2e8f0;
      --muted: #94a3b8;
      --border: #1e293b;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: 'Space Grotesk', sans-serif;
      color: var(--text);
      background: radial-gradient(1200px 600px at 15% -10%, #1e3a8a 0%, transparent 60%),
                  radial-gradient(1000px 700px at 85% -20%, #0f766e 0%, transparent 55%),
                  linear-gradient(180deg, var(--bg-1), var(--bg-2));
      min-height: 100vh;
    }}
    header {{
      padding: 32px 28px 12px;
      display: flex;
      align-items: baseline;
      justify-content: space-between;
      gap: 12px;
    }}
    h1 {{ margin: 0; font-size: 28px; letter-spacing: 0.5px; }}
    .subtitle {{ color: var(--muted); font-size: 14px; }}
    .wrap {{ max-width: 1200px; margin: 0 auto; padding: 0 20px 48px; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 16px; }}
    .card {{ background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 16px; }}
    .card h2 {{ margin: 0 0 10px; font-size: 18px; }}
    .field {{ margin-bottom: 12px; }}
    label {{ display: block; font-size: 13px; color: var(--muted); margin-bottom: 6px; }}
    input, select, textarea {{
      width: 100%;
      padding: 10px 12px;
      border-radius: 10px;
      border: 1px solid var(--border);
      background: #0f172a;
      color: var(--text);
      font-family: 'IBM Plex Mono', monospace;
      font-size: 13px;
    }}
    textarea {{
      min-height: 180px;
      resize: vertical;
      line-height: 1.45;
    }}
    .row {{ display: flex; gap: 12px; align-items: center; }}
    .checkbox {{ width: auto; }}
    .badge {{ display: inline-block; background: rgba(34, 211, 238, 0.1); color: var(--accent); padding: 2px 8px; border-radius: 999px; font-size: 12px; }}
    .actions {{ display: flex; gap: 12px; padding: 18px 0; }}
    button {{
      background: linear-gradient(135deg, var(--accent), var(--accent-2));
      border: none; color: #0b1220; font-weight: 700;
      padding: 10px 16px; border-radius: 10px; cursor: pointer;
    }}
    .hint {{ color: var(--muted); font-size: 12px; }}
    footer {{ color: var(--muted); font-size: 12px; margin-top: 10px; }}
  </style>
</head>
<body>
  <div class=\"wrap\">
    <header>
      <div>
        <h1>PatchPilot Config</h1>
        <div class=\"subtitle\">Edit .env settings and reload runtime config.</div>
      </div>
      <div class=\"badge\">{settings.app_name} v0.1.0</div>
    </header>

        <section class=\"grid\" style=\"margin-bottom: 18px;\">
            <div class=\"card\">
                <h2>Manual Trigger</h2>
                <div class=\"field\">
                    <label for=\"trigger_platform\">Platform</label>
                    <select id=\"trigger_platform\">
                        <option value=\"github\">GitHub</option>
                        <option value=\"gitlab\">GitLab</option>
                        <option value=\"jenkins\">Jenkins</option>
                        <option value=\"circleci\">CircleCI</option>
                    </select>
                </div>
                <div class=\"field\">
                    <label for=\"trigger_repo\">Repo / Job</label>
                    <input id=\"trigger_repo\" type=\"text\" placeholder=\"owner/repo or job name\" />
                </div>
                <div class=\"field\">
                    <label for=\"trigger_branch\">Branch</label>
                    <input id=\"trigger_branch\" type=\"text\" value=\"main\" />
                </div>
                <div class=\"field\">
                    <label for=\"trigger_build\">Build URL (optional)</label>
                    <input id=\"trigger_build\" type=\"text\" placeholder=\"https://...\" />
                </div>
                <div class=\"field\">
                    <label for=\"trigger_log\">Paste CI log (optional)</label>
                    <textarea id=\"trigger_log\" placeholder=\"Paste a failed build log here to run the AI agents without connecting a CI provider.\"></textarea>
                </div>
                <div class=\"actions\">
                    <button type=\"button\" onclick=\"triggerRun()\">Trigger</button>
                    <div class=\"hint\" id=\"trigger_result\"></div>
                </div>
            </div>
            <div class=\"card\">
                <h2>Recent Runs</h2>
                <div class=\"hint\" id=\"runs_hint\">Loading...</div>
                <div id=\"runs_list\"></div>
            </div>
        </section>

    <form method=\"post\" action=\"/ui/save\">
      <div class=\"grid\">
"""

    for section in sections:
        ui_html += f"<section class=\"card\"><h2>{section['title']}</h2>"
        for field in section["fields"]:
            key = field["key"]
            ftype = field["type"]
            label = field["label"]
            value = get_value(key)

            if ftype == "bool":
                checked = "checked" if _env_to_bool(value, False) else ""
                ui_html += (
                    f"<div class=\"field row\">"
                    f"<input class=\"checkbox\" type=\"checkbox\" name=\"{key}\" {checked} />"
                    f"<label>{label}</label>"
                    f"</div>"
                )
            elif ftype == "select":
                options = field.get("options", [])
                ui_html += f"<div class=\"field\"><label for=\"{key}\">{label}</label>"
                ui_html += f"<select name=\"{key}\" id=\"{key}\">"
                for opt in options:
                    selected = "selected" if value.lower() == opt.lower() else ""
                    ui_html += f"<option value=\"{opt}\" {selected}>{opt}</option>"
                ui_html += "</select></div>"
            elif ftype == "secret":
                status = "set" if value else "empty"
                ui_html += (
                    f"<div class=\"field\"><label for=\"{key}\">{label}"
                    f" <span class=\"badge\">{status}</span></label>"
                    f"<input type=\"password\" id=\"{key}\" name=\"{key}\" placeholder=\"Leave blank to keep current\" />"
                    f"</div>"
                )
            else:
                step = field.get("step")
                step_attr = f" step=\"{step}\"" if step else ""
                ui_html += (
                    f"<div class=\"field\"><label for=\"{key}\">{label}</label>"
                    f"<input type=\"{ftype}\" id=\"{key}\" name=\"{key}\" value=\"{value}\"{step_attr} />"
                    f"</div>"
                )

        ui_html += "</section>"

    ui_html += """
      </div>
      <div class=\"actions\">
        <button type=\"submit\">Save configuration</button>
        <div class=\"hint\">Secrets are never displayed. Leave blank to keep existing values.</div>
      </div>
    </form>

    <footer>
      This updates .env and reloads settings for new requests. Restart the server for all changes to take effect.
    </footer>
  </div>

    <script>
        async function triggerRun() {
            const payload = {
                platform: document.getElementById('trigger_platform').value,
                repo_full_name: document.getElementById('trigger_repo').value.trim(),
                branch: document.getElementById('trigger_branch').value.trim(),
                build_url: document.getElementById('trigger_build').value.trim(),
                raw_log: document.getElementById('trigger_log').value,
            };

            const result = document.getElementById('trigger_result');
            result.textContent = 'Triggering...';

            try {
                const res = await fetch('/api/trigger', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(payload),
                });
                const data = await res.json();
                if (!res.ok) {
                    result.textContent = data.detail || 'Trigger failed';
                    return;
                }
                result.textContent = `Triggered: ${data.run_id}`;
                loadRuns();
            } catch (err) {
                result.textContent = 'Trigger failed';
            }
        }

        function renderRuns(runs) {
            const list = document.getElementById('runs_list');
            const hint = document.getElementById('runs_hint');
            if (!runs.length) {
                hint.textContent = 'No runs yet.';
                list.innerHTML = '';
                return;
            }
            hint.textContent = '';
            list.innerHTML = runs.map(r => {
                const title = `${r.platform} • ${r.repo_full_name || 'n/a'}`;
                const status = r.status || 'unknown';
                const severity = r.severity || 'n/a';
                return `<div style="padding:8px 0; border-bottom:1px solid #1e293b;">
                    <div style="font-weight:600;">${title}</div>
                    <div class="hint">${status} • severity: ${severity} • run: ${r.run_id}</div>
                </div>`;
            }).join('');
        }

        async function loadRuns() {
            try {
                const res = await fetch('/api/runs?limit=8');
                const data = await res.json();
                renderRuns(data.runs || []);
            } catch (err) {
                document.getElementById('runs_hint').textContent = 'Failed to load runs.';
            }
        }

        loadRuns();
    </script>
</body>
</html>
"""

    return HTMLResponse(ui_html)


@ui_router.post("/ui/save")
async def save_config(request: Request):
    form = dict(await request.form())
    env_map = _load_env_map()

    updates: dict[str, str] = {}
    for key, value in form.items():
        if key.endswith("__API_KEY") or key.endswith("_TOKEN") or "SECRET" in key:
            if value:
                updates[key] = value
            else:
                # Preserve existing secret when blank
                if key in env_map:
                    updates[key] = env_map[key]
            continue

        if key in {"PATCHPILOT_DEBUG", "PATCHPILOT_GITHUB__ENABLED", "PATCHPILOT_GITHUB__AUTO_CREATE_PR", "PATCHPILOT_GITHUB__PR_DRAFT",
                   "PATCHPILOT_GITLAB__ENABLED", "PATCHPILOT_JENKINS__ENABLED", "PATCHPILOT_CIRCLECI__ENABLED",
                   "PATCHPILOT_SLACK__ENABLED", "PATCHPILOT_SANDBOX__ENABLED", "PATCHPILOT_SANDBOX__NETWORK_ENABLED",
                   "PATCHPILOT_PIPELINE__AUTO_MERGE", "PATCHPILOT_PIPELINE__DRY_RUN"}:
            updates[key] = _bool_to_env(True)
            continue

        updates[key] = value

    # Handle unchecked checkboxes (missing keys)
    bool_keys = [
        "PATCHPILOT_DEBUG",
        "PATCHPILOT_GITHUB__ENABLED",
        "PATCHPILOT_GITHUB__AUTO_CREATE_PR",
        "PATCHPILOT_GITHUB__PR_DRAFT",
        "PATCHPILOT_GITLAB__ENABLED",
        "PATCHPILOT_JENKINS__ENABLED",
        "PATCHPILOT_CIRCLECI__ENABLED",
        "PATCHPILOT_SLACK__ENABLED",
        "PATCHPILOT_SANDBOX__ENABLED",
        "PATCHPILOT_SANDBOX__NETWORK_ENABLED",
        "PATCHPILOT_PIPELINE__AUTO_MERGE",
        "PATCHPILOT_PIPELINE__DRY_RUN",
    ]
    for key in bool_keys:
        if key not in form:
            updates[key] = _bool_to_env(False)

    _write_env_map(updates)
    get_settings(reload=True)

    return RedirectResponse(url="/ui", status_code=303)
