"""GitHub Issues notifier using built-in GITHUB_TOKEN."""

from __future__ import annotations

import os

import httpx

from research_agent.notifiers.base import NotificationPayload, chunk_text


class GitHubIssueNotifier:
    """Posts digests as GitHub Issues or replies directly to research-request issues."""

    name = "github_issue"
    API_BASE = "https://api.github.com"

    def __init__(
        self,
        token: str | None = None,
        repository: str | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.token = (token if token is not None else os.environ.get("GITHUB_TOKEN", "")).strip()
        self.repository = (
            repository if repository is not None else os.environ.get("GITHUB_REPOSITORY", "")
        ).strip()
        self._transport = transport

    def is_configured(self) -> bool:
        return bool(self.token and self.repository and "/" in self.repository)

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    def send(self, payload: NotificationPayload) -> str:
        if not self.is_configured():
            return "skipped:unconfigured"

        link_line = f"\n\n**Full Archive Path:** `{payload.report_rel_path}`"
        if payload.report_url:
            link_line += f" ([View on GitHub]({payload.report_url}))"

        body = payload.markdown_body + link_line
        chunks = chunk_text(body, 62000)

        with httpx.Client(timeout=30.0, transport=self._transport) as client:
            if payload.issue_number:
                comment_url = f"{self.API_BASE}/repos/{self.repository}/issues/{payload.issue_number}/comments"
                for idx, chunk in enumerate(chunks):
                    prefix = f"*(Part {idx + 1}/{len(chunks)})*\n\n" if len(chunks) > 1 else ""
                    resp = client.post(
                        comment_url,
                        headers=self._headers(),
                        json={"body": prefix + chunk},
                    )
                    if resp.status_code not in (200, 201):
                        raise RuntimeError(f"GitHub comment failed: {resp.status_code} {resp.text[:200]}")

                labels_url = f"{self.API_BASE}/repos/{self.repository}/issues/{payload.issue_number}/labels"
                client.post(
                    labels_url,
                    headers=self._headers(),
                    json={"labels": ["research-completed"]},
                )
                return f"commented:issue#{payload.issue_number}"

            issues_url = f"{self.API_BASE}/repos/{self.repository}/issues"
            resp = client.post(
                issues_url,
                headers=self._headers(),
                json={
                    "title": payload.title[:250],
                    "body": chunks[0],
                    "labels": payload.labels or ["research-digest"],
                },
            )
            if resp.status_code not in (200, 201):
                raise RuntimeError(f"GitHub issue create failed: {resp.status_code} {resp.text[:200]}")
            issue_num = resp.json().get("number")
            for idx, extra in enumerate(chunks[1:], start=2):
                client.post(
                    f"{issues_url}/{issue_num}/comments",
                    headers=self._headers(),
                    json={"body": f"*(Continued Part {idx}/{len(chunks)})*\n\n" + extra},
                )
            return f"created:issue#{issue_num}"
