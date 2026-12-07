"""Core data models for papers, deep notes, news items, reports, routines, and Telegram commands."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(UTC).replace(microsecond=0).isoformat()


@dataclass
class PaperDeepNotes:
    """Structured extraction produced from reading a paper (full text or abstract)."""

    core_claim: str = ""
    methodology: str = ""
    datasets_benchmarks: list[str] = field(default_factory=list)
    quantitative_results: list[str] = field(default_factory=list)
    key_innovations: list[str] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    practical_takeaways: str = ""
    extracted_from: str = "abstract"  # "full_html" | "full_pdf" | "abstract"
    confidence: str = "medium"  # "high" | "medium" | "low"

    def to_dict(self) -> dict[str, Any]:
        return {
            "core_claim": self.core_claim,
            "methodology": self.methodology,
            "datasets_benchmarks": list(self.datasets_benchmarks),
            "quantitative_results": list(self.quantitative_results),
            "key_innovations": list(self.key_innovations),
            "limitations": list(self.limitations),
            "practical_takeaways": self.practical_takeaways,
            "extracted_from": self.extracted_from,
            "confidence": self.confidence,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> PaperDeepNotes | None:
        if not data:
            return None
        return cls(
            core_claim=str(data.get("core_claim", "")),
            methodology=str(data.get("methodology", "")),
            datasets_benchmarks=[str(x) for x in data.get("datasets_benchmarks", []) or []],
            quantitative_results=[str(x) for x in data.get("quantitative_results", []) or []],
            key_innovations=[str(x) for x in data.get("key_innovations", []) or []],
            limitations=[str(x) for x in data.get("limitations", []) or []],
            practical_takeaways=str(data.get("practical_takeaways", "")),
            extracted_from=str(data.get("extracted_from", "abstract")),
            confidence=str(data.get("confidence", "medium")),
        )


@dataclass
class PaperRecord:
    """Normalized academic paper record aggregated across discovery APIs."""

    canonical_id: str
    title: str
    arxiv_id: str = ""
    doi: str = ""
    semantic_scholar_id: str = ""
    openalex_id: str = ""
    authors: list[str] = field(default_factory=list)
    abstract: str = ""
    published_date: str = ""
    updated_date: str = ""
    venue: str = ""
    sources: list[str] = field(default_factory=list)
    url: str = ""
    pdf_url: str = ""
    html_url: str = ""
    code_urls: list[str] = field(default_factory=list)
    citation_count: int = 0
    influential_citation_count: int = 0
    upvotes: int = 0
    categories: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    matched_domains: list[str] = field(default_factory=list)
    relevance_score: float = 0.0
    summary_blurb: str = ""
    deep_notes: PaperDeepNotes | None = None
    added_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "canonical_id": self.canonical_id,
            "title": self.title,
            "arxiv_id": self.arxiv_id,
            "doi": self.doi,
            "semantic_scholar_id": self.semantic_scholar_id,
            "openalex_id": self.openalex_id,
            "authors": list(self.authors),
            "abstract": self.abstract,
            "published_date": self.published_date,
            "updated_date": self.updated_date,
            "venue": self.venue,
            "sources": list(self.sources),
            "url": self.url,
            "pdf_url": self.pdf_url,
            "html_url": self.html_url,
            "code_urls": list(self.code_urls),
            "citation_count": int(self.citation_count),
            "influential_citation_count": int(self.influential_citation_count),
            "upvotes": int(self.upvotes),
            "categories": list(self.categories),
            "keywords": list(self.keywords),
            "matched_domains": list(self.matched_domains),
            "relevance_score": float(self.relevance_score),
            "summary_blurb": self.summary_blurb,
            "deep_notes": self.deep_notes.to_dict() if self.deep_notes else None,
            "added_at": self.added_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PaperRecord:
        return cls(
            canonical_id=str(data["canonical_id"]),
            title=str(data.get("title", "")),
            arxiv_id=str(data.get("arxiv_id", "")),
            doi=str(data.get("doi", "")),
            semantic_scholar_id=str(data.get("semantic_scholar_id", "")),
            openalex_id=str(data.get("openalex_id", "")),
            authors=[str(x) for x in data.get("authors", []) or []],
            abstract=str(data.get("abstract", "")),
            published_date=str(data.get("published_date", "")),
            updated_date=str(data.get("updated_date", "")),
            venue=str(data.get("venue", "")),
            sources=[str(x) for x in data.get("sources", []) or []],
            url=str(data.get("url", "")),
            pdf_url=str(data.get("pdf_url", "")),
            html_url=str(data.get("html_url", "")),
            code_urls=[str(x) for x in data.get("code_urls", []) or []],
            citation_count=int(data.get("citation_count", 0) or 0),
            influential_citation_count=int(data.get("influential_citation_count", 0) or 0),
            upvotes=int(data.get("upvotes", 0) or 0),
            categories=[str(x) for x in data.get("categories", []) or []],
            keywords=[str(x) for x in data.get("keywords", []) or []],
            matched_domains=[str(x) for x in data.get("matched_domains", []) or []],
            relevance_score=float(data.get("relevance_score", 0.0) or 0.0),
            summary_blurb=str(data.get("summary_blurb", "")),
            deep_notes=PaperDeepNotes.from_dict(data.get("deep_notes")),
            added_at=str(data.get("added_at", utc_now_iso())),
        )


@dataclass
class NewsItem:
    """Normalized AI news, blog post, or community discussion item."""

    canonical_id: str
    title: str
    url: str
    source: str
    category: str = "ai_news"
    published_date: str = ""
    summary: str = ""
    extracted_text: str = ""
    score: int = 0
    comments_count: int = 0
    tags: list[str] = field(default_factory=list)
    relevance_score: float = 0.0
    added_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "canonical_id": self.canonical_id,
            "title": self.title,
            "url": self.url,
            "source": self.source,
            "category": self.category,
            "published_date": self.published_date,
            "summary": self.summary,
            "extracted_text": self.extracted_text,
            "score": int(self.score),
            "comments_count": int(self.comments_count),
            "tags": list(self.tags),
            "relevance_score": float(self.relevance_score),
            "added_at": self.added_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> NewsItem:
        return cls(
            canonical_id=str(data["canonical_id"]),
            title=str(data.get("title", "")),
            url=str(data.get("url", "")),
            source=str(data.get("source", "")),
            category=str(data.get("category", "ai_news")),
            published_date=str(data.get("published_date", "")),
            summary=str(data.get("summary", "")),
            extracted_text=str(data.get("extracted_text", "")),
            score=int(data.get("score", 0) or 0),
            comments_count=int(data.get("comments_count", 0) or 0),
            tags=[str(x) for x in data.get("tags", []) or []],
            relevance_score=float(data.get("relevance_score", 0.0) or 0.0),
            added_at=str(data.get("added_at", utc_now_iso())),
        )


@dataclass
class ResearchReport:
    """Output bundle from a deep-research or digest pipeline run."""

    run_id: str
    title: str
    topic: str
    depth: str
    created_at: str
    report_path: str
    markdown_body: str
    short_summary: str
    queries_used: list[str] = field(default_factory=list)
    papers_analyzed: int = 0
    kb_recalled_count: int = 0
    chatgpt_followup_prompt: str = ""
    provider_stats: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "title": self.title,
            "topic": self.topic,
            "depth": self.depth,
            "created_at": self.created_at,
            "report_path": self.report_path,
            "markdown_body": self.markdown_body,
            "short_summary": self.short_summary,
            "queries_used": list(self.queries_used),
            "papers_analyzed": self.papers_analyzed,
            "kb_recalled_count": self.kb_recalled_count,
            "chatgpt_followup_prompt": self.chatgpt_followup_prompt,
            "provider_stats": dict(self.provider_stats),
        }


@dataclass
class RoutineConfig:
    """YAML-configured scheduled or manual automation routine."""

    id: str
    name: str
    enabled: bool = True
    cadence: str = "daily"  # "daily" | "weekly" | "manual"
    mode: str = "radar"  # "radar" | "weekly" | "deep_research"
    depth: str = "standard"
    lookback_days: int = 3
    max_papers: int = 12
    max_news: int = 15
    deep_read_top_n: int = 3
    topic: str = ""
    domains: list[str] = field(default_factory=list)
    notifiers: list[str] = field(default_factory=lambda: ["repo_archive", "github_issue", "telegram"])
    prompt_instructions: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RoutineConfig:
        return cls(
            id=str(data["id"]),
            name=str(data.get("name", data["id"])),
            enabled=bool(data.get("enabled", True)),
            cadence=str(data.get("cadence", "daily")),
            mode=str(data.get("mode", "radar")),
            depth=str(data.get("depth", "standard")),
            lookback_days=int(data.get("lookback_days", 3)),
            max_papers=int(data.get("max_papers", 12)),
            max_news=int(data.get("max_news", 15)),
            deep_read_top_n=int(data.get("deep_read_top_n", 3)),
            topic=str(data.get("topic", "")),
            domains=[str(x) for x in data.get("domains", []) or []],
            notifiers=[str(x) for x in data.get("notifiers", ["repo_archive", "github_issue", "telegram"]) or []],
            prompt_instructions=str(data.get("prompt_instructions", "")),
        )


@dataclass
class TelegramCommand:
    """Parsed command received from Telegram bot updates or webhook."""

    update_id: int
    chat_id: str
    user_id: str
    command: str  # "research" | "deep" | "quick" | "hermes" | "daily" | "weekly" | "routine" | "search" | "help"
    argument: str = ""
    raw_text: str = ""
