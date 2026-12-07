"""Canonical ID normalization, code URL extraction, and cross-source deduplication."""

from __future__ import annotations

import hashlib
import re

from research_agent.models import NewsItem, PaperRecord

ARXIV_ID_RE = re.compile(r"(\d{4}\.\d{4,5})(?:v\d+)?", re.IGNORECASE)
URL_RE = re.compile(r"https?://[^\s)\]>\"',]+", re.IGNORECASE)
CODE_HOSTS = ("github.com/", "huggingface.co/", "gitlab.com/", "codeberg.org/")


def normalize_arxiv_id(raw: str) -> str:
    if not raw:
        return ""
    match = ARXIV_ID_RE.search(raw)
    return match.group(1) if match else ""


def normalize_doi(raw: str) -> str:
    if not raw:
        return ""
    cleaned = raw.strip().lower()
    cleaned = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", cleaned)
    return cleaned


def normalize_title(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).strip()


def canonical_paper_id(
    arxiv_id: str = "",
    doi: str = "",
    title: str = "",
    fallback_id: str = "",
) -> str:
    norm_arxiv = normalize_arxiv_id(arxiv_id)
    if norm_arxiv:
        return f"arxiv:{norm_arxiv}"
    norm_doi = normalize_doi(doi)
    if norm_doi:
        return f"doi:{norm_doi}"
    norm_title = normalize_title(title)
    if norm_title:
        digest = hashlib.sha1(norm_title.encode("utf-8")).hexdigest()[:16]
        return f"title:{digest}"
    digest = hashlib.sha1((fallback_id or "unknown").encode("utf-8")).hexdigest()[:16]
    return f"paper:{digest}"


def extract_code_urls(text: str) -> list[str]:
    if not text:
        return []
    found: list[str] = []
    for raw_url in URL_RE.findall(text):
        cleaned = raw_url.rstrip(".,;:!?")
        lower = cleaned.lower()
        if any(host in lower for host in CODE_HOSTS) and cleaned not in found:
            found.append(cleaned)
    return found


def _merge_list(a: list[str], b: list[str]) -> list[str]:
    out = list(a)
    seen = {x.lower() for x in a}
    for item in b:
        if item and item.lower() not in seen:
            out.append(item)
            seen.add(item.lower())
    return out


def merge_two_papers(existing: PaperRecord, incoming: PaperRecord) -> PaperRecord:
    """Merge metadata from two representations of the same paper."""
    existing.arxiv_id = existing.arxiv_id or incoming.arxiv_id
    existing.doi = existing.doi or incoming.doi
    existing.semantic_scholar_id = existing.semantic_scholar_id or incoming.semantic_scholar_id
    existing.openalex_id = existing.openalex_id or incoming.openalex_id
    if len(incoming.abstract) > len(existing.abstract):
        existing.abstract = incoming.abstract
    if len(incoming.title) > len(existing.title):
        existing.title = incoming.title
    existing.authors = existing.authors if len(existing.authors) >= len(incoming.authors) else incoming.authors
    existing.published_date = existing.published_date or incoming.published_date
    existing.updated_date = max(existing.updated_date, incoming.updated_date)
    existing.venue = existing.venue or incoming.venue
    existing.url = existing.url or incoming.url
    existing.pdf_url = existing.pdf_url or incoming.pdf_url
    existing.html_url = existing.html_url or incoming.html_url
    existing.sources = _merge_list(existing.sources, incoming.sources)
    existing.code_urls = _merge_list(existing.code_urls, incoming.code_urls)
    existing.categories = _merge_list(existing.categories, incoming.categories)
    existing.keywords = _merge_list(existing.keywords, incoming.keywords)
    existing.matched_domains = _merge_list(existing.matched_domains, incoming.matched_domains)
    existing.citation_count = max(existing.citation_count, incoming.citation_count)
    existing.influential_citation_count = max(
        existing.influential_citation_count, incoming.influential_citation_count
    )
    existing.upvotes = max(existing.upvotes, incoming.upvotes)
    existing.relevance_score = max(existing.relevance_score, incoming.relevance_score)
    if not existing.summary_blurb and incoming.summary_blurb:
        existing.summary_blurb = incoming.summary_blurb
    if existing.deep_notes is None and incoming.deep_notes is not None:
        existing.deep_notes = incoming.deep_notes
    return existing


def merge_papers(papers: list[PaperRecord]) -> list[PaperRecord]:
    """Deduplicate papers across arXiv ID, DOI, and normalized title."""
    by_canonical: dict[str, PaperRecord] = {}
    by_title: dict[str, str] = {}

    for paper in papers:
        cid = paper.canonical_id
        tkey = normalize_title(paper.title)

        target_cid = cid if cid in by_canonical else by_title.get(tkey, "")
        if target_cid and target_cid in by_canonical:
            # Prefer arxiv: canonical ID if one arrives later
            merged = merge_two_papers(by_canonical[target_cid], paper)
            if target_cid.startswith("title:") and cid.startswith(("arxiv:", "doi:")):
                del by_canonical[target_cid]
                merged.canonical_id = cid
                by_canonical[cid] = merged
                if tkey:
                    by_title[tkey] = cid
            continue

        by_canonical[cid] = paper
        if tkey:
            by_title[tkey] = cid

    return list(by_canonical.values())


def deduplicate_news(items: list[NewsItem]) -> list[NewsItem]:
    """Deduplicate news items by canonical URL or normalized title."""
    by_key: dict[str, NewsItem] = {}
    for item in items:
        norm_url = item.url.split("?")[0].rstrip("/").lower() if item.url else ""
        key = norm_url or normalize_title(item.title)
        if not key:
            key = item.canonical_id
        if key in by_key:
            existing = by_key[key]
            existing.score = max(existing.score, item.score)
            existing.comments_count = max(existing.comments_count, item.comments_count)
            if len(item.summary) > len(existing.summary):
                existing.summary = item.summary
            existing.tags = _merge_list(existing.tags, item.tags)
        else:
            by_key[key] = item
    return list(by_key.values())
