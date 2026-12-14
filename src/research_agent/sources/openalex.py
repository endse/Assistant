"""OpenAlex API client covering all scientific disciplines."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

from research_agent.http_client import PoliteHttpClient
from research_agent.models import PaperRecord
from research_agent.sources.dedup import (
    canonical_paper_id,
    extract_code_urls,
    normalize_arxiv_id,
    normalize_title,
)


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

    def snowball_citations(
        self,
        paper: PaperRecord,
        max_references: int = 5,
        max_citations: int = 5,
    ) -> list[PaperRecord]:
        """Fetch 1-hop top cited references & citing works via OpenAlex."""
        seed_work: dict[str, Any] | None = None
        short_id = ""
        if paper.openalex_id:
            short_id = paper.openalex_id.rstrip("/").split("/")[-1]
            params = {"api_key": self.api_key} if self.api_key else {}
            resp = self.http.get(f"{self.BASE_URL}/{short_id}" + (f"?{urlencode(params)}" if params else ""))
            if resp.status_code == 200:
                try:
                    seed_work = resp.json()
                except ValueError:
                    seed_work = None

        if seed_work is None and paper.doi:
            clean_doi = paper.doi.strip().lower()
            params = {"api_key": self.api_key} if self.api_key else {}
            resp = self.http.get(
                f"{self.BASE_URL}/https://doi.org/{clean_doi}" + (f"?{urlencode(params)}" if params else "")
            )
            if resp.status_code == 200:
                try:
                    seed_work = resp.json()
                    short_id = str(seed_work.get("id") or "").rstrip("/").split("/")[-1]
                except ValueError:
                    seed_work = None

        if seed_work is None and paper.title:
            params: dict[str, Any] = {"search": paper.title, "per-page": 5}
            if self.api_key:
                params["api_key"] = self.api_key
            resp = self.http.get(f"{self.BASE_URL}?{urlencode(params)}")
            if resp.status_code == 200:
                try:
                    results = resp.json().get("results", []) or []
                    # Exact normalized-title match only: results[0] may be a different paper.
                    match = next(
                        (r for r in results if normalize_title(str(r.get("title") or "")) == normalize_title(paper.title)),
                        None,
                    )
                    if match:
                        seed_work = match
                        short_id = str(seed_work.get("id") or "").rstrip("/").split("/")[-1]
                except ValueError:
                    seed_work = None

        if not short_id:
            return []

        collected: list[PaperRecord] = []

        if max_references > 0 and isinstance(seed_work, dict):
            ref_ids = [
                str(r).rstrip("/").split("/")[-1]
                for r in (seed_work.get("referenced_works") or [])[: max_references * 2]
                if r
            ]
            if ref_ids:
                params = {
                    "filter": f"openalex:{'|'.join(ref_ids[:15])}",
                    "sort": "cited_by_count:desc",
                    "per-page": max_references,
                }
                if self.api_key:
                    params["api_key"] = self.api_key
                resp = self.http.get(f"{self.BASE_URL}?{urlencode(params)}")
                if resp.status_code == 200:
                    try:
                        for w in resp.json().get("results", []) or []:
                            rec = self._to_record(w, source_tag="openalex_references")
                            if rec:
                                collected.append(rec)
                    except ValueError:
                        pass

        if max_citations > 0:
            params = {
                "filter": f"cites:{short_id}",
                "sort": "cited_by_count:desc",
                "per-page": max_citations,
            }
            if self.api_key:
                params["api_key"] = self.api_key
            resp = self.http.get(f"{self.BASE_URL}?{urlencode(params)}")
            if resp.status_code == 200:
                try:
                    for w in resp.json().get("results", []) or []:
                        rec = self._to_record(w, source_tag="openalex_citations")
                        if rec:
                            collected.append(rec)
                except ValueError:
                    pass

        return collected

    @staticmethod
    def _to_record(work: dict[str, Any], source_tag: str = "openalex") -> PaperRecord | None:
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
            sources=[source_tag],
            url=landing,
            pdf_url=pdf_url,
            html_url=html_url,
            code_urls=extract_code_urls(abstract),
            citation_count=int(work.get("cited_by_count") or 0),
            keywords=concepts,
        )
