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
        raw_log = self._normalize_log(raw_log)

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
        frame_match = re.search(r'File "([^"]+)", line (\d+)', log)
        py_error_match = re.search(r"((?:\w+Error|\w+Exception): .+)", log)
        if frame_match and py_error_match:
            result["file_path"] = frame_match.group(1)
            result["line_number"] = int(frame_match.group(2))
            result["error_type"] = py_error_match.group(1).split(":", 1)[0]
            result["error_message"] = py_error_match.group(1)
            result["language"] = "python"

        # Python single-line exception fallback
        if py_error_match and "error_message" not in result:
            result["error_type"] = py_error_match.group(1).split(":", 1)[0]
            result["error_message"] = py_error_match.group(1)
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

        if result:
            result["raw_snippet"] = self._error_window(log)

        return result if result else None

    def _normalize_log(self, log: str) -> str:
        """Remove CI decorations that obscure stack traces."""
        ansi = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
        log = ansi.sub("", log)

        cleaned = []
        for line in log.splitlines():
            line = re.sub(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d+Z\s+\d\d[OE]\s?", "", line)
            line = re.sub(r"^section_(?:start|end):[^ ]+\s?", "", line)
            if line == "+":
                continue
            cleaned.append(line.rstrip())

        return "\n".join(cleaned)

    def _error_window(self, log: str, radius: int = 12) -> str:
        lines = log.splitlines()
        markers = ("Traceback", "Error:", "Exception:", "ERROR: Job failed", "exit code")
        for idx, line in enumerate(lines):
            if any(marker in line for marker in markers):
                start = max(0, idx - radius)
                end = min(len(lines), idx + radius + 1)
                return "\n".join(lines[start:end])
        return "\n".join(lines[-50:])
