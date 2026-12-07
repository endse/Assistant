"""OpenAlex API client covering all scientific disciplines."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

from research_agent.http_client import PoliteHttpClient
from research_agent.models import PaperRecord
from research_agent.sources.dedup import canonical_paper_id, extract_code_urls, normalize_arxiv_id


def reconstruct_abstract(inverted_index: dict[str, list[int]] | None) -> str:
    """Reconstruct plain abstract text from OpenAlex abstract_inverted_index."""
    if not inverted_index or not isinstance(inverted_index, dict):
        return ""
    positions: list[tuple[int, str]] = []
    for word, indices in inverted_index.items():
        if not isinstance(indices, list):
            continue
        for pos in indices:
            positions.append((int(pos), str(word)))
    if not positions:
        return ""
    positions.sort(key=lambda pair: pair[0])
    return " ".join(word for _, word in positions)


class OpenAlexClient:
    """Queries OpenAlex Works API (supports optional free OPENALEX_API_KEY)."""

    BASE_URL = "https://api.openalex.org/works"

    def __init__(self, http: PoliteHttpClient, api_key: str | None = None) -> None:
        self.http = http
        self.api_key = (api_key if api_key is not None else os.environ.get("OPENALEX_API_KEY", "")).strip()

    def search(
        self,
        query: str,
        limit: int = 15,
        days_back: int | None = None,
    ) -> list[PaperRecord]:
        params: dict[str, Any] = {
            "search": query,
            "per-page": min(limit, 50),
            "sort": "relevance_score:desc",
        }
        if days_back and days_back > 0:
            since = (datetime.now(UTC) - timedelta(days=days_back)).strftime("%Y-%m-%d")
            params["filter"] = f"from_publication_date:{since}"
        if self.api_key:
            params["api_key"] = self.api_key

        url = f"{self.BASE_URL}?{urlencode(params)}"
        resp = self.http.get(url)
        if resp.status_code != 200:
            return []
        try:
            works = resp.json().get("results", []) or []
        except ValueError:
            return []

        records: list[PaperRecord] = []
        for w in works:
            rec = self._to_record(w)
            if rec:
                records.append(rec)
        return records

    @staticmethod
    def _to_record(work: dict[str, Any]) -> PaperRecord | None:
        title = " ".join(str(work.get("title") or "").split())
        if not title:
            return None
        openalex_id = str(work.get("id") or "").strip()
        doi = str(work.get("doi") or "").replace("https://doi.org/", "").strip()
        ids = work.get("ids") or {}
        arxiv_id = normalize_arxiv_id(str(ids.get("arxiv") or doi or ""))

        abstract = reconstruct_abstract(work.get("abstract_inverted_index"))
        authors = [
            str((au.get("author") or {}).get("display_name") or "")
            for au in (work.get("authorships") or [])[:15]
        ]
        authors = [a for a in authors if a]

        primary_loc = work.get("primary_location") or {}
        source_obj = primary_loc.get("source") or {}
        venue = str(source_obj.get("display_name") or "")
        oa = work.get("open_access") or {}
        pdf_url = str(oa.get("oa_url") or primary_loc.get("pdf_url") or "")
        if not pdf_url and arxiv_id:
            pdf_url = f"https://arxiv.org/pdf/{arxiv_id}.pdf"
        html_url = f"https://arxiv.org/html/{arxiv_id}" if arxiv_id else ""
        landing = str(primary_loc.get("landing_page_url") or openalex_id or "")

        concepts = [
            str(c.get("display_name"))
            for c in (work.get("concepts") or [])[:6]
            if isinstance(c, dict) and c.get("display_name")
        ]
        cid = canonical_paper_id(arxiv_id=arxiv_id, doi=doi, title=title, fallback_id=openalex_id)
        return PaperRecord(
            canonical_id=cid,
            title=title,
            arxiv_id=arxiv_id,
            doi=doi,
            openalex_id=openalex_id,
            authors=authors,
            abstract=abstract,
            published_date=str(work.get("publication_date") or "")[:10],
            venue=venue,
            sources=["openalex"],
            url=landing,
            pdf_url=pdf_url,
            html_url=html_url,
            code_urls=extract_code_urls(abstract),
            citation_count=int(work.get("cited_by_count") or 0),
            keywords=concepts,
        )
