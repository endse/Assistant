"""Discord and Slack webhook notifiers."""

from __future__ import annotations

import os

import httpx

from research_agent.notifiers.base import NotificationPayload, chunk_text


class DiscordNotifier:
    """Posts chunked Markdown summaries to a Discord webhook URL."""

    name = "discord"

    def __init__(
        self,
        webhook_url: str | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.webhook_url = (
            webhook_url
            if webhook_url is not None
            else os.environ.get("DISCORD_WEBHOOK_URL", "")
        ).strip()
        self._transport = transport

    def is_configured(self) -> bool:
        return bool(self.webhook_url)

    def send(self, payload: NotificationPayload) -> str:
        if not self.is_configured():
            return "skipped:unconfigured"

        msg = f"**{payload.title}**\n\n{payload.short_summary}"
        if payload.report_url:
            msg += f"\n\nFull Report: {payload.report_url}"
        else:
            msg += f"\n\nPath: `{payload.report_rel_path}`"

        with httpx.Client(timeout=30.0, transport=self._transport) as client:
            for chunk in chunk_text(msg, 1900):
                resp = client.post(self.webhook_url, json={"content": chunk})
                if resp.status_code not in (200, 204):
                    raise RuntimeError(f"Discord webhook failed: {resp.status_code} {resp.text[:200]}")
        return "sent:discord"


class SlackNotifier:
    """Posts formatted summaries to a Slack incoming webhook URL."""

    name = "slack"

    def __init__(
        self,
        webhook_url: str | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.webhook_url = (
            webhook_url if webhook_url is not None else os.environ.get("SLACK_WEBHOOK_URL", "")
        ).strip()
        self._transport = transport

    def is_configured(self) -> bool:
        return bool(self.webhook_url)

    def send(self, payload: NotificationPayload) -> str:
        if not self.is_configured():
            return "skipped:unconfigured"

        msg = f"*{payload.title}*\n\n{payload.short_summary}"
        if payload.report_url:
            msg += f"\n\n<{payload.report_url}|Read Full Report>"
        else:
            msg += f"\n\nArchive: `{payload.report_rel_path}`"

        with httpx.Client(timeout=30.0, transport=self._transport) as client:
            for chunk in chunk_text(msg, 3500):
                resp = client.post(self.webhook_url, json={"text": chunk})
                if resp.status_code not in (200, 204):
                    raise RuntimeError(f"Slack webhook failed: {resp.status_code} {resp.text[:200]}")
        return "sent:slack"
