"""Multi-channel notification delivery package."""

from research_agent.notifiers.base import NotificationPayload, Notifier, chunk_text
from research_agent.notifiers.dispatcher import NotificationDispatcher
from research_agent.notifiers.email_notifier import EmailNotifier
from research_agent.notifiers.github_issue import GitHubIssueNotifier
from research_agent.notifiers.repo_archive import RepoArchiveNotifier
from research_agent.notifiers.telegram import TelegramNotifier
from research_agent.notifiers.webhooks import DiscordNotifier, SlackNotifier

__all__ = [
    "DiscordNotifier",
    "EmailNotifier",
    "GitHubIssueNotifier",
    "NotificationDispatcher",
    "NotificationPayload",
    "Notifier",
    "RepoArchiveNotifier",
    "SlackNotifier",
    "TelegramNotifier",
    "chunk_text",
]
