"""
PatchPilot Supervisor
======================
Orchestrates the agent pipeline from log ingestion to PR creation.
Manages AI provider fallback, retries, and concurrent run limits.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from core.config import AIProvider, get_settings
from core.state import (
    FixAttempt, PipelineRun, PipelineState, PipelineStatus, get_state,
)

logger = logging.getLogger("patchpilot.supervisor")


class AIClient:
    """Unified AI client with automatic fallback from Gemini to Groq."""

    def __init__(self):
        self.settings = get_settings()
        self._gemini_client = None
        self._groq_client = None

    async def _call_gemini(self, prompt: str, system: str = "", use_pro: bool = False) -> str:
        """Call Google Gemini API."""
        import google.generativeai as genai

        cfg = self.settings.gemini
        genai.configure(api_key=cfg.api_key.get_secret_value())
        model_name = cfg.pro_model if use_pro else cfg.model
        model = genai.GenerativeModel(
            model_name=model_name,
            system_instruction=system or None,
        )
        gen_config = genai.GenerationConfig(
            temperature=cfg.temperature,
            max_output_tokens=cfg.max_output_tokens,
        )
        response = await asyncio.to_thread(
            model.generate_content, prompt, generation_config=gen_config
        )
        return response.text

    async def _call_groq(self, prompt: str, system: str = "", use_fast: bool = False) -> str:
        """Call Groq API."""
        from groq import Groq

        cfg = self.settings.groq
        client = Groq(api_key=cfg.api_key.get_secret_value())
        model_name = cfg.fast_model if use_fast else cfg.model
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        response = await asyncio.to_thread(
            client.chat.completions.create,
            model=model_name,
            messages=messages,
            temperature=cfg.temperature,
            max_tokens=cfg.max_tokens,
        )
        return response.choices[0].message.content

    async def generate(
        self,
        prompt: str,
        system: str = "",
        use_pro: bool = False,
        provider: AIProvider | None = None,
    ) -> tuple[str, str, str]:
        """
        Generate AI response with automatic fallback.
        Returns: (response_text, provider_used, model_used)
        """
        primary = provider or self.settings.primary_provider
        fallback = self.settings.fallback_provider

        # Try primary
        try:
            if primary == AIProvider.GEMINI:
                text = await self._call_gemini(prompt, system, use_pro)
                model = self.settings.gemini.pro_model if use_pro else self.settings.gemini.model
                return text, "gemini", model
            else:
                text = await self._call_groq(prompt, system)
                return text, "groq", self.settings.groq.model
        except Exception as e:
            logger.warning(f"Primary provider {primary} failed: {e}. Falling back to {fallback}.")

        # Try fallback
        try:
            if fallback == AIProvider.GROQ:
                text = await self._call_groq(prompt, system)
                return text, "groq", self.settings.groq.model
            else:
                text = await self._call_gemini(prompt, system, use_pro)
                model = self.settings.gemini.pro_model if use_pro else self.settings.gemini.model
                return text, "gemini", model
        except Exception as e:
            logger.error(f"Fallback provider {fallback} also failed: {e}")
            raise RuntimeError(f"All AI providers failed. Primary: {primary}, Fallback: {fallback}") from e


class Supervisor:
    """Orchestrates the full PatchPilot pipeline."""

    def __init__(self):
        self.settings = get_settings()
        self.state = get_state()
        self.ai = AIClient()
        self._semaphore = asyncio.Semaphore(self.settings.pipeline.concurrent_runs)

    async def run_pipeline(self, run: PipelineRun) -> PipelineRun:
        """Execute the full pipeline for a single run."""
        async with self._semaphore:
            return await self._execute_pipeline(run)

    async def _execute_pipeline(self, run: PipelineRun) -> PipelineRun:
        from agents.log_loader import LogLoaderAgent
        from agents.log_parser import LogParserAgent
        from agents.triage import TriageAgent
        from agents.research import ResearchAgent
        from agents.fix_generator import FixGeneratorAgent
        from agents.validator import ValidatorAgent
        from agents.pr_creator import PRCreatorAgent
        from agents.notifier import NotifierAgent

        start = time.time()
        try:
            # Step 1: Load log
            if run.raw_log.strip():
                logger.info(f"[{run.run_id}] Using raw log supplied with the run")
            else:
                run.update_status(PipelineStatus.LOADING_LOG)
                loader = LogLoaderAgent(self.settings)
                run.raw_log = await loader.load(run)

            # Step 2: Parse log
            run.update_status(PipelineStatus.PARSING)
            parser = LogParserAgent(self.ai)
            run.error_signature = await parser.parse(run.raw_log)
            run.parsed_log = run.error_signature.raw_snippet

            # Step 3: Triage
            run.update_status(PipelineStatus.TRIAGING)
            triager = TriageAgent(self.ai)
            run.triage_result = await triager.triage(run.error_signature)

            # Check severity threshold
            severity_order = ["low", "medium", "high", "critical"]
            threshold = self.settings.pipeline.severity_threshold
            if severity_order.index(run.triage_result.severity.value) < severity_order.index(threshold):
                run.update_status(PipelineStatus.SKIPPED, f"Severity {run.triage_result.severity} below threshold {threshold}")
                return run

            # Step 4: Research
            run.update_status(PipelineStatus.RESEARCHING)
            researcher = ResearchAgent(self.ai)
            run.research_context = await researcher.research(run.error_signature, run.triage_result)

            # Step 5: Generate Fix (with retries)
            run.update_status(PipelineStatus.GENERATING_FIX)
            fixer = FixGeneratorAgent(self.ai)
            for attempt_num in range(1, self.settings.pipeline.max_retries + 1):
                fix = await fixer.generate(run, attempt_num)
                run.fix_attempts.append(fix)

                # Step 6: Validate
                if self.settings.sandbox.enabled and run.repo_full_name and run.commit_sha:
                    run.update_status(PipelineStatus.VALIDATING)
                    validator = ValidatorAgent(self.settings)
                    fix.validation_passed, fix.validation_output = await validator.validate(run, fix)
                    if fix.validation_passed:
                        break
                else:
                    fix.validation_passed = True
                    fix.validation_output = "Validation skipped - no repository checkout context or sandbox disabled"
                    break

            if not run.fix_attempts or not run.latest_fix.validation_passed:
                run.update_status(PipelineStatus.FAILED, "All fix attempts failed validation")
                return run

            # Step 7: Create PR
            if not self.settings.pipeline.dry_run:
                run.update_status(PipelineStatus.CREATING_PR)
                pr_creator = PRCreatorAgent(self.settings)
                pr_url, pr_number = await pr_creator.create(run)
                run.pr_url = pr_url
                run.pr_number = pr_number

            # Step 8: Notify
            run.update_status(PipelineStatus.NOTIFYING)
            notifier = NotifierAgent(self.settings)
            await notifier.notify(run)

            run.update_status(PipelineStatus.COMPLETED)

        except Exception as e:
            logger.exception(f"Pipeline run {run.run_id} failed")
            run.update_status(PipelineStatus.FAILED, str(e))

        run.duration_seconds = time.time() - start
        return run

    async def handle_webhook(self, platform: str, payload: dict[str, Any]) -> PipelineRun:
        """Create and execute a pipeline run from a webhook payload."""
        run = self.state.create_run(platform=platform)
        # Extract common fields based on platform
        if platform == "github":
            run.repo_full_name = payload.get("repository", {}).get("full_name", "")
            run.branch = payload.get("workflow_run", {}).get("head_branch", "")
            run.commit_sha = payload.get("workflow_run", {}).get("head_sha", "")
            run.build_url = payload.get("workflow_run", {}).get("html_url", "")
            run.workflow_name = payload.get("workflow_run", {}).get("name", "")
        elif platform == "gitlab":
            attrs = payload.get("object_attributes", {})
            pipeline_id = attrs.get("id") or payload.get("pipeline_id")
            job_id = payload.get("build_id") or payload.get("job", {}).get("id")
            run.repo_full_name = payload.get("project", {}).get("path_with_namespace", "")
            run.branch = (
                payload.get("ref")
                or attrs.get("ref")
                or payload.get("build_ref", "")
            ).replace("refs/heads/", "")
            run.commit_sha = payload.get("sha") or attrs.get("sha") or payload.get("build_sha", "")
            run.build_url = (
                payload.get("build_url")
                or attrs.get("url")
                or str(pipeline_id or "")
            )
            run.workflow_name = str(pipeline_id or "")
            run.job_name = payload.get("build_name", "")
            run.job_id = str(job_id or "")
        elif platform == "jenkins":
            run.repo_full_name = payload.get("project", {}).get("full_name", "")
            run.branch = payload.get("branch", "")
            run.build_url = payload.get("build", {}).get("url", "")
        elif platform == "circleci":
            run.repo_full_name = payload.get("project", {}).get("slug", "")
            run.branch = payload.get("pipeline", {}).get("vcs", {}).get("branch", "")
            run.commit_sha = payload.get("pipeline", {}).get("vcs", {}).get("revision", "")

        # Execute pipeline in background
        asyncio.create_task(self.run_pipeline(run))
        return run
