"""
PatchPilot Configuration Management
====================================
Centralized, type-safe configuration using Pydantic Settings.
AI Providers: Gemini (primary) + Groq (fallback)
"""
from __future__ import annotations
import json, os
from enum import Enum
from pathlib import Path
from typing import Optional
from pydantic import BaseModel, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

class AIProvider(str, Enum):
    GEMINI = "gemini"
    GROQ = "groq"

class LogLevel(str, Enum):
    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"

class CIPlatform(str, Enum):
    GITHUB = "github"
    GITLAB = "gitlab"
    JENKINS = "jenkins"
    CIRCLECI = "circleci"

# --- AI Provider Configs ---
class GeminiConfig(BaseModel):
    api_key: SecretStr = Field(default=SecretStr(""))
    model: str = Field(default="gemini-2.0-flash")
    pro_model: str = Field(default="gemini-2.5-pro")
    temperature: float = Field(default=0.3, ge=0.0, le=2.0)
    max_output_tokens: int = Field(default=8192)
    timeout: int = Field(default=60)
    max_retries: int = Field(default=3)

class GroqConfig(BaseModel):
    api_key: SecretStr = Field(default=SecretStr(""))
    model: str = Field(default="llama-3.3-70b-versatile")
    fast_model: str = Field(default="llama-3.1-8b-instant")
    temperature: float = Field(default=0.3, ge=0.0, le=2.0)
    max_tokens: int = Field(default=8192)
    timeout: int = Field(default=30)
    max_retries: int = Field(default=3)

# --- Integration Configs ---
class GitHubConfig(BaseModel):
    """GitHub.com / GHES: PAT or App auth, webhooks, Actions, PRs, checks."""
    enabled: bool = False
    token: SecretStr = Field(default=SecretStr(""))
    app_id: Optional[int] = None
    app_private_key: SecretStr = Field(default=SecretStr(""))
    app_installation_id: Optional[int] = None
    api_url: str = "https://api.github.com"
    webhook_secret: SecretStr = Field(default=SecretStr(""))
    auto_create_pr: bool = True
    pr_draft: bool = True
    pr_labels: list[str] = ["patchpilot", "automated-fix"]
    pr_reviewers: list[str] = []
    pr_assignees: list[str] = []
    target_branch: str = "main"
    fix_branch_prefix: str = "patchpilot/fix-"
    watched_repos: list[str] = []
    ignored_repos: list[str] = []
    watched_workflows: list[str] = []
    rate_limit_buffer: int = 100

    @property
    def is_app_auth(self) -> bool:
        return self.app_id is not None and self.app_private_key.get_secret_value() != ""

class GitLabConfig(BaseModel):
    """GitLab.com / self-hosted: tokens, CI/CD pipelines, MRs."""
    enabled: bool = False
    token: SecretStr = Field(default=SecretStr(""))
    token_type: str = "personal"
    api_url: str = "https://gitlab.com/api/v4"
    server_url: str = "https://gitlab.com"
    webhook_secret: SecretStr = Field(default=SecretStr(""))
    auto_create_mr: bool = True
    mr_draft: bool = True
    mr_labels: list[str] = ["patchpilot", "automated-fix"]
    mr_reviewers: list[str] = []
    mr_assignees: list[str] = []
    target_branch: str = "main"
    fix_branch_prefix: str = "patchpilot/fix-"
    remove_source_branch: bool = True
    squash_on_merge: bool = True
    watched_projects: list[str] = []
    ignored_projects: list[str] = []
    watched_groups: list[str] = []
    include_trace: bool = True
    max_trace_lines: int = 5000

class JenkinsConfig(BaseModel):
    """Jenkins LTS: REST API, console output, pipeline builds."""
    enabled: bool = False
    url: str = "http://localhost:8080"
    username: str = ""
    api_token: SecretStr = Field(default=SecretStr(""))
    use_crumb: bool = True
    ssl_verify: bool = True
    ca_cert: str = ""
    webhook_token: SecretStr = Field(default=SecretStr(""))
    generic_webhook_token: SecretStr = Field(default=SecretStr(""))
    auto_trigger_rebuild: bool = False
    max_console_lines: int = 10000
    fetch_artifacts: bool = True
    watched_jobs: list[str] = []
    ignored_jobs: list[str] = []
    watched_folders: list[str] = []
    build_result_filter: list[str] = ["FAILURE", "UNSTABLE"]
    multibranch_support: bool = True
    polling_enabled: bool = False
    polling_interval: int = 60

