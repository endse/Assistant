"""Telegram Bot notifier: sends chunked summary messages AND full .md report document."""

from __future__ import annotations

import html
import os
from pathlib import Path

import httpx

from research_agent.notifiers.base import NotificationPayload, chunk_text


class TelegramNotifier:
    """Delivers executive summaries + full Markdown report attachments to Telegram."""

    name = "telegram"
    API_BASE = "https://api.telegram.org"

    def __init__(
        self,
        bot_token: str | None = None,
        chat_id: str | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.bot_token = (
            bot_token if bot_token is not None else os.environ.get("TELEGRAM_BOT_TOKEN", "")
        ).strip()
        self.chat_id = (
            chat_id if chat_id is not None else os.environ.get("TELEGRAM_CHAT_ID", "")
        ).strip()
        self._transport = transport

    def is_configured(self) -> bool:
        return bool(self.bot_token and self.chat_id)

    def send_text(self, text: str, chat_id: str | None = None) -> None:
        target_chat = (chat_id or self.chat_id).strip()
        if not self.bot_token or not target_chat:
            raise RuntimeError("Telegram bot token or chat_id missing")

        url = f"{self.API_BASE}/bot{self.bot_token}/sendMessage"
        with httpx.Client(timeout=30.0, transport=self._transport) as client:
            for chunk in chunk_text(text, 700):  # escaped worst case is 5x (& -> &amp;), stays under 4096
                escaped = html.escape(chunk)
                resp = client.post(
                    url,
                    json={
                        "chat_id": target_chat,
                        "text": escaped,
                        "parse_mode": "HTML",
                        "disable_web_page_preview": True,
                    },
                )
                if resp.status_code != 200:
                    raise RuntimeError(
                        f"Telegram sendMessage failed: {resp.status_code} {resp.text[:200]}"
                    )

    def send_document(
        self,
        file_path: Path,
        caption: str = "",
        chat_id: str | None = None,
    ) -> None:
        target_chat = (chat_id or self.chat_id).strip()
        if not self.bot_token or not target_chat or not file_path.exists():
            return
        url = f"{self.API_BASE}/bot{self.bot_token}/sendDocument"
        content = file_path.read_bytes()
        with httpx.Client(timeout=45.0, transport=self._transport) as client:
            resp = client.post(
                url,
                data={
                    "chat_id": target_chat,
                    "caption": caption[:1000],
                },
                files={"document": (file_path.name, content, "text/markdown")},
            )
            if resp.status_code != 200:
                raise RuntimeError(
                    f"Telegram sendDocument failed: {resp.status_code} {resp.text[:200]}"
                )

    def send(self, payload: NotificationPayload) -> str:
        target_chat = (payload.telegram_chat_id or self.chat_id).strip()
        if not self.bot_token or not target_chat:
            return "skipped:unconfigured"

        header = f"{payload.title}\n\n{payload.short_summary}"
        if payload.report_url:
            header += f"\n\nGitHub Report: {payload.report_url}"
        else:
            header += f"\n\nArchive: {payload.report_rel_path}"

        self.send_text(header, chat_id=target_chat)
        if payload.report_abs_path and payload.report_abs_path.exists():
            self.send_document(
                payload.report_abs_path,
                caption=f"Full report: {payload.title}"[:200],
                chat_id=target_chat,
            )
            return "sent:message+document"
        return "sent:message"
