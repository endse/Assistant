"""Unified notification dispatcher isolating errors per channel."""

from __future__ import annotations

from pathlib import Path

from research_agent.notifiers.base import NotificationPayload, Notifier
from research_agent.notifiers.email_notifier import EmailNotifier
from research_agent.notifiers.github_issue import GitHubIssueNotifier
from research_agent.notifiers.repo_archive import RepoArchiveNotifier
from research_agent.notifiers.telegram import TelegramNotifier
from research_agent.notifiers.webhooks import DiscordNotifier, SlackNotifier


class NotificationDispatcher:
    """Dispatches a report payload across configured notifiers."""

    def __init__(self, notifiers: list[Notifier] | None = None, root_dir: Path | None = None) -> None:
        if notifiers is not None:
            self._notifiers = {n.name: n for n in notifiers}
        else:
            root = root_dir or Path.cwd()
            built: list[Notifier] = [
                RepoArchiveNotifier(root),
                GitHubIssueNotifier(),
                TelegramNotifier(),
                DiscordNotifier(),
                SlackNotifier(),
                EmailNotifier(),
            ]
            self._notifiers = {n.name: n for n in built}

    def dispatch(
        self,
        payload: NotificationPayload,
        channels: list[str] | None = None,
        dry_run: bool = False,
    ) -> dict[str, str]:
        selected = channels or list(self._notifiers.keys())
        results: dict[str, str] = {}

        # Ensure repo_archive runs first so report_abs_path and report_url are populated
        ordered = (["repo_archive"] if "repo_archive" in selected else []) + [
            c for c in selected if c != "repo_archive"
        ]
        for channel in ordered:
            notifier = self._notifiers.get(channel)
            if notifier is None:
                results[channel] = "skipped:unknown"
                continue
            if dry_run:
                results[channel] = "dry_run"
                continue
            if not notifier.is_configured():
                results[channel] = "skipped:unconfigured"
                continue
            try:
                results[channel] = notifier.send(payload)
            except Exception as exc:
                results[channel] = f"error:{exc}"
        return results
