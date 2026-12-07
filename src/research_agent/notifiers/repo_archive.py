"""GitHub repository Markdown archiver and README.md dashboard updater."""

from __future__ import annotations

import os
import re
from pathlib import Path

from research_agent.kb.store import KnowledgeBaseStore
from research_agent.notifiers.base import NotificationPayload

DASHBOARD_START = "<!-- DASHBOARD:START -->"
DASHBOARD_END = "<!-- DASHBOARD:END -->"


def build_github_blob_url(rel_path: str) -> str:
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    branch = os.environ.get("GITHUB_BRANCH", "main").strip() or "main"
    if not repo:
        return ""
    norm = rel_path.replace("\\", "/").lstrip("/")
    return f"https://github.com/{repo}/blob/{branch}/{norm}"


class RepoArchiveNotifier:
    """Writes report Markdown files into the repo and updates the README dashboard."""

    name = "repo_archive"

    def __init__(self, root_dir: str | Path) -> None:
        self.root_dir = Path(root_dir).resolve()

    def is_configured(self) -> bool:
        return True

    def send(self, payload: NotificationPayload) -> str:
        rel_clean = payload.report_rel_path.replace("\\", "/").lstrip("/")
        target = self.root_dir / rel_clean
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(payload.markdown_body.rstrip() + "\n", encoding="utf-8")
        payload.report_abs_path = target
        if not payload.report_url:
            payload.report_url = build_github_blob_url(rel_clean)
        self.update_readme_dashboard()
        return f"saved:{rel_clean}"

    def update_readme_dashboard(self) -> None:
        readme_path = self.root_dir / "README.md"
        if not readme_path.exists():
            return
        content = readme_path.read_text(encoding="utf-8")
        if DASHBOARD_START not in content or DASHBOARD_END not in content:
            return

        kb_stats = KnowledgeBaseStore(self.root_dir).stats()
        daily_files = sorted(
            (self.root_dir / "digests" / "daily").glob("*.md"), reverse=True
        )[:5] if (self.root_dir / "digests" / "daily").exists() else []
        weekly_files = sorted(
            (self.root_dir / "digests" / "weekly").glob("*.md"), reverse=True
        )[:4] if (self.root_dir / "digests" / "weekly").exists() else []
        deep_files = sorted(
            (self.root_dir / "reports" / "deep-research").glob("*.md"), reverse=True
        )[:6] if (self.root_dir / "reports" / "deep-research").exists() else []

        lines = [
            DASHBOARD_START,
            "## Research Dashboard",
            "",
            (
                f"- **Knowledge Base:** `{kb_stats['total_papers']}` papers "
                f"(`{kb_stats['deep_analyzed_papers']}` deeply analyzed) | "
                f"`{kb_stats['total_articles']}` news/articles | "
                f"`{kb_stats['checkpoints']}` checkpoints"
            ),
            "",
            "### Latest Daily Radars",
        ]
        if daily_files:
            lines.extend(
                f"- [{p.stem}](digests/daily/{p.name})" for p in daily_files
            )
        else:
            lines.append("- *No daily digests yet.*")

        lines.extend(["", "### Heavy Deep-Research Reports"])
        if deep_files:
            lines.extend(
                f"- [{p.stem}](reports/deep-research/{p.name})" for p in deep_files
            )
        else:
            lines.append("- *No deep-research reports yet.*")

        lines.extend(["", "### Weekly Syntheses"])
        if weekly_files:
            lines.extend(
                f"- [{p.stem}](digests/weekly/{p.name})" for p in weekly_files
            )
        else:
            lines.append("- *No weekly syntheses yet.*")

        lines.append(DASHBOARD_END)
        new_block = "\n".join(lines)
        pattern = re.compile(
            re.escape(DASHBOARD_START) + r"[\s\S]*?" + re.escape(DASHBOARD_END)
        )
        updated = pattern.sub(new_block, content, count=1)
        readme_path.write_text(updated, encoding="utf-8")
