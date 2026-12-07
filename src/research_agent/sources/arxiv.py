"""arXiv Atom API client."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

from research_agent.http_client import PoliteHttpClient
from research_agent.models import PaperRecord
from research_agent.sources.dedup import canonical_paper_id, extract_code_urls, normalize_arxiv_id

ATOM_NS = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}


class ArxivClient:
    """Queries the official arXiv API with Atom XML parsing."""

    BASE_URL = "https://export.arxiv.org/api/query"

    def __init__(self, http: PoliteHttpClient) -> None:
        self.http = http

    def search(
        self,
        query: str = "",
        categories: list[str] | None = None,
        max_results: int = 20,
        days_back: int | None = None,
        sort_by: str = "submittedDate",
    ) -> list[PaperRecord]:
        parts: list[str] = []
        if categories:
            cat_expr = " OR ".join(f"cat:{c}" for c in categories)
            parts.append(f"({cat_expr})")
        if query:
            cleaned = query.replace('"', "").strip()
            parts.append(f"all:{cleaned}")
        search_query = " AND ".join(parts) if parts else "cat:cs.AI"

        params = urlencode(
            {
                "search_query": search_query,
                "start": 0,
                "max_results": max_results,
                "sortBy": sort_by,
                "sortOrder": "descending",
            }
        )
        url = f"{self.BASE_URL}?{params}"
        resp = self.http.get(url)
        if resp.status_code != 200:
            return []

        return self.parse_atom_xml(resp.text, days_back=days_back)

    @staticmethod
    def parse_atom_xml(xml_text: str, days_back: int | None = None) -> list[PaperRecord]:
        try:
            root = ET.fromstring(xml_text)
        except ET.ParseError:
            return []

        cutoff: datetime | None = None
        if days_back is not None and days_back > 0:
            cutoff = datetime.now(UTC) - timedelta(days=days_back)

        records: list[PaperRecord] = []
        for entry in root.findall("atom:entry", ATOM_NS):
            id_text = (entry.findtext("atom:id", default="", namespaces=ATOM_NS) or "").strip()
            arxiv_id = normalize_arxiv_id(id_text)
            title = " ".join(
                (entry.findtext("atom:title", default="", namespaces=ATOM_NS) or "").split()
            )
            if not title:
                continue
            abstract = " ".join(
                (entry.findtext("atom:summary", default="", namespaces=ATOM_NS) or "").split()
            )
            published_raw = (
                entry.findtext("atom:published", default="", namespaces=ATOM_NS) or ""
            ).strip()
            updated_raw = (
                entry.findtext("atom:updated", default="", namespaces=ATOM_NS) or ""
            ).strip()
            if cutoff and published_raw:
                try:
                    pub_dt = datetime.fromisoformat(published_raw.replace("Z", "+00:00"))
                    if pub_dt < cutoff:
                        continue
                except ValueError:
                    pass

            authors = [
                " ".join((a.findtext("atom:name", default="", namespaces=ATOM_NS) or "").split())
                for a in entry.findall("atom:author", ATOM_NS)
            ]
            authors = [a for a in authors if a]
            categories = [
                el.attrib.get("term", "")
                for el in entry.findall("atom:category", ATOM_NS)
                if el.attrib.get("term")
            ]
            comment = (entry.findtext("arxiv:comment", default="", namespaces=ATOM_NS) or "").strip()
            doi = (entry.findtext("arxiv:doi", default="", namespaces=ATOM_NS) or "").strip()

            pdf_url = f"https://arxiv.org/pdf/{arxiv_id}.pdf" if arxiv_id else ""
            html_url = f"https://arxiv.org/html/{arxiv_id}" if arxiv_id else ""
            abs_url = f"https://arxiv.org/abs/{arxiv_id}" if arxiv_id else id_text

            code_urls = extract_code_urls(f"{abstract} {comment}")
            cid = canonical_paper_id(arxiv_id=arxiv_id, doi=doi, title=title, fallback_id=id_text)

            records.append(
                PaperRecord(
                    canonical_id=cid,
                    title=title,
                    arxiv_id=arxiv_id,
                    doi=doi,
                    authors=authors,
                    abstract=abstract,
                    published_date=published_raw[:10],
                    updated_date=updated_raw[:10],
                    sources=["arxiv"],
                    url=abs_url,
                    pdf_url=pdf_url,
                    html_url=html_url,
                    code_urls=code_urls,
                    categories=categories,
                )
            )
        return records
