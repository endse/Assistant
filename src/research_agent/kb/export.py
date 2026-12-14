"""Knowledge Base export utilities (BibTeX, Markdown, and JSON)."""

from __future__ import annotations

import json
import re

from research_agent.kb.store import KnowledgeBaseStore
from research_agent.models import PaperRecord


def _escape_bibtex(value: str) -> str:
    cleaned = " ".join((value or "").split())
    return cleaned.replace("{", "\\{").replace("}", "\\}")


def _make_cite_key(paper: PaperRecord, used_keys: set[str]) -> str:
    first_author = "anon"
    if paper.authors:
        tokens = re.findall(r"[a-zA-Z]+", paper.authors[0])
        if tokens:
            first_author = tokens[-1].lower()
    year = paper.published_date[:4] if len(paper.published_date) >= 4 and paper.published_date[:4].isdigit() else "nd"
    title_words = [
        w.lower()
        for w in re.findall(r"[a-zA-Z0-9]+", paper.title)
        if w.lower() not in {"a", "an", "the", "of", "for", "on", "in", "with", "and", "to"}
    ]
    keyword = title_words[0] if title_words else "paper"
    base = f"{first_author}{year}{keyword}"
    key = base
    suffix = 2
    while key in used_keys:
        key = f"{base}_{suffix}"
        suffix += 1
    used_keys.add(key)
    return key


def paper_to_bibtex(paper: PaperRecord, cite_key: str | None = None) -> str:
    """Format a single PaperRecord as a clean BibTeX entry."""
    key = cite_key or _make_cite_key(paper, set())
    year = paper.published_date[:4] if len(paper.published_date) >= 4 and paper.published_date[:4].isdigit() else "2026"
    authors = " and ".join(_escape_bibtex(a) for a in paper.authors) if paper.authors else "Unknown"
    entry_type = "article" if paper.venue or paper.arxiv_id else "misc"

    fields = [
        f"  title = {{{_escape_bibtex(paper.title)}}}",
        f"  author = {{{authors}}}",
        f"  year = {{{year}}}",
    ]
    if paper.venue:
        fields.append(f"  journal = {{{_escape_bibtex(paper.venue)}}}")
    elif paper.arxiv_id:
        fields.append(f"  journal = {{arXiv preprint arXiv:{paper.arxiv_id}}}")
    if paper.arxiv_id:
        fields.append(f"  eprint = {{{paper.arxiv_id}}}")
        fields.append("  archivePrefix = {arXiv}")
        if paper.categories:
            fields.append(f"  primaryClass = {{{_escape_bibtex(paper.categories[0])}}}")
    if paper.doi:
        fields.append(f"  doi = {{{_escape_bibtex(paper.doi)}}}")
    if paper.url:
        fields.append(f"  url = {{{paper.url}}}")
    if paper.abstract:
        fields.append(f"  abstract = {{{_escape_bibtex(paper.abstract[:600])}}}")

    return f"@{entry_type}{{{key},\n" + ",\n".join(fields) + "\n}"


def export_papers_bibtex(papers: list[PaperRecord]) -> str:
    """Export a list of papers into a combined BibTeX file string."""
    used: set[str] = set()
    entries = [paper_to_bibtex(p, cite_key=_make_cite_key(p, used)) for p in papers]
    return "\n\n".join(entries) + ("\n" if entries else "")


def export_kb(kb: KnowledgeBaseStore, fmt: str = "bibtex", limit: int | None = None) -> str:
    """Export Knowledge Base papers in 'bibtex', 'markdown', or 'json' format."""
    papers = list(kb.load_all_papers().values())
    papers.sort(key=lambda p: (p.relevance_score, p.published_date, p.canonical_id), reverse=True)
    if limit is not None and limit > 0:
        papers = papers[:limit]

    fmt_norm = fmt.lower().strip()
    if fmt_norm == "bibtex":
        return export_papers_bibtex(papers)
    if fmt_norm == "json":
        return json.dumps([p.to_dict() for p in papers], indent=2, ensure_ascii=False) + "\n"
    if fmt_norm == "markdown":
        lines = [f"# Knowledge Base Export ({len(papers)} papers)", ""]
        for idx, p in enumerate(papers, start=1):
            lines.append(f"## {idx}. [{p.title}]({p.url})")
            lines.append(f"- **ID:** `{p.canonical_id}` | **Published:** {p.published_date or 'n.d.'} | **Citations:** {p.citation_count}")
            if p.deep_notes:
                lines.append(f"- **Core Claim:** {p.deep_notes.core_claim}")
                lines.append(f"- **Method:** {p.deep_notes.methodology}")
            else:
                lines.append(f"- **Abstract:** {p.abstract[:400]}")
            lines.append("")
        return "\n".join(lines).rstrip() + "\n"
    raise ValueError(f"Unsupported export format: {fmt}")
