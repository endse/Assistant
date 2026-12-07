"""Tests for configuration loading, YAML routines, and dataclass serialization."""

from __future__ import annotations

from pathlib import Path

from research_agent.config import load_config
from research_agent.models import NewsItem, PaperDeepNotes, PaperRecord, RoutineConfig


def test_load_repo_config(monkeypatch):
    repo_root = Path(__file__).resolve().parents[1]
    monkeypatch.setenv("GEMINI_MODEL", "gemini-custom-test")
    cfg = load_config(repo_root)

    assert "frontier_ai_agents" in cfg.domains
    assert "cross_disciplinary_science" in cfg.domains
    assert len(cfg.providers) == 3
    assert cfg.providers[0].name == "gemini"
    assert cfg.providers[0].resolve_models()[0] == "gemini-custom-test"
    assert "daily-ai-radar" in cfg.routines
    assert "weekly-synthesis" in cfg.routines
    assert cfg.routines["example-custom-routine"].enabled is False if "example-custom-routine" in cfg.routines else True
    assert cfg.routines["open-source-agents-watch"].enabled is False


def test_model_roundtrip_serialization():
    notes = PaperDeepNotes(
        core_claim="Test-time compute scales reasoning accuracy.",
        methodology="Tree search with learned verifier.",
        datasets_benchmarks=["MATH", "GSM8K"],
        quantitative_results=["+12.4% on MATH-500"],
        key_innovations=["Adaptive verifier pruning"],
        limitations=["Higher inference latency"],
        practical_takeaways="Use verifier-guided search on hard queries.",
        extracted_from="full_html",
        confidence="high",
    )
    paper = PaperRecord(
        canonical_id="arxiv:2601.12345",
        title="Scaling Test-Time Compute",
        arxiv_id="2601.12345",
        authors=["Alice Smith", "Bob Jones"],
        abstract="We study test-time compute.",
        published_date="2026-01-15",
        sources=["arxiv", "huggingface_daily"],
        url="https://arxiv.org/abs/2601.12345",
        code_urls=["https://github.com/example/ttc"],
        citation_count=42,
        upvotes=99,
        deep_notes=notes,
    )
    restored = PaperRecord.from_dict(paper.to_dict())
    assert restored.canonical_id == paper.canonical_id
    assert restored.deep_notes is not None
    assert restored.deep_notes.extracted_from == "full_html"
    assert restored.deep_notes.quantitative_results == ["+12.4% on MATH-500"]

    news = NewsItem(
        canonical_id="news:1",
        title="Hermes Agent Release",
        url="https://example.com/hermes",
        source="Hacker News",
        score=210,
    )
    assert NewsItem.from_dict(news.to_dict()).score == 210

    routine = RoutineConfig.from_dict({"id": "custom", "name": "Custom", "mode": "deep_research"})
    assert routine.mode == "deep_research"
