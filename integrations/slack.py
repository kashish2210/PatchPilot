"""
Slack Integration
==================
Slack Bot API client for sending structured notifications.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import time

import httpx

from core.config import SlackConfig

logger = logging.getLogger("patchpilot.integrations.slack")


class SlackClient:
    """Slack Bot API client for notifications."""

    SLACK_API = "https://slack.com/api"

    def __init__(self, config: SlackConfig):
        self.config = config

    @property
    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.config.bot_token.get_secret_value()}",
            "Content-Type": "application/json",
        }

    def verify_request(self, timestamp: str, body: str, signature: str) -> bool:
        """Verify Slack request signature."""
        secret = self.config.signing_secret.get_secret_value()
        if not secret:
            return True
        # Check timestamp freshness (5 min)
        if abs(time.time() - int(timestamp)) > 300:
            return False
        sig_basestring = f"v0:{timestamp}:{body}"
        expected = "v0=" + hmac.new(
            secret.encode(), sig_basestring.encode(), hashlib.sha256
        ).hexdigest()
        return hmac.compare_digest(expected, signature)

    async def send_message(
        self, channel: str, text: str, blocks: list | None = None
    ) -> dict:
        async with httpx.AsyncClient(timeout=10) as client:
            payload: dict = {"channel": channel, "text": text}
            if blocks:
                payload["blocks"] = blocks
            resp = await client.post(
                f"{self.SLACK_API}/chat.postMessage",
                headers=self._headers, json=payload,
            )
            data = resp.json()
            if not data.get("ok"):
                logger.error(f"Slack error: {data.get('error')}")
            return data

    async def send_thread_reply(
        self, channel: str, thread_ts: str, text: str, blocks: list | None = None
    ) -> dict:
        async with httpx.AsyncClient(timeout=10) as client:
            payload: dict = {"channel": channel, "text": text, "thread_ts": thread_ts}
            if blocks:
                payload["blocks"] = blocks
            resp = await client.post(
                f"{self.SLACK_API}/chat.postMessage",
                headers=self._headers, json=payload,
            )
            return resp.json()

    async def update_message(self, channel: str, ts: str, text: str, blocks: list | None = None) -> dict:
        async with httpx.AsyncClient(timeout=10) as client:
            payload: dict = {"channel": channel, "ts": ts, "text": text}
            if blocks:
                payload["blocks"] = blocks
            resp = await client.post(
                f"{self.SLACK_API}/chat.update",
                headers=self._headers, json=payload,
            )
            return resp.json()

    async def upload_file(self, channel: str, content: str, filename: str, title: str = "") -> dict:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                f"{self.SLACK_API}/files.upload",
                headers={"Authorization": self._headers["Authorization"]},
                data={"channels": channel, "content": content, "filename": filename, "title": title or filename},
            )
            return resp.json()

    async def test_connection(self) -> bool:
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.post(f"{self.SLACK_API}/auth.test", headers=self._headers)
                return resp.json().get("ok", False)
        except Exception:
            return False
