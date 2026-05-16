"""
Fix Generator Agent
====================
Generates code patches using AI (Gemini primary, Groq fallback).
Produces unified diffs with explanations.
"""
from __future__ import annotations

import json
import logging
import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.supervisor import AIClient

from core.state import FixAttempt, PipelineRun

logger = logging.getLogger("patchpilot.agents.fix_generator")

FIX_SYSTEM_PROMPT = """You are an expert software engineer who fixes CI/CD build failures.
Given an error analysis and research context, generate a precise code fix.

Respond with JSON:
{
  "explanation": "clear explanation of what was wrong and how this fix resolves it",
  "files_modified": ["list of file paths modified"],
  "patch_diff": "unified diff format patch that can be applied with `git apply`"
}

Rules:
- Generate a MINIMAL fix - change only what's necessary
- Use proper unified diff format with --- a/ and +++ b/ prefixes
- Include enough context lines (3) for unambiguous application
- Handle edge cases and don't introduce new issues
- If the fix requires a new dependency, include the requirements/package.json change

Return ONLY valid JSON."""


class FixGeneratorAgent:
    """Generates code fixes from error analysis and research context."""

    def __init__(self, ai: AIClient):
        self.ai = ai

    async def generate(self, run: PipelineRun, attempt: int = 1) -> FixAttempt:
        error = run.error_signature
        triage = run.triage_result
        research = run.research_context

        prompt = f"""Generate a fix for this CI/CD failure (attempt {attempt}):

ERROR DETAILS:
- Type: {error.error_type}
- Message: {error.error_message}
- File: {error.file_path}:{error.line_number}
- Language: {error.language}
- Framework: {error.framework}

TRIAGE:
- Category: {triage.category}
- Root Cause: {triage.root_cause}
- Suggested Approach: {triage.suggested_approach}

RESEARCH CONTEXT:
{research[:3000]}

RELEVANT CODE/LOG:
{error.raw_snippet[:2000]}
{error.stack_trace[:1000]}"""

        # Add previous attempt feedback if retrying
        if attempt > 1 and run.fix_attempts:
            prev = run.fix_attempts[-1]
            prompt += f"""

PREVIOUS ATTEMPT FAILED VALIDATION:
{prev.validation_output[:1000]}

Generate a DIFFERENT fix that addresses the validation failure."""

        try:
            # Use pro model for fix generation
            response, provider, model = await self.ai.generate(
                prompt=prompt, system=FIX_SYSTEM_PROMPT, use_pro=True
            )
            response = re.sub(r"```json?\s*", "", response).replace("```", "").strip()
            data = json.loads(response)

            return FixAttempt(
                attempt_number=attempt,
                patch_diff=data.get("patch_diff", ""),
                explanation=data.get("explanation", ""),
                files_modified=data.get("files_modified", []),
                ai_provider=provider,
                ai_model=model,
            )
        except Exception as e:
            logger.error(f"Fix generation failed (attempt {attempt}): {e}")
            return FixAttempt(
                attempt_number=attempt,
                explanation=f"Fix generation failed: {e}",
                ai_provider="error",
            )
