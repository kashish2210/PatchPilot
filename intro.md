# 🚀 PatchPilot Implementation Plan

## Vision
PatchPilot is an AI-powered CI/CD failure analysis and auto-remediation platform. It watches CI/CD pipelines, analyzes failure logs using AI (Gemini primary, Groq fallback), generates fixes, validates them in sandboxes, and creates PRs automatically.

---

## Architecture Overview

```mermaid
graph TD
    A[CI/CD Webhook] --> B[Log Loader Agent]
    B --> C[Log Parser Agent]
    C --> D[Triage Agent]
    D --> E[Research Agent]
    E --> F[Fix Generator Agent]
    F --> G[Validator Agent]
    G --> H{Valid?}
    H -->|Yes| I[PR Creator Agent]
    H -->|No| F
    I --> J[Notifier Agent]
    
    K[Web Config UI] --> L[Config Manager]
    L --> M[(SQLite/JSON Config Store)]
    M --> A
    M --> B
    M --> D
```

---

## Module Breakdown

### 1. Core (`core/`)
| File | Purpose |
|------|---------|
| `config.py` | Pydantic settings management, API key storage, provider configuration |
| `state.py` | Pipeline state machine, event tracking, run history |
| `supervisor.py` | Orchestrates the agent pipeline, manages retries, fallback logic |

### 2. Agents (`agents/`)
| File | Purpose |
|------|---------|
| `log_loader.py` | Fetches logs from GitHub Actions, GitLab CI, Jenkins, CircleCI |
| `log_parser.py` | Extracts error signatures, stack traces, exit codes |
| `triage.py` | AI-powered severity classification and root cause hypothesis |
| `research.py` | Searches docs, StackOverflow, previous fixes for solutions |
| `fix_generator.py` | Generates code patches using Gemini/Groq |
| `validator.py` | Runs generated fixes in Docker sandbox |
| `pr_creator.py` | Creates PRs on GitHub/GitLab with fix + explanation |
| `notifier.py` | Sends notifications via Slack, email, webhooks |

### 3. Integrations (`integrations/`)
| File | Purpose |
|------|---------|
| `github.py` | Full GitHub API: repos, PRs, Actions logs, webhooks, checks |
| `gitlab.py` | Full GitLab API: projects, MRs, CI pipelines, jobs |  
| `jenkins.py` | Jenkins REST API: jobs, builds, console output, triggers |
| `circleci.py` | CircleCI API: pipelines, workflows, job logs |
| `slack.py` | Slack Bot API: notifications, interactive messages |

### 4. API (`api/`)
| File | Purpose |
|------|---------|
| `webhook.py` | Webhook receivers for GitHub, GitLab, Jenkins, CircleCI |
| `routes.py` | REST API + Web Config UI (FastAPI + Jinja2 templates) |

### 5. Sandbox (`sandbox/`)
| File | Purpose |
|------|---------|
| `docker_runner.py` | Manages Docker containers for testing fixes |
| `patch_applier.py` | Applies generated patches to cloned repos |

### 6. Web Configuration UI
- Built into `api/routes.py` using FastAPI + embedded HTML/JS
- Dashboard for configuring: API keys (Gemini, Groq), GitHub/GitLab/Jenkins tokens
- Live pipeline status, run history, manual trigger

---

## AI Provider Strategy

```
Primary: Google Gemini (gemini-2.0-flash / gemini-2.5-pro)
Fallback: Groq (llama-3.3-70b-versatile / mixtral-8x7b-32768)
```

- Automatic fallback on rate limits, timeouts, or errors
- Configurable per-task model selection
- Token usage tracking and cost estimation

---

## Key Design Decisions

1. **Pydantic Settings** for type-safe configuration with `.env` support
2. **FastAPI** for both webhook handling and web UI
3. **Async throughout** for high-throughput webhook processing
4. **SQLite** for local config/state, upgradeable to PostgreSQL
5. **Docker-in-Docker** sandbox for safe patch validation
6. **Jinja2 embedded templates** for zero-dependency web config UI
