"""7-Stage Heavy Deep-Research Engine with citation snowballing, full-paper reading, and checkpoints."""

from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, datetime
from typing import Any

from research_agent.config import AppConfig
from research_agent.http_client import PoliteHttpClient
from research_agent.kb.export import export_papers_bibtex
from research_agent.kb.store import KnowledgeBaseStore
from research_agent.llm.router import LLMRouter, ZeroLLMUnavailableError
from research_agent.models import NewsItem, PaperDeepNotes, PaperRecord, ResearchReport
from research_agent.notifiers.base import NotificationPayload, write_github_step_summary
from research_agent.notifiers.dispatcher import NotificationDispatcher
from research_agent.pipelines.scoring import score_news_item, score_paper
from research_agent.sources.arxiv import ArxivClient
from research_agent.sources.dedup import merge_papers
from research_agent.sources.fulltext import FullTextReader
from research_agent.sources.huggingface import HuggingFacePapersClient
from research_agent.sources.news import NewsCollector
from research_agent.sources.openalex import OpenAlexClient
from research_agent.sources.semantic_scholar import SemanticScholarClient

DEPTH_PRESETS: dict[str, dict[str, int]] = {
    "quick": {"max_papers": 4, "snowball_seeds": 0, "snowball_refs": 0, "snowball_cites": 0, "web_articles": 2},
    "standard": {"max_papers": 8, "snowball_seeds": 4, "snowball_refs": 4, "snowball_cites": 4, "web_articles": 4},
    "deep": {"max_papers": 14, "snowball_seeds": 6, "snowball_refs": 5, "snowball_cites": 5, "web_articles": 6},
}


def _slugify(text: str, max_len: int = 48) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return (slug[:max_len].rstrip("-") or "research-report")


def _decompose_topic(topic: str, llm: LLMRouter) -> tuple[list[str], list[str]]:
    """Stage 1: Expand topic into targeted search queries and research sub-questions."""
    fallback_queries = [topic]
    words = [w for w in re.findall(r"[a-zA-Z0-9-]+", topic) if len(w) > 2]
    if len(words) >= 3:
        fallback_queries.append(" ".join(words[:4]) + " benchmark")
        fallback_queries.append(" ".join(words[:4]) + " survey architecture")
    fallback_questions = [
        f"What are the primary architectures and methods addressing {topic}?",
        "What empirical benchmarks, quantitative gains, and trade-offs are reported?",
        "What key limitations, failure modes, and open research gaps remain?",
    ]

    if not llm.has_available_provider():
        return fallback_queries, fallback_questions

    try:
        parsed, _ = llm.complete_json(
            system_prompt=(
                "You are a principal research scientist planning a literature review. "
                "Return JSON with keys: queries (list of 3-5 concise academic search queries) "
                "and sub_questions (list of 3-5 specific technical research questions)."
            ),
            user_prompt=f"Research topic: {topic}",
            prefer_long_context=False,
            max_tokens=700,
        )
        if isinstance(parsed, dict):
            queries = [str(q).strip() for q in (parsed.get("queries") or []) if str(q).strip()][:5]
            questions = [str(q).strip() for q in (parsed.get("sub_questions") or []) if str(q).strip()][:5]
            if queries:
                return queries, (questions or fallback_questions)
    except Exception:
        pass
    return fallback_queries, fallback_questions