class CircleCIConfig(BaseModel):
    enabled: bool = False
    api_token: SecretStr = Field(default=SecretStr(""))
    api_url: str = "https://circleci.com/api/v2"
    webhook_secret: SecretStr = Field(default=SecretStr(""))
    watched_projects: list[str] = []
    max_log_lines: int = 5000

class SlackConfig(BaseModel):
    enabled: bool = False
    bot_token: SecretStr = Field(default=SecretStr(""))
    signing_secret: SecretStr = Field(default=SecretStr(""))
    default_channel: str = "#patchpilot"
    notify_on_fix: bool = True
    notify_on_pr: bool = True
    notify_on_failure: bool = True

class SandboxConfig(BaseModel):
    enabled: bool = True
    docker_host: str = "unix:///var/run/docker.sock"
    base_image: str = "python:3.12-slim"
    timeout: int = 300
    memory_limit: str = "512m"
    cpu_limit: float = 1.0
    network_enabled: bool = False
    max_concurrent: int = 3
    cleanup_after: bool = True

class PipelineConfig(BaseModel):
    max_retries: int = 3
    auto_merge: bool = False
    dry_run: bool = False
    concurrent_runs: int = 5
    dedup_window: int = 3600
    severity_threshold: str = "medium"
    log_retention_days: int = 30

# --- Main Settings ---
class PatchPilotSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="PATCHPILOT_", env_nested_delimiter="__",
        env_file=".env", env_file_encoding="utf-8", extra="ignore",
    )
    app_name: str = "PatchPilot"
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    log_level: LogLevel = LogLevel.INFO
    debug: bool = False
    secret_key: SecretStr = Field(default=SecretStr("change-me-in-production"))
    config_file: str = "patchpilot_config.json"
    primary_provider: AIProvider = AIProvider.GEMINI
    fallback_provider: AIProvider = AIProvider.GROQ
    gemini: GeminiConfig = Field(default_factory=GeminiConfig)
    groq: GroqConfig = Field(default_factory=GroqConfig)
    github: GitHubConfig = Field(default_factory=GitHubConfig)
    gitlab: GitLabConfig = Field(default_factory=GitLabConfig)
    jenkins: JenkinsConfig = Field(default_factory=JenkinsConfig)
    circleci: CircleCIConfig = Field(default_factory=CircleCIConfig)
    slack: SlackConfig = Field(default_factory=SlackConfig)
    sandbox: SandboxConfig = Field(default_factory=SandboxConfig)
    pipeline: PipelineConfig = Field(default_factory=PipelineConfig)

    def get_provider_config(self, provider: AIProvider | None = None):
        provider = provider or self.primary_provider
        return self.gemini if provider == AIProvider.GEMINI else self.groq

    def get_enabled_integrations(self) -> list[str]:
        return [n for n, cfg in [
            ("github", self.github), ("gitlab", self.gitlab),
            ("jenkins", self.jenkins), ("circleci", self.circleci),
            ("slack", self.slack),
        ] if cfg.enabled]

    def save_runtime_config(self, filepath: str | None = None):
        fp = filepath or self.config_file
        Path(fp).write_text(json.dumps(self.model_dump(mode="json"), indent=2, default=str))

    @classmethod
    def load_runtime_config(cls, filepath: str = "patchpilot_config.json"):
        if Path(filepath).exists():
            return cls(**json.loads(Path(filepath).read_text()))
        return cls()

_settings: PatchPilotSettings | None = None

def get_settings(reload: bool = False) -> PatchPilotSettings:
    global _settings
    if _settings is None or reload:
        _settings = PatchPilotSettings()
    return _settings
