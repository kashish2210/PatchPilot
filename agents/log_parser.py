"""
Log Parser Agent
=================
Uses AI to extract structured error information from raw CI/CD logs.
Identifies error type, file, line, stack trace, language, and framework.
"""
from __future__ import annotations

import json
import logging
import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.supervisor import AIClient

from core.state import ErrorSignature

logger = logging.getLogger("patchpilot.agents.log_parser")

PARSER_SYSTEM_PROMPT = """You are a CI/CD log analysis expert. Given a raw build log, extract the primary error information.

Respond with a JSON object containing:
{
  "error_type": "the type of error (e.g., SyntaxError, CompilationError, TestFailure, DependencyError, ConfigError)",
  "error_message": "the primary error message",
  "file_path": "the file where the error occurred (if identifiable)",
  "line_number": null or integer line number,
  "stack_trace": "relevant stack trace snippet (max 30 lines)",
  "exit_code": null or integer exit code,
  "language": "programming language (python, java, javascript, go, rust, etc.)",
  "framework": "framework or build tool (pytest, maven, npm, cargo, etc.)",
  "raw_snippet": "the most relevant 50 lines around the error"
}

Focus on the ROOT CAUSE, not symptoms. If there are multiple errors, focus on the first/primary one.
Return ONLY valid JSON, no markdown fences."""


class LogParserAgent:
    """Parses raw CI/CD logs into structured error signatures using AI."""

    def __init__(self, ai: AIClient):
        self.ai = ai

    async def parse(self, raw_log: str) -> ErrorSignature:
        """Parse raw log into an ErrorSignature."""
        # Pre-process: trim to last N lines if too long
        lines = raw_log.split("\n")
        if len(lines) > 500:
            raw_log = "\n".join(lines[-500:])

        # Try regex-based fast parsing first
        quick = self._quick_parse(raw_log)

        prompt = f"Analyze this CI/CD build log and extract the error information:\n\n```\n{raw_log}\n```"
        if quick:
            prompt += f"\n\nHint - quick regex found: {json.dumps(quick)}"

        try:
            response, provider, model = await self.ai.generate(
                prompt=prompt, system=PARSER_SYSTEM_PROMPT
            )
            # Parse JSON response
            # Strip markdown fences if present
            response = re.sub(r"```json?\s*", "", response)
            response = response.replace("```", "").strip()
            data = json.loads(response)
            return ErrorSignature(**data)
        except Exception as e:
            logger.warning(f"AI parsing failed: {e}. Using regex fallback.")
            return ErrorSignature(**(quick or {"raw_snippet": raw_log[-2000:]}))

    def _quick_parse(self, log: str) -> dict | None:
        """Fast regex-based log parsing for common patterns."""
        result = {}

        # Python traceback
        tb_match = re.search(
            r'File "([^"]+)", line (\d+).*?\n\s*(.+)\n(\w+Error: .+)',
            log, re.DOTALL
        )
        if tb_match:
            result["file_path"] = tb_match.group(1)
            result["line_number"] = int(tb_match.group(2))
            result["error_type"] = tb_match.group(4).split(":")[0]
            result["error_message"] = tb_match.group(4)
            result["language"] = "python"

        # Java/Maven
        java_match = re.search(r"\[ERROR\]\s+(.+\.java):\[(\d+),\d+\]\s+(.+)", log)
        if java_match:
            result["file_path"] = java_match.group(1)
            result["line_number"] = int(java_match.group(2))
            result["error_message"] = java_match.group(3)
            result["language"] = "java"
            result["framework"] = "maven"

        # Node.js
        node_match = re.search(r"((?:TypeError|ReferenceError|SyntaxError):.+)\n\s+at .+\((.+):(\d+):\d+\)", log)
        if node_match:
            result["error_message"] = node_match.group(1)
            result["file_path"] = node_match.group(2)
            result["line_number"] = int(node_match.group(3))
            result["language"] = "javascript"

        # Exit code
        exit_match = re.search(r"(?:exit code|exited with|Process completed with exit code)\s*:?\s*(\d+)", log, re.IGNORECASE)
        if exit_match:
            result["exit_code"] = int(exit_match.group(1))

        return result if result else None