def _split_text_chunks(text: str, chunk_chars: int, max_chunks: int = 3) -> list[str]:
    """Split long paper text into section-aware overlapping chunks."""
    if len(text) <= chunk_chars:
        return [text]
    chunks: list[str] = []
    overlap = min(600, chunk_chars // 10)
    start = 0
    while start < len(text) and len(chunks) < max_chunks:
        end = min(len(text), start + chunk_chars)
        if end < len(text):
            boundary = text.rfind("\n## ", start + chunk_chars // 2, end)
            if boundary != -1:
                end = boundary
        chunks.append(text[start:end].strip())
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return [c for c in chunks if c]


def _merge_deep_notes(notes_list: list[PaperDeepNotes], source_kind: str) -> PaperDeepNotes:
    """Merge structured extractions across multiple chunks of a single paper."""
    if len(notes_list) == 1:
        notes_list[0].extracted_from = source_kind
        return notes_list[0]

    def _dedup_list(field_name: str) -> list[str]:
        seen: set[str] = set()
        merged: list[str] = []
        for n in notes_list:
            for item in getattr(n, field_name):
                norm = item.strip().lower()
                if item.strip() and norm not in seen:
                    seen.add(norm)
                    merged.append(item.strip())
        return merged

    claims = [n.core_claim.strip() for n in notes_list if n.core_claim.strip()]
    methods = [n.methodology.strip() for n in notes_list if n.methodology.strip()]
    takeaways = [n.practical_takeaways.strip() for n in notes_list if n.practical_takeaways.strip()]
    conf_rank = {"high": 3, "medium": 2, "low": 1}
    best_conf = max((n.confidence for n in notes_list), key=lambda c: conf_rank.get(c, 0))

    return PaperDeepNotes(
        core_claim=claims[0] if claims else "",
        methodology=" ".join(dict.fromkeys(methods))[:900],
        datasets_benchmarks=_dedup_list("datasets_benchmarks"),
        quantitative_results=_dedup_list("quantitative_results"),
        key_innovations=_dedup_list("key_innovations"),
        limitations=_dedup_list("limitations"),
        practical_takeaways=" ".join(dict.fromkeys(takeaways))[:600],
        extracted_from=source_kind,
        confidence=best_conf,
    )


def _extract_structured_notes(
    paper: PaperRecord,
    text: str,
    source_kind: str,
    topic: str,
    sub_questions: list[str],
    llm: LLMRouter,
) -> PaperDeepNotes:
    """Stage 5 (Map): Extract dense structured evidence from full paper text (chunked if needed)."""
    if llm.has_available_provider():
        system_prompt = (
            "You are performing heavy academic literature extraction. Extract concrete evidence from the paper "
            "as JSON with keys: core_claim (string), methodology (string, 2-4 sentences), "
            "datasets_benchmarks (list[str]), quantitative_results (list[str] with exact numbers/baselines), "
            "key_innovations (list[str]), limitations (list[str]), practical_takeaways (string), "
            "confidence ('high'|'medium'|'low'). Do not invent numbers not in the text."
        )
        max_chars = max(3000, llm.effective_max_input_chars(prefer_long_context=True) - 1800)
        chunks = _split_text_chunks(text, chunk_chars=max_chars, max_chunks=3)
        extracted_parts: list[PaperDeepNotes] = []
        for idx, chunk in enumerate(chunks, start=1):
            chunk_label = f" (chunk {idx}/{len(chunks)})" if len(chunks) > 1 else ""
            user_prompt = (
                f"Target Research Topic: {topic}\n"
                f"Sub-questions: {'; '.join(sub_questions)}\n\n"
                f"Paper Title: {paper.title}\n"
                f"Published: {paper.published_date}\n"
                f"Source Depth: {source_kind}{chunk_label}\n\n"
                f"Paper Text:\n{chunk}"
            )
            try:
                parsed, _ = llm.complete_json(
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    prefer_long_context=True,
                    max_tokens=1600,
                )
                if isinstance(parsed, dict):
                    notes = PaperDeepNotes.from_dict(parsed)
                    if notes:
                        extracted_parts.append(notes)
            except Exception:
                continue
        if extracted_parts:
            return _merge_deep_notes(extracted_parts, source_kind=source_kind)

    # Deterministic fallback extraction
    sentences = re.split(r"(?<=[.!?])\s+", (paper.abstract or text[:1500]).strip())
    core = " ".join(sentences[:2])[:500]
    method = " ".join(sentences[2:5])[:500] or "Full methodology available in source paper."
    nums = re.findall(r"[^.!?]*\b\d+(?:\.\d+)?%[^.!?]*[.!?]", text[:12000])[:4]
    return PaperDeepNotes(
        core_claim=core,
        methodology=method,
        quantitative_results=[n.strip() for n in nums],
        extracted_from=source_kind,
        confidence="low",
    )


def _identify_gap_query(
    topic: str,
    sub_questions: list[str],
    papers: list[PaperRecord],
    llm: LLMRouter,
) -> str:
    """Identify the biggest unanswered research gap for Stage 5.5 follow-up retrieval."""
    if not papers:
        return ""
    if llm.has_available_provider():
        brief = "\n".join(
            f"- {p.title}: {p.deep_notes.core_claim[:140] if p.deep_notes else p.abstract[:140]}"
            for p in papers[:8]
        )
        try:
            parsed, _ = llm.complete_json(
                system_prompt=(
                    "You identify missing coverage in a literature review. Return JSON with key "
                    "'gap_query' (one concise academic search query of 4-8 words targeting the biggest "
                    "unanswered aspect or contradiction, or empty string if covered)."
                ),
                user_prompt=f"Topic: {topic}\nSub-questions: {'; '.join(sub_questions)}\n\nPapers so far:\n{brief}",
                prefer_long_context=False,
                max_tokens=200,
            )
            if isinstance(parsed, dict):
                q = str(parsed.get("gap_query") or "").strip()
                if q:
                    return q
        except Exception:
            pass
    return f"{topic} limitations evaluation"


def _build_comparison_table(papers: list[PaperRecord]) -> str:
    rows = [
        "| # | Paper | Year/Date | Depth | Core Method | Key Result / Claim | Code |",
        "|---|---|---|---|---|---|---|",
    ]
    for idx, p in enumerate(papers, start=1):
        n = p.deep_notes or PaperDeepNotes(core_claim=p.abstract[:160])
        method = (n.methodology or "—").replace("|", "/").replace("\n", " ")[:120]
        res = (
            n.quantitative_results[0]
            if n.quantitative_results
            else (n.core_claim or p.abstract)
        ).replace("|", "/").replace("\n", " ")[:130]
        code = f"[Repo]({p.code_urls[0]})" if p.code_urls else "—"
        title_short = p.title.replace("|", "/")[:60]
        rows.append(
            f"| [{idx}] | [{title_short}]({p.url}) | {p.published_date or '—'} | `{n.extracted_from}` | {method} | {res} | {code} |"
        )
    return "\n".join(rows)


def _synthesize_report_body(
    topic: str,
    depth: str,
    queries: list[str],
    sub_questions: list[str],
    papers: list[PaperRecord],
    kb_recalled: list[PaperRecord],
    news_items: list[NewsItem],
    llm: LLMRouter,
    prompt_instructions: str = "",
    bib_filename: str = "",
) -> tuple[str, str]:
    """Stage 6 (Reduce): Produce cross-paper synthesis and short executive summary."""
    comparison_table = _build_comparison_table(papers)

    evidence_blocks: list[str] = []
    for idx, p in enumerate(papers, start=1):
        n = p.deep_notes or PaperDeepNotes(core_claim=p.abstract)
        evidence_blocks.append(
            f"[{idx}] {p.title} ({p.published_date}, citations={p.citation_count}, depth={n.extracted_from})\n"
            f"Claim: {n.core_claim}\n"
            f"Method: {n.methodology}\n"
            f"Benchmarks: {', '.join(n.datasets_benchmarks[:5])}\n"
            f"Results: {'; '.join(n.quantitative_results[:4])}\n"
            f"Innovations: {'; '.join(n.key_innovations[:4])}\n"
            f"Limitations: {'; '.join(n.limitations[:4])}"
        )

    kb_context = "\n".join(
        f"- [KB] {p.title} ({p.canonical_id}): {p.deep_notes.core_claim if p.deep_notes else p.abstract[:180]}"
        for p in kb_recalled[:5]
    )
    web_context = "\n".join(
        f"- {w.title} ({w.source}, {w.url}): {(w.extracted_text or w.summary)[:350]}"
        for w in news_items[:5]
    )

    llm_synthesis = ""
    if llm.has_available_provider() and papers:
        system_prompt = (
            "You are a senior research scientist authoring an exhaustive, publication-grade synthesis report. "
            "Use inline citations like [1], [2] matching the numbered paper list. Be rigorous, concrete, and critical. "
            "Write four Markdown sections using '## ' headings:\n"
            "## Executive Summary\n"
            "## Thematic Findings & Technical Analysis\n"
            "## Consensus, Contradictions & Research Gaps\n"
            "## Actionable Recommendations & Open Questions\n"
            + (f"\nAdditional Guidance: {prompt_instructions}" if prompt_instructions else "")
        )
        user_prompt = (
            f"Topic: {topic}\nSub-questions: {'; '.join(sub_questions)}\n\n"
            f"Numbered Paper Evidence:\n" + "\n\n".join(evidence_blocks)
            + (f"\n\nPrior Knowledge Base Recall:\n{kb_context}" if kb_context else "")
            + (f"\n\nWeb / Industry Context:\n{web_context}" if web_context else "")
        )
        try:
            resp = llm.complete_text(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                prefer_long_context=True,
                max_tokens=3200,
            )
            llm_synthesis = resp.text
        except ZeroLLMUnavailableError:
            llm_synthesis = ""

    if not llm_synthesis:
        # Deterministic structured synthesis fallback
        findings_lines = [
            f"- **[{idx}] {p.title}**: {p.deep_notes.core_claim if p.deep_notes else p.abstract[:260]}"
            for idx, p in enumerate(papers, start=1)
        ]
        gaps = []
        for idx, p in enumerate(papers, start=1):
            if p.deep_notes and p.deep_notes.limitations:
                gaps.append(f"- **[{idx}]** {'; '.join(p.deep_notes.limitations[:2])}")
        llm_synthesis = "\n".join(
            [
                "## Executive Summary",
                (
                    f"This `{depth}` automated research pass analyzed **{len(papers)}** primary papers "
                    f"across arXiv, Hugging Face Daily Papers, Semantic Scholar, and OpenAlex, recalling "
                    f"**{len(kb_recalled)}** related papers from the persistent Knowledge Base."
                ),
                "",
                "## Thematic Findings & Technical Analysis",
                *findings_lines,
                "",
                "## Consensus, Contradictions & Research Gaps",
                *(gaps or ["- Full-paper gap extraction requires an active LLM key; inspect individual paper notes in `knowledge_base/papers/`."]),
                "",
                "## Actionable Recommendations & Open Questions",
                *[f"- {q}" for q in sub_questions],
            ]
        )

    short_summary = llm_synthesis[:1400]
    bib_lines = []
    for idx, p in enumerate(papers, start=1):
        authors_str = ", ".join(p.authors[:4]) + (" et al." if len(p.authors) > 4 else "")
        bib_lines.append(
            f"{idx}. **{p.title}** — {authors_str or 'Unknown'} ({p.published_date or 'n.d.'}). "
            f"[Paper]({p.url})" + (f" | [PDF]({p.pdf_url})" if p.pdf_url else "") +
            (f" | [Code]({p.code_urls[0]})" if p.code_urls else "")
        )

    full_md = "\n".join(
        [
            f"# Heavy Deep-Research Report: {topic}",
            "",
            f"- **Depth:** `{depth}` | **Papers Deep-Analyzed:** {len(papers)} | **KB Recalled:** {len(kb_recalled)}",
            f"- **Queries Executed:** {', '.join(f'`{q}`' for q in queries)}",
            "",
            llm_synthesis.strip(),
            "",
            "## Cross-Paper Comparison Matrix",
            "",
            comparison_table,
            "",
            *(
                ["## Web & Industry Context", "", web_context, ""]
                if web_context
                else []
            ),
            "## Annotated Bibliography",
            *(
                [f"*BibTeX export:* [{bib_filename}]({bib_filename})", ""]
                if bib_filename
                else [""]
            ),
            *bib_lines,
        ]
    )
    return full_md, short_summary


def run_deep_research(
    cfg: AppConfig,
    topic: str,
    depth: str = "standard",
    max_papers: int | None = None,
    domain_keys: list[str] | None = None,
    issue_number: int | None = None,
    telegram_chat_id: str | None = None,
    resume_run_id: str | None = None,
    prompt_instructions: str = "",
    notifiers: list[str] | None = None,
    http: PoliteHttpClient | None = None,
    llm: LLMRouter | None = None,
    kb: KnowledgeBaseStore | None = None,
    dispatcher: NotificationDispatcher | None = None,
    dry_run: bool = False,
    no_llm: bool = False,
) -> ResearchReport:
    """Execute the 7-stage Heavy Deep-Research Engine."""
    preset = DEPTH_PRESETS.get(depth, DEPTH_PRESETS["standard"])
    target_n = max_papers or preset["max_papers"]
    own_http = http is None
    own_llm = llm is None
    http_client = http or PoliteHttpClient()
    llm_router = llm or LLMRouter(cfg.providers, disabled=no_llm)
    kb_store = kb or KnowledgeBaseStore(cfg.root_dir)
    notif = dispatcher or NotificationDispatcher(root_dir=cfg.root_dir)

    date_str = datetime.now(UTC).strftime("%Y-%m-%d")
    slug = _slugify(topic)
    run_suffix = uuid.uuid4().hex[:6]  # same topic twice in one day must not overwrite the first report
    run_id = resume_run_id or f"deep-{date_str}-{slug}-{run_suffix}"

    try:
        domains = cfg.active_domains(domain_keys)

        # Stage 0: KB Recall & Checkpoint Resume
        kb_recalled = kb_store.search_papers(topic, limit=6)
        checkpoint: dict[str, Any] = (
            kb_store.load_checkpoint(run_id) if resume_run_id else None
        ) or {}

        if checkpoint.get("candidates"):
            queries = [str(x) for x in checkpoint.get("queries", [topic])]
            sub_questions = [str(x) for x in checkpoint.get("sub_questions", [])]
            candidates = [PaperRecord.from_dict(d) for d in checkpoint["candidates"]]
            news_items = [NewsItem.from_dict(d) for d in checkpoint.get("news_items", [])]
        else:
            # Stage 1: Query Decomposition
            queries, sub_questions = _decompose_topic(topic, llm_router)

            # Stage 2: Broad Multi-Source Retrieval
            acad_cfg = cfg.sources.get("academic", {}) or {}
            raw_papers: list[PaperRecord] = []

            if (acad_cfg.get("arxiv", {}) or {}).get("enabled", True):
                arxiv = ArxivClient(http_client)
                for q in queries[:3]:
                    raw_papers.extend(arxiv.search(query=q, max_results=12, sort_by="relevance"))

            if (acad_cfg.get("huggingface_daily_papers", {}) or {}).get("enabled", True):
                raw_papers.extend(HuggingFacePapersClient(http_client).fetch_daily(limit=20))

            s2_client = SemanticScholarClient(http_client)
            if (acad_cfg.get("semantic_scholar", {}) or {}).get("enabled", True):
                for q in queries[:2]:
                    raw_papers.extend(s2_client.search(query=q, limit=12))

            if (acad_cfg.get("openalex", {}) or {}).get("enabled", True):
                oa = OpenAlexClient(http_client)
                for q in queries[:2]:
                    raw_papers.extend(oa.search(query=q, limit=12))

            merged = merge_papers(raw_papers)
            scored = [score_paper(p, domains, extra_query=topic) for p in merged]
            scored.sort(key=lambda p: (p.relevance_score, p.citation_count, p.upvotes), reverse=True)

            # Stage 3: 1-hop Citation Snowballing on top seeds (S2 -> OpenAlex fallback)
            seed_count = preset["snowball_seeds"]
            if seed_count > 0:
                snowballed: list[PaperRecord] = []
                use_s2 = (acad_cfg.get("semantic_scholar", {}) or {}).get("enabled", True)
                use_oa = (acad_cfg.get("openalex", {}) or {}).get("enabled", True)
                oa_snowball = OpenAlexClient(http_client) if use_oa else None

                for seed in scored[:seed_count]:
                    seed_hits: list[PaperRecord] = []
                    if use_s2:
                        seed_hits.extend(
                            s2_client.snowball_citations(
                                seed,
                                max_references=preset["snowball_refs"],
                                max_citations=preset["snowball_cites"],
                            )
                        )
                    if len(seed_hits) < 2 and oa_snowball is not None:
                        seed_hits.extend(
                            oa_snowball.snowball_citations(
                                seed,
                                max_references=preset["snowball_refs"],
                                max_citations=preset["snowball_cites"],
                            )
                        )
                    snowballed.extend(seed_hits)
                if snowballed:
                    scored = merge_papers(scored + snowballed)
                    scored = [score_paper(p, domains, extra_query=topic) for p in scored]
                    scored.sort(
                        key=lambda p: (p.relevance_score, p.citation_count, p.upvotes), reverse=True
                    )

            # Stage 4: Hybrid Triage
            candidates = scored[:target_n]

            # Web/News context retrieval
            news_cfg = cfg.sources.get("news", {}) or {}
            raw_news = NewsCollector(http_client).fetch_hacker_news(
                queries=queries[:2],
                min_points=10,
                lookback_days=30,
                max_items=preset["web_articles"],
            ) if (news_cfg.get("hacker_news", {}) or {}).get("enabled", True) else []
            news_items = [score_news_item(n, domains) for n in raw_news]

            checkpoint = {
                "run_id": run_id,
                "topic": topic,
                "depth": depth,
                "queries": queries,
                "sub_questions": sub_questions,
                "candidates": [c.to_dict() for c in candidates],
                "news_items": [n.to_dict() for n in news_items],
                "completed_ids": [],
            }
            if not dry_run:
                kb_store.save_checkpoint(run_id, checkpoint)

        # Stage 5: Full-Text Map Extraction with Per-Paper Checkpointing
        ft_cfg = cfg.sources.get("fulltext", {}) or {}
        reader = FullTextReader(
            http_client,
            enable_html=bool(ft_cfg.get("enable_html_reader", True)),
            enable_pdf=bool(ft_cfg.get("enable_pdf_fallback", True)),
            max_pdf_bytes=int(ft_cfg.get("max_pdf_bytes", 15_728_640)),
            max_pdf_pages=int(ft_cfg.get("max_pdf_pages", 18)),
            max_chars=int(ft_cfg.get("max_chars_per_paper", 28_000)),
        )
        completed_ids = set(checkpoint.get("completed_ids", []))
        kb_papers = kb_store.load_all_papers()  # load once, not per candidate

        for idx, paper in enumerate(candidates):
            if paper.canonical_id in completed_ids and paper.deep_notes is not None:
                continue
            # Reuse deep notes from KB if already deeply analyzed
            existing_kb = kb_papers.get(paper.canonical_id)
            if existing_kb and existing_kb.deep_notes and existing_kb.deep_notes.extracted_from != "abstract":
                paper.deep_notes = existing_kb.deep_notes
            else:
                text, source_kind = reader.read_paper(paper)
                paper.deep_notes = _extract_structured_notes(
                    paper=paper,
                    text=text,
                    source_kind=source_kind,
                    topic=topic,
                    sub_questions=sub_questions,
                    llm=llm_router,
                )

            completed_ids.add(paper.canonical_id)
            checkpoint["candidates"][idx] = paper.to_dict()
            checkpoint["completed_ids"] = sorted(completed_ids)
            if not dry_run:
                kb_store.save_checkpoint(run_id, checkpoint)

        for web_item in news_items[: preset["web_articles"]]:
            if not web_item.extracted_text and web_item.url:
                web_item.extracted_text = reader.read_web_url(web_item.url, max_chars=4000)

        # Stage 5.5: Iterative Gap-Fill Pass for 'deep' preset
        if depth == "deep" and not checkpoint.get("gap_filled"):
            gap_query = _identify_gap_query(topic, sub_questions, candidates, llm_router)
            if gap_query:
                if gap_query not in queries:
                    queries.append(gap_query)
                gap_raw: list[PaperRecord] = []
                acad_cfg = cfg.sources.get("academic", {}) or {}
                if (acad_cfg.get("arxiv", {}) or {}).get("enabled", True):
                    gap_raw.extend(ArxivClient(http_client).search(query=gap_query, max_results=6, sort_by="relevance"))
                if (acad_cfg.get("openalex", {}) or {}).get("enabled", True):
                    gap_raw.extend(OpenAlexClient(http_client).search(query=gap_query, limit=6))
                existing_ids = {p.canonical_id for p in candidates}
                gap_candidates = [
                    score_paper(p, domains, extra_query=gap_query)
                    for p in merge_papers(gap_raw)
                    if p.canonical_id not in existing_ids
                ]
                gap_candidates.sort(key=lambda p: (p.relevance_score, p.citation_count), reverse=True)
                for extra_paper in gap_candidates[:3]:
                    text, source_kind = reader.read_paper(extra_paper)
                    extra_paper.deep_notes = _extract_structured_notes(
                        paper=extra_paper,
                        text=text,
                        source_kind=source_kind,
                        topic=topic,
                        sub_questions=sub_questions,
                        llm=llm_router,
                    )
                    candidates.append(extra_paper)
                    completed_ids.add(extra_paper.canonical_id)
                checkpoint["queries"] = queries
                checkpoint["candidates"] = [c.to_dict() for c in candidates]
                checkpoint["completed_ids"] = sorted(completed_ids)
                checkpoint["gap_filled"] = True
                if not dry_run:
                    kb_store.save_checkpoint(run_id, checkpoint)

        # Stage 6: Cross-Paper Reduce Synthesis
        bib_filename = f"{date_str}-{slug}-{run_suffix}.bib"
        body_core, short_summary = _synthesize_report_body(
            topic=topic,
            depth=depth,
            queries=queries,
            sub_questions=sub_questions,
            papers=candidates,
            kb_recalled=kb_recalled,
            news_items=news_items,
            llm=llm_router,
            prompt_instructions=prompt_instructions,
            bib_filename=bib_filename,
        )

        chatgpt_prompt = (
            f"I ran a `{depth}` multi-paper deep research synthesis on: \"{topic}\".\n"
            f"Here are the top {len(candidates)} papers analyzed:\n"
            + "\n".join(
                f"[{i}] {p.title} ({p.url}) — {p.deep_notes.core_claim[:180] if p.deep_notes else p.abstract[:180]}"
                for i, p in enumerate(candidates[:8], start=1)
            )
            + "\n\nUsing the uploaded/pasted report, help me: (1) design a concrete prototype or ablation experiment, "
            "(2) stress-test the strongest claim against the limitations listed, and (3) suggest what to read next."
        )

        markdown_body = "\n".join(
            [
                body_core,
                "",
                "## Continue in ChatGPT Free",
                "Upload this `.md` file from Telegram or paste this prompt into ChatGPT Free:",
                "",
                "```text",
                chatgpt_prompt,
                "```",
                "",
                "---",
                f"*Run ID:* `{run_id}` | *LLM Telemetry:* `{json.dumps(llm_router.stats)}`",
            ]
        ).rstrip() + "\n"

        # Stage 7: Persist KB, BibTeX companion & Dispatch Notifiers
        rel_path = f"reports/deep-research/{date_str}-{slug}-{run_suffix}.md"
        bib_rel_path = f"reports/deep-research/{date_str}-{slug}-{run_suffix}.bib"
        if not dry_run:
            kb_store.upsert_papers(candidates, write_notes=True)
            kb_store.upsert_articles(news_items)
            bib_content = export_papers_bibtex(candidates)
            if bib_content:
                bib_abs = cfg.root_dir / bib_rel_path
                bib_abs.parent.mkdir(parents=True, exist_ok=True)
                bib_abs.write_text(bib_content, encoding="utf-8")

        payload = NotificationPayload(
            title=f"Deep Research ({depth}): {topic}",
            short_summary=short_summary,
            markdown_body=markdown_body,
            report_rel_path=rel_path,
            labels=["deep-research", "research-completed"],
            issue_number=issue_number,
            telegram_chat_id=telegram_chat_id,
        )
        notif.dispatch(payload, channels=notifiers, dry_run=dry_run)
        if not dry_run:
            kb_store.delete_checkpoint(run_id)
            write_github_step_summary(
                f"## {payload.title}\n\n{short_summary}\n\n"
                f"### Comparison Matrix\n\n{_build_comparison_table(candidates)}"
            )

        return ResearchReport(
            run_id=run_id,
            title=payload.title,
            topic=topic,
            depth=depth,
            created_at=date_str,
            report_path=rel_path,
            markdown_body=markdown_body,
            short_summary=short_summary,
            queries_used=queries,
            papers_analyzed=len(candidates),
            kb_recalled_count=len(kb_recalled),
            chatgpt_followup_prompt=chatgpt_prompt,
            provider_stats=llm_router.stats,
        )
    finally:
        if own_http:
            http_client.close()
        if own_llm:
            llm_router.close()
