"""
Docker Runner
==============
Manages Docker containers for testing generated fixes in isolation.
Supports configurable resource limits, timeouts, and auto-cleanup.
"""
from __future__ import annotations

import asyncio
import logging
import shutil
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.config import SandboxConfig

logger = logging.getLogger("patchpilot.sandbox.docker_runner")

# Language-specific test commands
TEST_COMMANDS = {
    "python": {
        "pytest": "pip install -r requirements.txt 2>/dev/null; python -m pytest -x --tb=short",
        "unittest": "python -m unittest discover -s tests",
        "": "pip install -r requirements.txt 2>/dev/null; python -m pytest -x --tb=short 2>/dev/null || python -m unittest discover",
    },
    "javascript": {
        "jest": "npm ci --silent && npm test",
        "mocha": "npm ci --silent && npx mocha",
        "": "npm ci --silent && npm test",
    },
    "java": {
        "maven": "mvn test -B -q",
        "gradle": "./gradlew test --no-daemon -q",
        "": "mvn test -B -q 2>/dev/null || ./gradlew test --no-daemon -q",
    },
    "go": {
        "": "go test ./... -count=1",
    },
    "rust": {
        "": "cargo test 2>&1",
    },
}

# Language-specific Docker images
DOCKER_IMAGES = {
    "python": "python:3.12-slim",
    "javascript": "node:20-slim",
    "java": "maven:3.9-eclipse-temurin-21",
    "go": "golang:1.22-alpine",
    "rust": "rust:1.77-slim",
}


class DockerRunner:
    """Runs code in Docker containers for safe validation."""

    def __init__(self, config: SandboxConfig):
        self.config = config

    async def run(
        self, work_dir: str, language: str = "python", framework: str = "",
    ) -> tuple[int, str]:
        """
        Run tests in a Docker container.
        Returns (exit_code, output).
        """
        image = DOCKER_IMAGES.get(language, self.config.base_image)
        test_cmd = self._get_test_command(language, framework)

        docker_cmd = [
            "docker", "run", "--rm",
            "--memory", self.config.memory_limit,
            f"--cpus={self.config.cpu_limit}",
            "-v", f"{work_dir}:/workspace",
            "-w", "/workspace",
        ]

        if not self.config.network_enabled:
            docker_cmd.extend(["--network", "none"])

        docker_cmd.extend([image, "sh", "-c", test_cmd])

        logger.info(f"Running sandbox: {' '.join(docker_cmd[:8])}...")

        try:
            proc = await asyncio.create_subprocess_exec(
                *docker_cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )

            try:
                stdout, _ = await asyncio.wait_for(
                    proc.communicate(), timeout=self.config.timeout
                )
            except asyncio.TimeoutError:
                proc.kill()
                return 1, f"Sandbox timeout ({self.config.timeout}s exceeded)"

            output = stdout.decode("utf-8", errors="replace")
            return proc.returncode or 0, output

        except FileNotFoundError:
            return 1, "Docker not found. Install Docker to enable sandbox validation."
        except Exception as e:
            return 1, f"Docker error: {e}"

    def _get_test_command(self, language: str, framework: str) -> str:
        lang_cmds = TEST_COMMANDS.get(language, {})
        return lang_cmds.get(framework, lang_cmds.get("", "echo 'No test command configured'"))

    async def check_docker(self) -> bool:
        """Check if Docker is available and running."""
        try:
            proc = await asyncio.create_subprocess_exec(
                "docker", "info",
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await proc.wait()
            return proc.returncode == 0
        except Exception:
            return False
