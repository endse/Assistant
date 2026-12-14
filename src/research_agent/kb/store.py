"""Git-friendly JSONL + Markdown Knowledge Base with ephemeral SQLite FTS5 BM25 index."""

from __future__ import annotations

import json
import os
import re
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from research_agent.models import NewsItem, PaperRecord
from research_agent.sources.dedup import merge_two_papers


def _safe_filename(canonical_id: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]+", "_", canonical_id).strip("_")[:120]


def _atomic_write_text(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _sanitize_fts_query(query: str) -> str:
    tokens = re.findall(r"[a-zA-Z0-9_+#.\-]{1,}", query.lower())
    if not tokens:
        return ""
    return " OR ".join(f'"{t}"' for t in tokens[:12])


class KnowledgeBaseStore:
    """Manages canonical JSONL, per-paper Markdown notes, checkpoints, and SQLite FTS5."""

    def __init__(self, root_dir: str | Path) -> None:
        self.root_dir = Path(root_dir).resolve()
        self.kb_dir = self.root_dir / "knowledge_base"
        self.papers_dir = self.kb_dir / "papers"
        self.checkpoints_dir = self.kb_dir / "checkpoints"
        self.papers_jsonl = self.kb_dir / "papers.jsonl"
        self.articles_jsonl = self.kb_dir / "articles.jsonl"
        self.cache_dir = self.root_dir / ".cache"
        self.sqlite_path = self.cache_dir / "kb_index.sqlite"

    def ensure_dirs(self) -> None:
        self.kb_dir.mkdir(parents=True, exist_ok=True)
        self.papers_dir.mkdir(parents=True, exist_ok=True)
        self.checkpoints_dir.mkdir(parents=True, exist_ok=True)
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def load_all_papers(self) -> dict[str, PaperRecord]:
        if not self.papers_jsonl.exists():
            return {}
        papers: dict[str, PaperRecord] = {}
        for line in self.papers_jsonl.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                rec = PaperRecord.from_dict(json.loads(line))
            except (ValueError, KeyError, TypeError):
                continue  # skip corrupt line (truncated write / bad merge), keep the rest usable
            papers[rec.canonical_id] = rec
        return papers

    def _write_all_papers(self, papers: dict[str, PaperRecord]) -> None:
        self.ensure_dirs()
        lines = [
            json.dumps(papers[cid].to_dict(), ensure_ascii=False)
            for cid in sorted(papers.keys())
        ]
        _atomic_write_text(self.papers_jsonl, "\n".join(lines) + ("\n" if lines else ""))

    def load_all_articles(self) -> dict[str, NewsItem]:
        if not self.articles_jsonl.exists():
            return {}
        articles: dict[str, NewsItem] = {}
        for line in self.articles_jsonl.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                item = NewsItem.from_dict(json.loads(line))
            except (ValueError, KeyError, TypeError):
                continue
            articles[item.canonical_id] = item
        return articles

    def _write_all_articles(self, articles: dict[str, NewsItem]) -> None:
        self.ensure_dirs()
        lines = [
            json.dumps(articles[cid].to_dict(), ensure_ascii=False)
            for cid in sorted(articles.keys())
        ]
        _atomic_write_text(self.articles_jsonl, "\n".join(lines) + ("\n" if lines else ""))

    def upsert_papers(self, incoming: list[PaperRecord], write_notes: bool = True) -> int:
        """Upsert paper records into JSONL, optionally write Markdown notes, and rebuild FTS5."""
        if not incoming:
            return 0
        existing = self.load_all_papers()
        new_count = 0
        for paper in incoming:
            if paper.canonical_id in existing:
                merged = merge_two_papers(existing[paper.canonical_id], paper)
                if paper.deep_notes is not None:
                    merged.deep_notes = paper.deep_notes
                if paper.summary_blurb:
                    merged.summary_blurb = paper.summary_blurb
                existing[paper.canonical_id] = merged
            else:
                existing[paper.canonical_id] = paper
                new_count += 1
            if write_notes and existing[paper.canonical_id].deep_notes is not None:
                self.write_paper_note(existing[paper.canonical_id])

        self._write_all_papers(existing)
        self.rebuild_index(existing)
        return new_count

    def upsert_articles(self, incoming: list[NewsItem]) -> int:
        if not incoming:
            return 0
        existing = self.load_all_articles()
        new_count = 0
        for item in incoming:
            if item.canonical_id in existing:
                prev = existing[item.canonical_id]
                prev.score = max(prev.score, item.score)
                prev.comments_count = max(prev.comments_count, item.comments_count)
                if len(item.summary) > len(prev.summary):
                    prev.summary = item.summary
                if item.extracted_text and not prev.extracted_text:
                    prev.extracted_text = item.extracted_text
            else:
                existing[item.canonical_id] = item
                new_count += 1
        self._write_all_articles(existing)
        return new_count

    def write_paper_note(self, paper: PaperRecord) -> Path:
        self.ensure_dirs()
        note_path = self.papers_dir / f"{_safe_filename(paper.canonical_id)}.md"
        notes = paper.deep_notes
        lines = [
            f"# {paper.title}",
            "",
            f"- **Canonical ID:** `{paper.canonical_id}`",
            f"- **Published:** {paper.published_date or 'Unknown'}",
            f"- **Authors:** {', '.join(paper.authors[:8]) or 'Unknown'}",
            f"- **Sources:** {', '.join(paper.sources)}",
            f"- **Citations / Upvotes:** {paper.citation_count} citations | {paper.upvotes} HF upvotes",
            f"- **URL:** {paper.url}",
        ]
        if paper.code_urls:
            lines.append(f"- **Code:** {', '.join(paper.code_urls)}")
        if notes:
            lines.extend(
                [
                    f"- **Extraction Depth:** `{notes.extracted_from}` (confidence: `{notes.confidence}`)",
                    "",
                    "## Core Claim",
                    notes.core_claim or paper.abstract,
                    "",
                    "## Methodology",
                    notes.methodology or "Not extracted.",
                    "",
                    "## Datasets & Benchmarks",
                    *[f"- {d}" for d in (notes.datasets_benchmarks or ["None listed"])],
                    "",
                    "## Quantitative Results",
                    *[f"- {r}" for r in (notes.quantitative_results or ["None listed"])],
                    "",
                    "## Key Innovations",
                    *[f"- {k}" for k in (notes.key_innovations or ["None listed"])],
                    "",
                    "## Limitations",
                    *[f"- {lim}" for lim in (notes.limitations or ["None listed"])],
                    "",
                    "## Practical Takeaways",
                    notes.practical_takeaways or "N/A",
                ]
            )
        else:
            lines.extend(["", "## Abstract", paper.abstract])

        _atomic_write_text(note_path, "\n".join(lines).rstrip() + "\n")
        return note_path

    def get_paper(self, canonical_id: str) -> PaperRecord | None:
        return self.load_all_papers().get(canonical_id)

    def rebuild_index(self, papers: dict[str, PaperRecord] | None = None) -> None:
        self.ensure_dirs()
        loaded = papers if papers is not None else self.load_all_papers()
        if self.sqlite_path.exists():
            self.sqlite_path.unlink()
        conn = sqlite3.connect(self.sqlite_path)
        try:
            conn.execute(
                """
                CREATE VIRTUAL TABLE papers_fts USING fts5(
                    canonical_id UNINDEXED,
                    title,
                    abstract,
                    keywords,
                    deep_summary
                )
                """
            )
            rows = []
            for p in loaded.values():
                deep_parts = []
                if p.deep_notes:
                    deep_parts = [
                        p.deep_notes.core_claim,
                        p.deep_notes.methodology,
                        " ".join(p.deep_notes.key_innovations),
                        " ".join(p.deep_notes.limitations),
                        p.deep_notes.practical_takeaways,
                    ]
                rows.append(
                    (
                        p.canonical_id,
                        p.title,
                        p.abstract,
                        " ".join(p.keywords + p.matched_domains + p.categories),
                        " ".join(deep_parts),
                    )
                )
            conn.executemany(
                "INSERT INTO papers_fts (canonical_id, title, abstract, keywords, deep_summary) VALUES (?, ?, ?, ?, ?)",
                rows,
            )
            conn.commit()
        finally:
            conn.close()

    def search_papers(self, query: str, limit: int = 10) -> list[PaperRecord]:
        papers = self.load_all_papers()
        if not papers:
            return []
        stale = not self.sqlite_path.exists() or (
            self.papers_jsonl.exists()
            and self.papers_jsonl.stat().st_mtime > self.sqlite_path.stat().st_mtime
        )
        if stale:
            self.rebuild_index(papers)

        fts_query = _sanitize_fts_query(query)
        if not fts_query:
            return []

        conn = sqlite3.connect(self.sqlite_path)
        try:
            rows = conn.execute(
                """
                SELECT canonical_id, bm25(papers_fts) AS rank
                FROM papers_fts
                WHERE papers_fts MATCH ?
                ORDER BY rank
                LIMIT ?
                """,
                (fts_query, limit),
            ).fetchall()
        except sqlite3.OperationalError:
            rows = []
        finally:
            conn.close()

        return [papers[row[0]] for row in rows if row[0] in papers]

    def get_recent_papers(self, days: int = 7) -> list[PaperRecord]:
        cutoff_iso = (datetime.now(UTC) - timedelta(days=days)).strftime("%Y-%m-%d")
        papers = list(self.load_all_papers().values())
        recent = [
            p
            for p in papers
            if (p.published_date and p.published_date >= cutoff_iso)
            or (p.added_at[:10] >= cutoff_iso)
        ]
        recent.sort(key=lambda p: (p.relevance_score, p.upvotes, p.citation_count), reverse=True)
        return recent

    def get_recent_articles(self, days: int = 7) -> list[NewsItem]:
        cutoff_iso = (datetime.now(UTC) - timedelta(days=days)).strftime("%Y-%m-%d")
        articles = list(self.load_all_articles().values())
        recent = [
            a
            for a in articles
            if (a.published_date and a.published_date >= cutoff_iso)
            or (a.added_at[:10] >= cutoff_iso)
        ]
        recent.sort(key=lambda a: (a.relevance_score, a.score), reverse=True)
        return recent

    def save_checkpoint(self, run_id: str, state: dict[str, Any]) -> Path:
        self.ensure_dirs()
        path = self.checkpoints_dir / f"{_safe_filename(run_id)}.json"
        _atomic_write_text(path, json.dumps(state, indent=2, ensure_ascii=False))
        return path

    def delete_checkpoint(self, run_id: str) -> None:
        path = self.checkpoints_dir / f"{_safe_filename(run_id)}.json"
        path.unlink(missing_ok=True)

    def load_checkpoint(self, run_id: str) -> dict[str, Any] | None:
        path = self.checkpoints_dir / f"{_safe_filename(run_id)}.json"
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def stats(self) -> dict[str, int]:
        papers = self.load_all_papers()
        articles = self.load_all_articles()
        deep_count = sum(1 for p in papers.values() if p.deep_notes is not None)
        checkpoints = list(self.checkpoints_dir.glob("*.json")) if self.checkpoints_dir.exists() else []
        return {
            "total_papers": len(papers),
            "deep_analyzed_papers": deep_count,
            "total_articles": len(articles),
            "checkpoints": len(checkpoints),
        }
