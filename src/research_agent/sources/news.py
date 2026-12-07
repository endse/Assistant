"""RSS/Atom, Hacker News Algolia, and Reddit RSS news collectors."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlencode

import feedparser
from bs4 import BeautifulSoup

from research_agent.http_client import PoliteHttpClient
from research_agent.models import NewsItem
from research_agent.sources.dedup import deduplicate_news


def _clean_html_snippet(raw_html: str, max_len: int = 500) -> str:
    if not raw_html:
        return ""
    text = BeautifulSoup(raw_html, "html.parser").get_text(" ", strip=True)
    text = " ".join(text.split())
    return text[:max_len]


def _parse_date_to_iso(raw: str) -> str:
    if not raw:
        return ""
    try:
        dt = parsedate_to_datetime(raw)
        return dt.astimezone(UTC).strftime("%Y-%m-%d")
    except Exception:
        pass
    return raw[:10]


def _news_id(url: str, title: str) -> str:
    seed = (url or title).strip().lower()
    return "news:" + hashlib.sha1(seed.encode("utf-8")).hexdigest()[:16]


class NewsCollector:
    """Collects AI news from RSS feeds, Hacker News Algolia, and Reddit RSS."""

    HN_SEARCH_URL = "https://hn.algolia.com/api/v1/search_by_date"

    def __init__(self, http: PoliteHttpClient) -> None:
        self.http = http

    def fetch_rss_feeds(
        self, feeds: list[dict[str, Any]], lookback_days: int = 5
    ) -> list[NewsItem]:
        cutoff = (datetime.now(UTC) - timedelta(days=lookback_days)).strftime("%Y-%m-%d")
        items: list[NewsItem] = []
        for feed_cfg in feeds:
            url = str(feed_cfg.get("url", "")).strip()
            name = str(feed_cfg.get("name", url))
            category = str(feed_cfg.get("category", "ai_news"))
            if not url:
                continue
            try:
                resp = self.http.get(url)
                if resp.status_code != 200:
                    continue
                parsed = feedparser.parse(resp.text)
            except Exception:
                continue

            for entry in parsed.entries[:12]:
                title = " ".join(str(entry.get("title", "")).split())
                link = str(entry.get("link", "")).strip()
                if not title or not link:
                    continue
                pub_raw = str(entry.get("published") or entry.get("updated") or "")
                pub_date = _parse_date_to_iso(pub_raw)
                if pub_date and len(pub_date) == 10 and pub_date < cutoff:
                    continue
                summary = _clean_html_snippet(
                    str(entry.get("summary") or entry.get("description") or "")
                )
                items.append(
                    NewsItem(
                        canonical_id=_news_id(link, title),
                        title=title,
                        url=link,
                        source=name,
                        category=category,
                        published_date=pub_date,
                        summary=summary,
                        tags=[category],
                    )
                )
        return deduplicate_news(items)

    def fetch_hacker_news(
        self,
        queries: list[str],
        min_points: int = 25,
        lookback_days: int = 3,
        max_items: int = 25,
    ) -> list[NewsItem]:
        since_ts = int((datetime.now(UTC) - timedelta(days=lookback_days)).timestamp())
        items: list[NewsItem] = []
        for q in queries:
            params = urlencode(
                {
                    "query": q,
                    "tags": "story",
                    "numericFilters": f"created_at_i>{since_ts},points>={min_points}",
                    "hitsPerPage": 15,
                }
            )
            try:
                resp = self.http.get(f"{self.HN_SEARCH_URL}?{params}")
                if resp.status_code != 200:
                    continue
                hits = resp.json().get("hits", []) or []
            except Exception:
                continue

            for hit in hits:
                title = " ".join(str(hit.get("title") or "").split())
                if not title:
                    continue
                url = str(
                    hit.get("url")
                    or f"https://news.ycombinator.com/item?id={hit.get('objectID', '')}"
                )
                points = int(hit.get("points") or 0)
                comments = int(hit.get("num_comments") or 0)
                created = str(hit.get("created_at") or "")[:10]
                items.append(
                    NewsItem(
                        canonical_id=_news_id(url, title),
                        title=title,
                        url=url,
                        source="Hacker News",
                        category="community",
                        published_date=created,
                        summary=f"HN discussion ({points} points, {comments} comments) matching '{q}'.",
                        score=points,
                        comments_count=comments,
                        tags=["hacker_news", q.lower()],
                    )
                )
        deduped = deduplicate_news(items)
        deduped.sort(key=lambda x: x.score, reverse=True)
        return deduped[:max_items]

    def fetch_reddit_rss(
        self, subreddits: list[str], lookback_days: int = 3
    ) -> list[NewsItem]:
        cutoff = (datetime.now(UTC) - timedelta(days=lookback_days)).strftime("%Y-%m-%d")
        items: list[NewsItem] = []
        for sub in subreddits:
            url = f"https://www.reddit.com/r/{sub}/hot/.rss?limit=15"
            try:
                resp = self.http.get(url)
                if resp.status_code != 200:
                    continue
                parsed = feedparser.parse(resp.text)
            except Exception:
                continue

            for entry in parsed.entries[:10]:
                title = " ".join(str(entry.get("title", "")).split())
                link = str(entry.get("link", "")).strip()
                if not title or not link:
                    continue
                pub_date = _parse_date_to_iso(
                    str(entry.get("published") or entry.get("updated") or "")
                )
                if pub_date and len(pub_date) == 10 and pub_date < cutoff:
                    continue
                summary = _clean_html_snippet(str(entry.get("summary") or ""))
                items.append(
                    NewsItem(
                        canonical_id=_news_id(link, title),
                        title=title,
                        url=link,
                        source=f"r/{sub}",
                        category="community",
                        published_date=pub_date,
                        summary=summary,
                        tags=["reddit", sub.lower()],
                    )
                )
        return deduplicate_news(items)

    def collect_all(self, sources_cfg: dict[str, Any], lookback_days: int = 3) -> list[NewsItem]:
        news_cfg = sources_cfg.get("news", {}) or {}
        collected: list[NewsItem] = []

        feeds = news_cfg.get("rss_feeds", []) or []
        if feeds:
            collected.extend(self.fetch_rss_feeds(feeds, lookback_days=max(lookback_days, 5)))

        hn_cfg = news_cfg.get("hacker_news", {}) or {}
        if hn_cfg.get("enabled", True):
            collected.extend(
                self.fetch_hacker_news(
                    queries=hn_cfg.get("queries", ["LLM", "AI agent"]),
                    min_points=int(hn_cfg.get("min_points", 25)),
                    lookback_days=lookback_days,
                    max_items=int(hn_cfg.get("max_items", 25)),
                )
            )

        reddit_cfg = news_cfg.get("reddit", {}) or {}
        if reddit_cfg.get("enabled", True):
            collected.extend(
                self.fetch_reddit_rss(
                    subreddits=reddit_cfg.get("subreddits", []),
                    lookback_days=lookback_days,
                )
            )

        return deduplicate_news(collected)
