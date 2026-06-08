"""
Patch Applier
==============
Clones repositories and applies generated patches for validation.
"""
from __future__ import annotations

import asyncio
import logging
import tempfile
from pathlib import Path
from urllib.parse import quote, urlparse

logger = logging.getLogger("patchpilot.sandbox.patch_applier")


class PatchApplier:
    """Clones repos and applies generated unified-diff patches."""

    async def setup_workspace(
        self, repo_full_name: str, branch: str, commit_sha: str = "", clone_url: str = "",
    ) -> str:
        """Clone the repository into a temporary workspace directory."""
        work_dir = tempfile.mkdtemp(prefix="patchpilot_")
        clone_url = clone_url or f"https://github.com/{repo_full_name}.git"

        clone_cmd = ["git", "clone", "--depth", "1", "--branch", branch, clone_url, work_dir]
        proc = await asyncio.create_subprocess_exec(
            *clone_cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        stdout, _ = await proc.communicate()

        if proc.returncode != 0:
            raise RuntimeError(f"Git clone failed: {stdout.decode()}")

        if commit_sha:
            checkout = await asyncio.create_subprocess_exec(
                "git", "checkout", commit_sha,
                cwd=work_dir,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            await checkout.communicate()

        logger.info(f"Workspace ready: {work_dir}")
        return work_dir

    @staticmethod
    def gitlab_clone_url(server_url: str, repo_full_name: str, token: str) -> str:
        host = urlparse(server_url).netloc
        return f"https://oauth2:{quote(token, safe='')}@{host}/{repo_full_name}.git"

    async def apply_patch(self, work_dir: str, patch_diff: str) -> tuple[bool, str]:
        """Apply a unified diff patch to the workspace."""
        patch_file = Path(work_dir) / ".patchpilot_fix.patch"
        patch_file.write_text(patch_diff, encoding="utf-8")

        proc = await asyncio.create_subprocess_exec(
            "git", "apply", "--check", "--recount", str(patch_file),
            cwd=work_dir,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        check_out, _ = await proc.communicate()

        if proc.returncode != 0:
            # Try with --3way as fallback
            proc2 = await asyncio.create_subprocess_exec(
                "git", "apply", "--3way", "--recount", str(patch_file),
                cwd=work_dir,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            out2, _ = await proc2.communicate()
            if proc2.returncode != 0:
                return False, f"Patch apply failed:\n{check_out.decode()}\n{out2.decode()}"

        # Actually apply
        proc3 = await asyncio.create_subprocess_exec(
            "git", "apply", "--recount", str(patch_file),
            cwd=work_dir,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        out3, _ = await proc3.communicate()
        if proc3.returncode != 0:
            return False, f"Patch apply failed: {out3.decode()}"

        patch_file.unlink(missing_ok=True)
        return True, "Patch applied successfully"

    async def cleanup(self, work_dir: str):
        """Remove workspace directory."""
        import shutil
        try:
            shutil.rmtree(work_dir, ignore_errors=True)
        except Exception as e:
            logger.warning(f"Cleanup failed for {work_dir}: {e}")
