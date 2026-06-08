"""
Validator Agent
================
Validates generated fixes by applying them in a Docker sandbox
and running the project's test suite.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.config import PatchPilotSettings
    from core.state import FixAttempt, PipelineRun

logger = logging.getLogger("patchpilot.agents.validator")


class ValidatorAgent:
    """Validates fixes by running them in an isolated Docker sandbox."""

    def __init__(self, settings: PatchPilotSettings):
        self.settings = settings

    async def validate(self, run: PipelineRun, fix: FixAttempt) -> tuple[bool, str]:
        """
        Apply the fix in a sandbox and run tests.
        Returns (passed: bool, output: str).
        """
        if not self.settings.sandbox.enabled:
            return True, "Sandbox disabled - skipping validation"

        if not fix.patch_diff:
            return False, "No patch diff to validate"

        try:
            from sandbox.docker_runner import DockerRunner
            from sandbox.patch_applier import PatchApplier

            runner = DockerRunner(self.settings.sandbox)

            # Clone repo and apply patch
            applier = PatchApplier()
            clone_url = ""
            if run.platform == "gitlab":
                clone_url = applier.gitlab_clone_url(
                    self.settings.gitlab.server_url,
                    run.repo_full_name,
                    self.settings.gitlab.token.get_secret_value(),
                )

            work_dir = await applier.setup_workspace(run.repo_full_name, run.branch, run.commit_sha, clone_url)
            apply_ok, apply_out = await applier.apply_patch(work_dir, fix.patch_diff)

            if not apply_ok:
                return False, f"Patch apply failed:\n{apply_out}"

            # Run tests in container
            exit_code, output = await runner.run(
                work_dir=work_dir,
                language=run.error_signature.language if run.error_signature else "python",
                framework=run.error_signature.framework if run.error_signature else "",
            )

            passed = exit_code == 0
            return passed, output

        except Exception as e:
            logger.error(f"Validation error: {e}")
            return False, f"Validation infrastructure error: {e}"
