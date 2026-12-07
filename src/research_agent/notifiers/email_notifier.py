"""Email notifier supporting Resend Free API (100/day) and standard SMTP (Gmail App Password)."""

from __future__ import annotations

import html
import os
import smtplib
from email.message import EmailMessage

import httpx

from research_agent.notifiers.base import NotificationPayload


class EmailNotifier:
    """Sends digests and deep-research reports via Resend API or SMTP."""

    name = "email"
    RESEND_URL = "https://api.resend.com/emails"

    def __init__(
        self,
        resend_api_key: str | None = None,
        email_from: str | None = None,
        email_to: str | None = None,
        smtp_host: str | None = None,
        smtp_port: int | None = None,
        smtp_user: str | None = None,
        smtp_password: str | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.resend_api_key = (
            resend_api_key
            if resend_api_key is not None
            else os.environ.get("RESEND_API_KEY", "")
        ).strip()
        self.email_from = (
            email_from if email_from is not None else os.environ.get("EMAIL_FROM", "")
        ).strip()
        self.email_to = (
            email_to if email_to is not None else os.environ.get("EMAIL_TO", "")
        ).strip()
        self.smtp_host = (
            smtp_host if smtp_host is not None else os.environ.get("SMTP_HOST", "")
        ).strip()
        self.smtp_port = int(
            smtp_port if smtp_port is not None else (os.environ.get("SMTP_PORT") or 587)
        )
        self.smtp_user = (
            smtp_user if smtp_user is not None else os.environ.get("SMTP_USER", "")
        ).strip()
        self.smtp_password = (
            smtp_password
            if smtp_password is not None
            else os.environ.get("SMTP_PASSWORD", "")
        ).strip()
        self._transport = transport

    def _has_resend(self) -> bool:
        return bool(self.resend_api_key and self.email_from and self.email_to)

    def _has_smtp(self) -> bool:
        return bool(self.smtp_host and self.smtp_user and self.smtp_password and (self.email_to or self.smtp_user))

    def is_configured(self) -> bool:
        return self._has_resend() or self._has_smtp()

    def send(self, payload: NotificationPayload) -> str:
        if not self.is_configured():
            return "skipped:unconfigured"

        html_body = (
            f"<h2>{html.escape(payload.title)}</h2>"
            f"<pre style='white-space:pre-wrap;font-family:system-ui,sans-serif;'>"
            f"{html.escape(payload.markdown_body[:25000])}</pre>"
        )
        if payload.report_url:
            html_body += f"<p><a href='{html.escape(payload.report_url)}'>View full report on GitHub</a></p>"

        if self._has_resend():
            recipients = [addr.strip() for addr in self.email_to.split(",") if addr.strip()]
            with httpx.Client(timeout=30.0, transport=self._transport) as client:
                resp = client.post(
                    self.RESEND_URL,
                    headers={"Authorization": f"Bearer {self.resend_api_key}"},
                    json={
                        "from": self.email_from,
                        "to": recipients,
                        "subject": payload.title[:200],
                        "text": payload.markdown_body,
                        "html": html_body,
                    },
                )
                if resp.status_code not in (200, 201):
                    raise RuntimeError(f"Resend API failed: {resp.status_code} {resp.text[:200]}")
            return "sent:resend"

        to_addr = self.email_to or self.smtp_user
        from_addr = self.email_from or self.smtp_user
        msg = EmailMessage()
        msg["Subject"] = payload.title[:200]
        msg["From"] = from_addr
        msg["To"] = to_addr
        msg.set_content(payload.markdown_body)
        msg.add_alternative(html_body, subtype="html")

        with smtplib.SMTP(self.smtp_host, self.smtp_port, timeout=30) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(self.smtp_user, self.smtp_password)
            server.send_message(msg)
        return "sent:smtp"
