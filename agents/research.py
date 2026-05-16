"""
Research Agent
===============
Gathers additional context for fix generation by searching documentation,
known patterns, and generating solution hypotheses via AI.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.supervisor import AIClient

from core.state import ErrorSignature, TriageResult

logger = logging.getLogger("patchpilot.agents.research")

RESEARCH_SYSTEM_PROMPT = """You are a senior software engineer researching solutions for CI/CD failures.
Given an error and triage, provide actionable research context that will help generate a fix.

Include:
1. Common causes of this exact error pattern
2. Specific fix patterns (with code examples if applicable)
3. Configuration changes that might be needed
4. Related dependency version issues
5. Links or references to relevant documentation

Be concise but thorough. Focus on ACTIONABLE information."""


class ResearchAgent:
    """Researches solutions and gathers context for fix generation."""

    def __init__(self, ai: AIClient):
        self.ai = ai

    async def research(self, error: ErrorSignature, triage: TriageResult) -> str:
        prompt = f"""Research solutions for this CI/CD failure:

Error: {error.error_type}: {error.error_message}
File: {error.file_path}:{error.line_number}
Language: {error.language}
Framework: {error.framework}

Triage:
- Severity: {triage.severity.value}
- Category: {triage.category}
- Root Cause: {triage.root_cause}
- Suggested Approach: {triage.suggested_approach}

Stack Trace (excerpt):
{error.stack_trace[:1500]}

Provide research context and potential solutions."""

        try:
            response, provider, model = await self.ai.generate(
                prompt=prompt, system=RESEARCH_SYSTEM_PROMPT, use_pro=True
            )
            logger.info(f"Research completed via {provider}/{model}")
            return response
        except Exception as e:
            logger.error(f"Research failed: {e}")
            return f"Research unavailable. Error: {error.error_message}. Triage: {triage.root_cause}"
