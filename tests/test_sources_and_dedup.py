"""Tests for arXiv, HuggingFace, Semantic Scholar, OpenAlex, full-text reader, news, and dedup."""

from __future__ import annotations

import io

import httpx
from pypdf import PdfWriter

from research_agent.http_client import PoliteHttpClient
from research_agent.models import PaperRecord
from research_agent.sources.arxiv import ArxivClient
from research_agent.sources.dedup import merge_papers
from research_agent.sources.fulltext import (
    FullTextReader,
    extract_arxiv_html_sections,
    extract_web_article,
)
from research_agent.sources.huggingface import HuggingFacePapersClient
from research_agent.sources.news import NewsCollector
from research_agent.sources.openalex import OpenAlexClient, reconstruct_abstract
from research_agent.sources.semantic_scholar import SemanticScholarClient

ARXIV_XML = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
  <entry>
    <id>http://arxiv.org/abs/2611.00123v1</id>
    <updated>2026-12-06T00:00:00Z</updated>
    <published>2026-12-06T00:00:00Z</published>
    <title>Autonomous Tool-Using Research Agents</title>
    <summary>We build an agent for heavy research. Code at https://github.com/nous/research-demo.</summary>
    <author><name>Jane Doe</name></author>
    <category term="cs.AI" />
  </entry>
</feed>"""


def test_arxiv_hf_s2_openalex_and_merge():
    def handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if "export.arxiv.org" in u:
            return httpx.Response(200, text=ARXIV_XML)
        if "huggingface.co/api/daily_papers" in u:
            return httpx.Response(
                200,
                json=[
                    {
                        "paper": {
                            "id": "2611.00123",
                            "title": "Autonomous Tool-Using Research Agents",
                            "summary": "Curated summary on HF.",
                            "upvotes": 88,
                            "publishedAt": "2026-12-06T12:00:00Z",
                        }
                    }
                ],
            )
        if "semanticscholar.org/graph/v1/paper/search" in u:
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "paperId": "s2-abc",
                            "externalIds": {"ArXiv": "2611.00123", "DOI": "10.1000/xyz"},
                            "title": "Autonomous Tool-Using Research Agents",
                            "abstract": "S2 abstract.",
                            "year": 2026,
                            "citationCount": 17,
                            "influentialCitationCount": 4,
                            "authors": [{"name": "Jane Doe"}],
                        }
                    ]
                },
            )
        if "/references" in u:
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "citedPaper": {
                                "paperId": "s2-ref-1",
                                "externalIds": {"ArXiv": "2501.99999"},
                                "title": "Foundational ReAct Prompting",
                                "citationCount": 500,
                                "influentialCitationCount": 90,
                            }
                        }
                    ]
                },
            )
        if "/citations" in u:
            return httpx.Response(200, json={"data": []})
        if "api.openalex.org" in u:
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "id": "https://openalex.org/W123",
                            "title": "Cross-Disciplinary AI Scientist",
                            "doi": "https://doi.org/10.1038/s41586-026-00001",
                            "publication_date": "2026-12-01",
                            "cited_by_count": 25,
                            "abstract_inverted_index": {"AI": [0], "accelerates": [1], "discovery.": [2]},
                            "authorships": [{"author": {"display_name": "Dr. A"}}],
                            "concepts": [{"display_name": "Artificial intelligence"}],
                        }
                    ]
                },
            )
        return httpx.Response(404)

    http = PoliteHttpClient(transport=httpx.MockTransport(handler), enforce_rate_limits=False)
    arxiv_papers = ArxivClient(http).search(categories=["cs.AI"])
    hf_papers = HuggingFacePapersClient(http).fetch_daily()
    s2 = SemanticScholarClient(http)
    s2_papers = s2.search("autonomous agents")
    snowballed = s2.snowball_citations(s2_papers[0], max_references=2, max_citations=2)
    oa_papers = OpenAlexClient(http).search("AI scientist")

    merged = merge_papers(arxiv_papers + hf_papers + s2_papers)
    assert len(merged) == 1
    p = merged[0]
    assert p.canonical_id == "arxiv:2611.00123"
    assert p.upvotes == 88
    assert p.citation_count == 17
    assert "https://github.com/nous/research-demo" in p.code_urls
    assert set(p.sources) == {"arxiv", "huggingface_daily", "semantic_scholar"}
    assert len(snowballed) == 1
    assert snowballed[0].canonical_id == "arxiv:2501.99999"
    assert len(oa_papers) == 1
    assert oa_papers[0].abstract == "AI accelerates discovery."
    assert reconstruct_abstract(None) == ""


def test_fulltext_html_and_pdf_fallback():
    html_sample = """
    <html><body>
      <section><h2>1 Introduction</h2><p>This paper introduces a novel verifier architecture for autonomous agents across multi-step tool benchmarks, demonstrating consistent accuracy gains across complex reasoning tasks and dynamic tool environments.</p></section>
      <section><h2>2 Methodology</h2><p>We combine Monte Carlo tree search with process reward modeling to prune invalid tool calls early during multi-turn execution and reduce wasted token consumption across long-horizon research tasks.</p></section>
      <section><h2>3 Experiments</h2><p>Across standard reasoning and retrieval suites, our verifier-guided agent improves task completion accuracy by 18.5% over greedy baselines while cutting redundant API calls by more than 35%.</p></section>
      <section class="ltx_bibliography"><h2>References</h2><p>Should be stripped.</p></section>
    </body></html>
    """
    extracted = extract_arxiv_html_sections(html_sample)
    assert "Monte Carlo tree search" in extracted
    assert "Should be stripped" not in extracted

    # Create a tiny valid blank PDF for pypdf fallback check
    buf = io.BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.write(buf)
    pdf_bytes = buf.getvalue()

    def handler(request: httpx.Request) -> httpx.Response:
        if "/html/" in str(request.url):
            return httpx.Response(200, text=html_sample)
        if "/pdf/" in str(request.url):
            return httpx.Response(200, content=pdf_bytes, headers={"content-type": "application/pdf"})
        return httpx.Response(200, text="<html><article><p>Clean article content over twenty five chars.</p></article></html>")

    http = PoliteHttpClient(transport=httpx.MockTransport(handler), enforce_rate_limits=False)
    reader = FullTextReader(http)
    paper = PaperRecord(
        canonical_id="arxiv:2611.00123",
        title="Demo",
        abstract="Short abstract.",
        html_url="https://arxiv.org/html/2611.00123",
        pdf_url="https://arxiv.org/pdf/2611.00123.pdf",
    )
    text, kind = reader.read_paper(paper)
    assert kind == "full_html"
    assert "Methodology" in text

    # When HTML disabled, falls back cleanly to abstract if PDF has no text
    reader_no_html = FullTextReader(http, enable_html=False)
    text2, kind2 = reader_no_html.read_paper(paper)
    assert kind2 == "abstract"
    assert text2 == "Short abstract."

    assert "Clean article content" in extract_web_article(
        "<html><body><nav>menu</nav><article><p>Clean article content is extracted properly.</p></article></body></html>"
    )


def test_news_collector_rss_and_hn():
    rss_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><title>AI Lab</title>
      <item><title>New Open Model</title><link>https://lab.example/post</link><description>Fast model released.</description></item>
    </channel></rss>"""

    def handler(request: httpx.Request) -> httpx.Response:
        if "hn.algolia.com" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "hits": [
                        {
                            "objectID": "99",
                            "title": "Hermes Agent Released",
                            "url": "https://github.com/NousResearch/hermes-agent",
                            "points": 320,
                            "num_comments": 85,
                            "created_at": "2026-12-06T10:00:00Z",
                        }
                    ]
                },
            )
        return httpx.Response(200, text=rss_xml)

    http = PoliteHttpClient(transport=httpx.MockTransport(handler), enforce_rate_limits=False)
    collector = NewsCollector(http)
    items = collector.collect_all(
        {
            "news": {
                "rss_feeds": [{"name": "AI Lab", "url": "https://lab.example/rss.xml", "category": "lab_blog"}],
                "hacker_news": {"enabled": True, "queries": ["Hermes"], "min_points": 20, "max_items": 10},
                "reddit": {"enabled": False},
            }
        }
    )
    assert len(items) == 2
    assert any(i.source == "Hacker News" and i.score == 320 for i in items)


