"""Semantic Scholar Graph API client (search + 1-hop citation snowballing)."""

from __future__ import annotations

import os
from typing import Any
from urllib.parse import urlencode

from research_agent.http_client import PoliteHttpClient
from research_agent.models import PaperRecord
from research_agent.sources.dedup import canonical_paper_id, extract_code_urls, normalize_arxiv_id

S2_FIELDS = (
    "paperId,externalIds,title,abstract,year,publicationDate,venue,"
    "citationCount,influentialCitationCount,authors,openAccessPdf,url"
)


class SemanticScholarClient:
    """Queries Semantic Scholar Graph API with optional free API key."""

    BASE_URL = "https://api.semanticscholar.org/graph/v1"

    def __init__(self, http: PoliteHttpClient, api_key: str | None = None) -> None:
        self.http = http
        self.api_key = (api_key if api_key is not None else os.environ.get("SEMANTIC_SCHOLAR_API_KEY", "")).strip()

    def _headers(self) -> dict[str, str]:
        return {"x-api-key": self.api_key} if self.api_key else {}

    def search(self, query: str, limit: int = 15) -> list[PaperRecord]:
        params = urlencode({"query": query, "limit": limit, "fields": S2_FIELDS})
        resp = self.http.get(f"{self.BASE_URL}/paper/search?{params}", headers=self._headers())
        if resp.status_code != 200:
            return []
        try:
            payload = resp.json()
        except ValueError:
            return []
        items = payload.get("data", []) or []
        return [p for raw in items if (p := self._to_record(raw)) is not None]

    def snowball_citations(
        self,
        paper: PaperRecord,
        max_references: int = 5,
        max_citations: int = 5,
    ) -> list[PaperRecord]:
        """Fetch 1-hop top cited references & citing papers for a seed paper."""
        lookup_id = paper.semantic_scholar_id
        if not lookup_id and paper.arxiv_id:
            lookup_id = f"ARXIV:{paper.arxiv_id}"
        elif not lookup_id and paper.doi:
            lookup_id = f"DOI:{paper.doi}"
        if not lookup_id:
            return []

        collected: list[PaperRecord] = []
        for edge, limit in (("references", max_references), ("citations", max_citations)):
            if limit <= 0:
                continue
            params = urlencode({"fields": S2_FIELDS, "limit": max(limit * 2, 10)})
            resp = self.http.get(
                f"{self.BASE_URL}/paper/{lookup_id}/{edge}?{params}",
                headers=self._headers(),
            )
            if resp.status_code != 200:
                continue
            try:
                rows = resp.json().get("data", []) or []
            except ValueError:
                continue
            key = "citedPaper" if edge == "references" else "citingPaper"
            parsed = [
                rec
                for row in rows
                if isinstance(row, dict)
                and (rec := self._to_record(row.get(key) or {}, source_tag=f"s2_{edge}")) is not None
            ]
            parsed.sort(key=lambda p: (p.influential_citation_count, p.citation_count), reverse=True)
            collected.extend(parsed[:limit])
        return collected

    @staticmethod
    def _to_record(raw: dict[str, Any], source_tag: str = "semantic_scholar") -> PaperRecord | None:
        title = " ".join(str(raw.get("title") or "").split())
        if not title:
            return None
        ext = raw.get("externalIds") or {}
        arxiv_id = normalize_arxiv_id(str(ext.get("ArXiv") or ""))
        doi = str(ext.get("DOI") or "").strip()
        s2_id = str(raw.get("paperId") or "").strip()
        abstract = " ".join(str(raw.get("abstract") or "").split())
        authors = [str(a.get("name")) for a in (raw.get("authors") or []) if isinstance(a, dict) and a.get("name")]
        pub_date = str(raw.get("publicationDate") or (f"{raw['year']}-01-01" if raw.get("year") else ""))[:10]
        oa_pdf = raw.get("openAccessPdf") or {}
        pdf_url = str(oa_pdf.get("url") or (f"https://arxiv.org/pdf/{arxiv_id}.pdf" if arxiv_id else ""))
        html_url = f"https://arxiv.org/html/{arxiv_id}" if arxiv_id else ""
        url = str(raw.get("url") or (f"https://arxiv.org/abs/{arxiv_id}" if arxiv_id else ""))
        cid = canonical_paper_id(arxiv_id=arxiv_id, doi=doi, title=title, fallback_id=s2_id)
        return PaperRecord(
            canonical_id=cid,
            title=title,
            arxiv_id=arxiv_id,
            doi=doi,
            semantic_scholar_id=s2_id,
            authors=authors,
            abstract=abstract,
            published_date=pub_date,
            venue=str(raw.get("venue") or ""),
            sources=[source_tag],
            url=url,
            pdf_url=pdf_url,
            html_url=html_url,
            code_urls=extract_code_urls(abstract),
            citation_count=int(raw.get("citationCount") or 0),
            influential_citation_count=int(raw.get("influentialCitationCount") or 0),
        )
