"""Hugging Face Daily Papers API client."""

from __future__ import annotations

from research_agent.http_client import PoliteHttpClient
from research_agent.models import PaperRecord
from research_agent.sources.dedup import canonical_paper_id, extract_code_urls, normalize_arxiv_id


class HuggingFacePapersClient:
    """Fetches curated trending papers from Hugging Face Daily Papers."""

    DAILY_URL = "https://huggingface.co/api/daily_papers"

    def __init__(self, http: PoliteHttpClient) -> None:
        self.http = http

    def fetch_daily(self, limit: int = 30, min_upvotes: int = 0) -> list[PaperRecord]:
        resp = self.http.get(f"{self.DAILY_URL}?limit={limit}")
        if resp.status_code != 200:
            return []
        try:
            items = resp.json()
        except ValueError:
            return []
        if not isinstance(items, list):
            return []

        records: list[PaperRecord] = []
        for entry in items[:limit]:
            if not isinstance(entry, dict):
                continue
            paper_obj = entry.get("paper") if isinstance(entry.get("paper"), dict) else entry
            raw_id = str(paper_obj.get("id", ""))
            arxiv_id = normalize_arxiv_id(raw_id)
            title = " ".join(str(paper_obj.get("title") or entry.get("title") or "").split())
            if not title:
                continue
            abstract = " ".join(str(paper_obj.get("summary") or entry.get("summary") or "").split())
            upvotes = int(paper_obj.get("upvotes") or entry.get("upvotes") or 0)
            if upvotes < min_upvotes:
                continue

            authors_raw = paper_obj.get("authors") or []
            authors: list[str] = []
            for a in authors_raw:
                if isinstance(a, dict) and a.get("name"):
                    authors.append(str(a["name"]))
                elif isinstance(a, str):
                    authors.append(a)

            published = str(paper_obj.get("publishedAt") or entry.get("publishedAt") or "")[:10]
            code_urls = extract_code_urls(abstract)
            github_repo = paper_obj.get("githubRepo") or entry.get("githubRepo")
            if github_repo and str(github_repo) not in code_urls:
                code_urls.insert(0, str(github_repo))

            cid = canonical_paper_id(arxiv_id=arxiv_id, title=title, fallback_id=raw_id)
            records.append(
                PaperRecord(
                    canonical_id=cid,
                    title=title,
                    arxiv_id=arxiv_id,
                    authors=authors,
                    abstract=abstract,
                    published_date=published,
                    sources=["huggingface_daily"],
                    url=f"https://huggingface.co/papers/{arxiv_id or raw_id}",
                    pdf_url=f"https://arxiv.org/pdf/{arxiv_id}.pdf" if arxiv_id else "",
                    html_url=f"https://arxiv.org/html/{arxiv_id}" if arxiv_id else "",
                    code_urls=code_urls,
                    upvotes=upvotes,
                )
            )
        return records
