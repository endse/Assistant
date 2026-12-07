"""Academic, full-text, and news source connectors."""

from research_agent.sources.arxiv import ArxivClient
from research_agent.sources.dedup import (
    canonical_paper_id,
    deduplicate_news,
    extract_code_urls,
    merge_papers,
)
from research_agent.sources.fulltext import FullTextReader, extract_web_article
from research_agent.sources.huggingface import HuggingFacePapersClient
from research_agent.sources.news import NewsCollector
from research_agent.sources.openalex import OpenAlexClient
from research_agent.sources.semantic_scholar import SemanticScholarClient

__all__ = [
    "ArxivClient",
    "FullTextReader",
    "HuggingFacePapersClient",
    "NewsCollector",
    "OpenAlexClient",
    "SemanticScholarClient",
    "canonical_paper_id",
    "deduplicate_news",
    "extract_code_urls",
    "extract_web_article",
    "merge_papers",
]
