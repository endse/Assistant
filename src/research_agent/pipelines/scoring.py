"""Deterministic hybrid relevance scoring for papers and AI news."""

from __future__ import annotations

import math
import re
from datetime import UTC, datetime

from research_agent.config import TopicDomainConfig
from research_agent.models import NewsItem, PaperRecord


def _days_old(date_str: str) -> float:
    if not date_str:
        return 14.0
    try:
        dt = datetime.fromisoformat(date_str[:10]).replace(tzinfo=UTC)
        delta = (datetime.now(UTC) - dt).total_seconds() / 86400.0
        return max(0.0, delta)
    except ValueError:
        return 14.0


def score_paper(
    paper: PaperRecord,
    domains: dict[str, TopicDomainConfig],
    extra_query: str = "",
) -> PaperRecord:
    """Compute relevance score and matched domains for a paper."""
    haystack = f"{paper.title} {paper.abstract} {' '.join(paper.keywords)}".lower()
    score = 0.0
    matched: list[str] = []

    for dom_key, dom in domains.items():
        if any(ex in haystack for ex in dom.exclude_keywords):
            score -= 5.0
            continue
        hits = sum(1 for kw in dom.include_keywords if kw in haystack)
        cat_hits = sum(1 for cat in dom.arxiv_categories if cat in paper.categories)
        if hits > 0 or cat_hits > 0:
            matched.append(dom_key)
            score += hits * 1.2 + cat_hits * 0.8

    if extra_query:
        tokens = [t for t in re.findall(r"[a-z0-9]{3,}", extra_query.lower())]
        q_hits = sum(1 for tok in set(tokens) if tok in haystack)
        title_hits = sum(1 for tok in set(tokens) if tok in paper.title.lower())
        score += q_hits * 1.5 + title_hits * 2.0

    # Recency boost (decays gently over 30 days)
    age = _days_old(paper.published_date)
    score += max(0.0, 2.5 - (age / 12.0))

    # Social / citation signal
    if paper.upvotes > 0:
        score += math.log1p(paper.upvotes) * 1.1
    if paper.citation_count > 0:
        score += math.log1p(paper.citation_count) * 0.9
    if paper.influential_citation_count > 0:
        score += math.log1p(paper.influential_citation_count) * 1.2
    if paper.code_urls:
        score += 1.0

    paper.matched_domains = matched
    paper.relevance_score = round(score, 3)
    return paper


def score_news_item(item: NewsItem, domains: dict[str, TopicDomainConfig]) -> NewsItem:
    """Score an AI news / blog / community item."""
    haystack = f"{item.title} {item.summary} {' '.join(item.tags)}".lower()
    score = 1.0 if item.category == "lab_blog" else 0.5

    for dom in domains.values():
        if any(ex in haystack for ex in dom.exclude_keywords):
            score -= 4.0
            continue
        hits = sum(1 for kw in dom.include_keywords if kw in haystack)
        score += hits * 0.9

    if item.score > 0:
        score += math.log1p(item.score) * 0.8
    age = _days_old(item.published_date)
    score += max(0.0, 1.5 - (age / 7.0))

    item.relevance_score = round(score, 3)
    return item
