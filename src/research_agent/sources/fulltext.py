"""Full-paper HTML/PDF reader and clean web article text extractor."""

from __future__ import annotations

import io
import re

from bs4 import BeautifulSoup
from pypdf import PdfReader

from research_agent.http_client import PoliteHttpClient
from research_agent.models import PaperRecord

PRIORITY_SECTIONS = (
    "abstract",
    "introduction",
    "method",
    "methodology",
    "approach",
    "architecture",
    "framework",
    "experiment",
    "evaluation",
    "result",
    "ablation",
    "discussion",
    "limitation",
    "conclusion",
)


def _clean_whitespace(text: str) -> str:
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+", " ", text)).strip()


def extract_arxiv_html_sections(html: str, max_chars: int = 28000) -> str:
    """Parse arXiv HTML into prioritized sections while stripping references and scripts."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "nav", "header", "footer", "aside", "math"]):
        tag.decompose()

    # Drop bibliography/reference sections to maximize signal per token
    for sec in soup.find_all(["section", "div"], class_=re.compile(r"bibliography|ltx_bibliography", re.I)):
        sec.decompose()

    chunks: list[str] = []
    all_sections = soup.find_all(["section", "article"])
    # Top-level only: a nested section's text is already inside its parent's text.
    sections = [s for s in all_sections if not s.find_parent(["section", "article"])] or all_sections
    if sections:
        for sec in sections:
            heading_el = sec.find(["h1", "h2", "h3", "h4"])
            heading = heading_el.get_text(" ", strip=True) if heading_el else ""
            if "reference" in heading.lower() or "acknowledg" in heading.lower():
                continue
            text = _clean_whitespace(sec.get_text("\n", strip=True))
            if len(text) < 80:
                continue
            chunks.append(f"## {heading}\n{text}" if heading else text)
    else:
        body = soup.find("body") or soup
        chunks.append(_clean_whitespace(body.get_text("\n", strip=True)))

    combined = "\n\n".join(chunks)
    if len(combined) <= max_chars:
        return combined

    # Prioritize core methodological & experimental sections if oversized
    prioritized: list[str] = []
    secondary: list[str] = []
    for block in chunks:
        first_line = block.splitlines()[0].lower()
        if any(key in first_line for key in PRIORITY_SECTIONS):
            prioritized.append(block)
        else:
            secondary.append(block)
    ordered = "\n\n".join(prioritized + secondary)
    return ordered[:max_chars]


def extract_pdf_text(pdf_bytes: bytes, max_pages: int = 18, max_chars: int = 28000) -> str:
    """Extract text from PDF bytes using pure-Python pypdf."""
    reader = PdfReader(io.BytesIO(pdf_bytes))
    pages_text: list[str] = []
    for idx, page in enumerate(reader.pages[:max_pages]):
        try:
            txt = page.extract_text() or ""
        except Exception:
            txt = ""
        if txt.strip():
            pages_text.append(f"[Page {idx + 1}]\n{txt.strip()}")
        if sum(len(p) for p in pages_text) >= max_chars:
            break
    combined = _clean_whitespace("\n\n".join(pages_text))
    return combined[:max_chars]


def extract_web_article(html: str, max_chars: int = 12000) -> str:
    """Extract main readable text from a blog post or news article HTML page."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "nav", "header", "footer", "aside", "form", "noscript"]):
        tag.decompose()
    main = soup.find("article") or soup.find("main") or soup.find("body") or soup
    paragraphs = [
        p.get_text(" ", strip=True)
        for p in main.find_all(["h1", "h2", "h3", "p", "li"])
        if len(p.get_text(" ", strip=True)) > 25
    ]
    text = _clean_whitespace("\n\n".join(paragraphs) if paragraphs else main.get_text("\n", strip=True))
    return text[:max_chars]


class FullTextReader:
    """Reads full paper text via arXiv HTML -> PDF fallback -> Abstract fallback."""

    def __init__(
        self,
        http: PoliteHttpClient,
        enable_html: bool = True,
        enable_pdf: bool = True,
        max_pdf_bytes: int = 15_728_640,
        max_pdf_pages: int = 18,
        max_chars: int = 28_000,
    ) -> None:
        self.http = http
        self.enable_html = enable_html
        self.enable_pdf = enable_pdf
        self.max_pdf_bytes = max_pdf_bytes
        self.max_pdf_pages = max_pdf_pages
        self.max_chars = max_chars

    def read_paper(self, paper: PaperRecord) -> tuple[str, str]:
        """Return (full_text_or_abstract, source_kind) where source_kind is full_html|full_pdf|abstract."""
        if self.enable_html and paper.html_url:
            try:
                cap = max(1_000_000, self.max_chars * 100)
                status, content, _h = self.http.get_capped(paper.html_url, max_bytes=cap)
                if status == 200 and content is not None:
                    html = content.decode("utf-8", errors="ignore")
                    if "<html" in html.lower():
                        extracted = extract_arxiv_html_sections(html, max_chars=self.max_chars)
                        if len(extracted) > max(400, len(paper.abstract) + 150):
                            return extracted, "full_html"
            except Exception:
                pass

        if self.enable_pdf and paper.pdf_url:
            try:
                status, content, headers = self.http.get_capped(paper.pdf_url, max_bytes=self.max_pdf_bytes)
                if status == 200 and content is not None:
                    if content[:4] == b"%PDF" or "pdf" in headers.get("content-type", "").lower():
                        extracted = extract_pdf_text(
                            content, max_pages=self.max_pdf_pages, max_chars=self.max_chars
                        )
                        if len(extracted) > max(300, len(paper.abstract) + 100):
                            return extracted, "full_pdf"
            except Exception:
                pass

        return paper.abstract, "abstract"

    def read_web_url(self, url: str, max_chars: int = 10000) -> str:
        try:
            cap = max(1_000_000, max_chars * 100)
            status, content, _h = self.http.get_capped(url, max_bytes=cap)
            if status == 200 and content is not None:
                return extract_web_article(content.decode("utf-8", errors="ignore"), max_chars=max_chars)
        except Exception:
            pass
        return ""
