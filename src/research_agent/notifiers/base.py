"""Base notification payload, protocol, and text chunking utilities."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol


def write_github_step_summary(markdown_text: str) -> None:
    """Append Markdown summary to $GITHUB_STEP_SUMMARY when running in GitHub Actions."""
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if not summary_path:
        return
    try:
        path = Path(summary_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(markdown_text.rstrip() + "\n\n")
    except OSError:
        pass


@dataclass
class NotificationPayload:
    """Unified payload delivered across archive, issue, chat, and email channels."""

    title: str
    short_summary: str
    markdown_body: str
    report_rel_path: str
    report_abs_path: Path | None = None
    report_url: str = ""
    labels: list[str] = field(default_factory=list)
    issue_number: int | None = None
    telegram_chat_id: str | None = None


class Notifier(Protocol):
    name: str

    def is_configured(self) -> bool: ...

    def send(self, payload: NotificationPayload) -> str: ...


def chunk_text(text: str, limit: int) -> list[str]:
    """Split text on line boundaries without exceeding limit."""
    if len(text) <= limit:
        return [text]

    chunks: list[str] = []
    current_lines: list[str] = []
    current_len = 0

    for line in text.splitlines(keepends=True):
        if len(line) > limit:
            if current_lines:
                chunks.append("".join(current_lines).rstrip())
                current_lines = []
                current_len = 0
            for idx in range(0, len(line), limit):
                chunks.append(line[idx : idx + limit])
            continue

        if current_len + len(line) > limit and current_lines:
            chunks.append("".join(current_lines).rstrip())
            current_lines = [line]
            current_len = len(line)
        else:
            current_lines.append(line)
            current_len += len(line)

    if current_lines:
        chunks.append("".join(current_lines).rstrip())
    return chunks