def test_openalex_citation_snowballing():
    def handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if u.endswith("/W100"):
            return httpx.Response(
                200,
                json={
                    "id": "https://openalex.org/W100",
                    "title": "Seed Paper",
                    "referenced_works": ["https://openalex.org/W200"],
                },
            )
        if "filter=openalex%3AW200" in u or "filter=openalex:W200" in u:
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "id": "https://openalex.org/W200",
                            "title": "Referenced Foundation Paper",
                            "publication_date": "2024-05-01",
                            "cited_by_count": 400,
                        }
                    ]
                },
            )
        if "cites%3AW100" in u or "cites:W100" in u:
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "id": "https://openalex.org/W300",
                            "title": "Follow-Up Citing Paper",
                            "publication_date": "2026-10-01",
                            "cited_by_count": 15,
                        }
                    ]
                },
            )
        return httpx.Response(404)

    http = PoliteHttpClient(transport=httpx.MockTransport(handler), enforce_rate_limits=False)
    oa = OpenAlexClient(http)
    seed = PaperRecord(canonical_id="title:seed", title="Seed Paper", openalex_id="https://openalex.org/W100")
    snowballed = oa.snowball_citations(seed, max_references=3, max_citations=3)
    titles = {p.title for p in snowballed}
    assert titles == {"Referenced Foundation Paper", "Follow-Up Citing Paper"}
