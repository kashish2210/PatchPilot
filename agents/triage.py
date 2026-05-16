"""
Triage Agent
=============
AI-powered severity classification and root cause analysis.
"""
from __future__ import annotations

import json
import logging
import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.supervisor import AIClient

from core.state import ErrorSignature, Severity, TriageResult

logger = logging.getLogger("patchpilot.agents.triage")

TRIAGE_SYSTEM_PROMPT = """You are a senior DevOps engineer specializing in CI/CD failure triage.
Given an error signature from a failed build, classify it and provide root cause analysis.

Respond with JSON:
{
  "severity": "low|medium|high|critical",
  "category": "syntax_error|type_error|dependency|test_failure|config|build|runtime|infrastructure|flaky",
  "root_cause": "concise root cause explanation",
  "confidence": 0.0-1.0,
  "suggested_approach": "how to fix this",
  "similar_issues": ["list of similar known issues or patterns"]
}

Severity guide:
- critical: Production blocker, security vulnerability, data loss risk
- high: Core functionality broken, all tests failing, build completely broken
- medium: Some tests failing, non-critical feature broken
- low: Warnings, style issues, flaky tests, minor config issues

Return ONLY valid JSON."""


class TriageAgent:
    """Classifies errors by severity and identifies root cause."""

    def __init__(self, ai: AIClient):
        self.ai = ai

    async def triage(self, error: ErrorSignature) -> TriageResult:
        prompt = f"""Triage this CI/CD error:

Error Type: {error.error_type}
Error Message: {error.error_message}
File: {error.file_path}
Line: {error.line_number}
Language: {error.language}
Framework: {error.framework}
Exit Code: {error.exit_code}

Stack Trace:
{error.stack_trace[:2000]}

Relevant Log:
{error.raw_snippet[:2000]}"""

        try:
            response, _, _ = await self.ai.generate(prompt=prompt, system=TRIAGE_SYSTEM_PROMPT)
            response = re.sub(r"```json?\s*", "", response).replace("```", "").strip()
            data = json.loads(response)
            data["severity"] = Severity(data.get("severity", "medium"))
            return TriageResult(**data)
        except Exception as e:
            logger.warning(f"AI triage failed: {e}. Using heuristic fallback.")
            return self._heuristic_triage(error)

    def _heuristic_triage(self, error: ErrorSignature) -> TriageResult:
        """Fallback heuristic-based triage."""
        severity = Severity.MEDIUM
        category = "unknown"
        msg = (error.error_message + error.error_type).lower()

        if any(k in msg for k in ["syntax", "indent", "parse"]):
            category = "syntax_error"
            severity = Severity.HIGH
        elif any(k in msg for k in ["import", "module", "package", "dependency", "not found"]):
            category = "dependency"
            severity = Severity.MEDIUM
        elif any(k in msg for k in ["assert", "test", "expect", "fail"]):
            category = "test_failure"
            severity = Severity.MEDIUM
        elif any(k in msg for k in ["type", "attribute", "undefined"]):
            category = "type_error"
            severity = Severity.HIGH
        elif any(k in msg for k in ["timeout", "connect", "network"]):
            category = "infrastructure"
            severity = Severity.LOW

        return TriageResult(
            severity=severity,
            category=category,
            root_cause=error.error_message,
            confidence=0.4,
            suggested_approach="Requires manual analysis",
        )
