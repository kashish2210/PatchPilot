"""
Notifier Agent
===============
Sends notifications via Slack (and extensible to email, webhooks, etc.)
about pipeline results.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.config import PatchPilotSettings
    from core.state import PipelineRun

from core.state import PipelineStatus

logger = logging.getLogger("patchpilot.agents.notifier")


class NotifierAgent:
    """Sends notifications about pipeline results."""

    def __init__(self, settings: PatchPilotSettings):
        self.settings = settings

    async def notify(self, run: PipelineRun):
        """Send notifications for a completed pipeline run."""
        if self.settings.slack.enabled:
            await self._notify_slack(run)

    async def _notify_slack(self, run: PipelineRun):
        """Send Slack notification."""
        import httpx

        cfg = self.settings.slack
        is_success = run.status == PipelineStatus.COMPLETED

        if is_success and not cfg.notify_on_fix:
            return
        if not is_success and not cfg.notify_on_failure:
            return

        color = "#36a64f" if is_success else "#dc3545"
        status_text = "Fix Generated" if is_success else "Fix Failed"
        triage = run.triage_result

        blocks = [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": f"PatchPilot: {status_text}"}
            },
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*Repo:*\n{run.repo_full_name}"},
                    {"type": "mrkdwn", "text": f"*Branch:*\n{run.branch}"},
                    {"type": "mrkdwn", "text": f"*Severity:*\n{triage.severity.value if triage else 'N/A'}"},
                    {"type": "mrkdwn", "text": f"*Category:*\n{triage.category if triage else 'N/A'}"},
                ]
            },
        ]

        if is_success and run.pr_url:
            blocks.append({
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*PR:* <{run.pr_url}|View Pull Request>"},
            })

        if triage and triage.root_cause:
            blocks.append({
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*Root Cause:*\n{triage.root_cause[:500]}"},
            })

        payload = {
            "channel": cfg.default_channel,
            "blocks": blocks,
            "attachments": [{"color": color, "text": ""}],
        }

        headers = {
            "Authorization": f"Bearer {cfg.bot_token.get_secret_value()}",
            "Content-Type": "application/json",
        }

        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.post(
                    "https://slack.com/api/chat.postMessage",
                    headers=headers,
                    json=payload,
                )
                if resp.status_code == 200:
                    data = resp.json()
                    if not data.get("ok"):
                        logger.error(f"Slack API error: {data.get('error')}")
                    else:
                        logger.info(f"Slack notification sent to {cfg.default_channel}")
        except Exception as e:
            logger.error(f"Slack notification failed: {e}")
