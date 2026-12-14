"""Tests for KnowledgeBaseStore (JSONL, Markdown notes, SQLite FTS5 BM25, checkpoints)."""

from __future__ import annotations

from research_agent.kb.store import KnowledgeBaseStore
from research_agent.models import NewsItem, PaperDeepNotes, PaperRecord


def test_kb_upsert_fts5_search_and_checkpoints(tmp_path):
    store = KnowledgeBaseStore(tmp_path)

    p1 = PaperRecord(
        canonical_id="arxiv:2601.00001",
        title="Test-Time Compute Scaling with Verifiers",
        abstract="We show how verifier-guided tree search improves mathematical reasoning.",
        published_date="2026-12-05",
        sources=["arxiv"],
        url="https://arxiv.org/abs/2601.00001",
        keywords=["test-time compute", "reasoning"],
        relevance_score=8.5,
        deep_notes=PaperDeepNotes(
            core_claim="Verifier-guided search outperforms naive majority voting.",
            methodology="MCTS with process reward model.",
            extracted_from="full_html",
            confidence="high",
        ),
    )
    p2 = PaperRecord(
        canonical_id="arxiv:2601.00002",
        title="Quantized KV Cache Compression for Long Contexts",
        abstract="2-bit KV cache quantization cuts memory by 4x.",
        published_date="2026-12-04",
        sources=["arxiv"],
        url="https://arxiv.org/abs/2601.00002",
        keywords=["quantization", "kv cache"],
        relevance_score=6.0,
    )

    added = store.upsert_papers([p2, p1], write_notes=True)
    assert added == 2
    assert (tmp_path / "knowledge_base" / "papers.jsonl").exists()
    assert (tmp_path / "knowledge_base" / "papers" / "arxiv_2601.00001.md").exists()

    # Search handles special punctuation cleanly via sanitization
    hits = store.search_papers("verifier tree search!", limit=5)
    assert len(hits) == 1
    assert hits[0].canonical_id == "arxiv:2601.00001"

    store.upsert_articles(
        [
            NewsItem(
                canonical_id="news:abc",
                title="Open Weights Release",
                url="https://example.com/news",
                source="AI Blog",
                published_date="2026-12-06",
                score=50,
            )
        ]
    )
    stats = store.stats()
    assert stats["total_papers"] == 2
    assert stats["deep_analyzed_papers"] == 1
    assert stats["total_articles"] == 1

    store.save_checkpoint("deep-test-run", {"completed_ids": ["arxiv:2601.00001"], "step": 5})
    loaded = store.load_checkpoint("deep-test-run")
    assert loaded is not None
    assert loaded["completed_ids"] == ["arxiv:2601.00001"]


def test_kb_export_bibtex_markdown_json(tmp_path):
    from research_agent.kb.export import export_kb

    store = KnowledgeBaseStore(tmp_path)
    p1 = PaperRecord(
        canonical_id="arxiv:2601.00001",
        arxiv_id="2601.00001",
        title="Test-Time Compute Scaling",
        authors=["Alice Smith", "Bob Jones"],
        abstract="We evaluate tree search for reasoning.",
        published_date="2026-12-05",
        sources=["arxiv"],
        url="https://arxiv.org/abs/2601.00001",
        categories=["cs.AI"],
        relevance_score=9.0,
    )
    store.upsert_papers([p1], write_notes=False)

    bib = export_kb(store, fmt="bibtex")
    assert "@article{smith2026test," in bib
    assert "eprint = {2601.00001}" in bib
    assert "archivePrefix = {arXiv}" in bib

    md = export_kb(store, fmt="markdown")
    assert "# Knowledge Base Export (1 papers)" in md
    assert "Test-Time Compute Scaling" in md

    js = export_kb(store, fmt="json")
    assert '"canonical_id": "arxiv:2601.00001"' in js
