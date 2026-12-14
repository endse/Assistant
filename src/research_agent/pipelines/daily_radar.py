"""Daily Research Papers Radar + AI News & Industry Pulse pipeline."""

from __future__ import annotations

import json
from datetime import UTC, datetime

from research_agent.config import AppConfig
from research_agent.http_client import PoliteHttpClient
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


def _extract_quick_deep_notes(
    paper: PaperRecord,
    full_text: str,
    source_kind: str,
    llm: LLMRouter,
) -> PaperDeepNotes:
    system_prompt = (
        "You are a senior AI research analyst. Extract structured notes from the paper text as JSON "
        "with keys: core_claim (string), methodology (string), datasets_benchmarks (list[str]), "
        "quantitative_results (list[str]), key_innovations (list[str]), limitations (list[str]), "
        "practical_takeaways (string), confidence ('high'|'medium'|'low')."
    )
    user_prompt = (
        f"Title: {paper.title}\nAuthors: {', '.join(paper.authors[:6])}\n"
        f"Source Depth: {source_kind}\n\nText:\n{full_text}"
    )
    try:
        parsed, _ = llm.complete_json(system_prompt, user_prompt, prefer_long_context=True)
        if isinstance(parsed, dict):
            notes = PaperDeepNotes.from_dict(parsed)
            if notes:
                notes.extracted_from = source_kind
                return notes
    except Exception:
        pass

    return PaperDeepNotes(
        core_claim=paper.abstract[:500],
        methodology="See linked paper for full methodology.",
        extracted_from=source_kind,
        confidence="low",
    )


def _render_daily_markdown(
    date_str: str,
    papers: list[PaperRecord],
    news: list[NewsItem],
    executive_summary: str,
    chatgpt_prompt: str,
    provider_stats: dict,
    domains_used: list[str],
) -> str:
    lines = [
        f"# Daily AI Research & News Radar — {date_str}",
        "",
        f"*Domains:* {', '.join(domains_used) or 'all'} | "
        f"*Papers ranked:* {len(papers)} | *News items:* {len(news)}",
        "",
        "## Executive Brief",
        executive_summary.strip(),
        "",
        "## Top Research Papers",
        "",
    ]

    if not papers:
        lines.append("*No new matching papers retrieved in this window.*")
    for idx, p in enumerate(papers, start=1):
        meta_bits = [f"Score `{p.relevance_score}`"]
        if p.published_date:
            meta_bits.append(f"Published `{p.published_date}`")
        if p.upvotes:
            meta_bits.append(f"HF Upvotes `{p.upvotes}`")
        if p.citation_count:
            meta_bits.append(f"Citations `{p.citation_count}`")
        if p.code_urls:
            meta_bits.append(f"[Code]({p.code_urls[0]})")

        lines.append(f"### {idx}. [{p.title}]({p.url})")
        lines.append(f"- **Meta:** {' | '.join(meta_bits)}")
        if p.authors:
            lines.append(f"- **Authors:** {', '.join(p.authors[:5])}{' et al.' if len(p.authors) > 5 else ''}")
        if p.deep_notes:
            lines.append(f"- **Deep Read (`{p.deep_notes.extracted_from}`):** {p.deep_notes.core_claim}")
            if p.deep_notes.key_innovations:
                lines.append(f"- **Key Innovations:** {'; '.join(p.deep_notes.key_innovations[:3])}")
            if p.deep_notes.limitations:
                lines.append(f"- **Limitations:** {'; '.join(p.deep_notes.limitations[:2])}")
        elif p.summary_blurb:
            lines.append(f"- **Summary:** {p.summary_blurb}")
        else:
            lines.append(f"- **Abstract:** {p.abstract[:420]}{'...' if len(p.abstract) > 420 else ''}")
        lines.append("")

    lines.extend(["## AI News & Industry Pulse", ""])
    if not news:
        lines.append("*No news items retrieved in this window.*")
    for item in news:
        extras = [item.source]
        if item.score:
            extras.append(f"{item.score} pts")
        if item.published_date:
            extras.append(item.published_date)
        lines.append(f"- **[{item.title}]({item.url})** ({' | '.join(extras)})")
        if item.summary:
            lines.append(f"  - {item.summary[:240]}")

    lines.extend(
        [
            "",
            "## Continue in ChatGPT Free",
            "Paste the prompt below (or upload this `.md` file from Telegram) into ChatGPT Free for interactive brainstorming:",
            "",
            "```text",
            chatgpt_prompt.strip(),
            "```",
            "",
            "---",
            f"*LLM Telemetry:* `{json.dumps(provider_stats)}`",
        ]
    )
    return "\n".join(lines).rstrip() + "\n"


def run_daily_radar(
    cfg: AppConfig,
    http: PoliteHttpClient | None = None,
    llm: LLMRouter | None = None,
    kb: KnowledgeBaseStore | None = None,
    dispatcher: NotificationDispatcher | None = None,
    domain_keys: list[str] | None = None,
    lookback_days: int | None = None,
    max_papers: int | None = None,
    max_news: int | None = None,
    deep_read_top_n: int | None = None,
    notifiers: list[str] | None = None,
    telegram_chat_id: str | None = None,
    prompt_instructions: str = "",
    dry_run: bool = False,
    no_llm: bool = False,
) -> ResearchReport:
    """Execute the daily Research Papers Radar + AI News & Industry Pulse pipeline."""
    own_http = http is None
    own_llm = llm is None
    http_client = http or PoliteHttpClient()
    llm_router = llm or LLMRouter(cfg.providers, disabled=no_llm)
    kb_store = kb or KnowledgeBaseStore(cfg.root_dir)
    notif = dispatcher or NotificationDispatcher(root_dir=cfg.root_dir)

    try:
        domains = cfg.active_domains(domain_keys)
        days = lookback_days or cfg.defaults.lookback_days
        paper_limit = max_papers or cfg.defaults.daily_paper_limit
        news_limit = max_news or cfg.defaults.daily_news_limit
        deep_n = cfg.defaults.deep_read_daily_top_n if deep_read_top_n is None else deep_read_top_n

        acad_cfg = cfg.sources.get("academic", {}) or {}
        raw_papers: list[PaperRecord] = []

        if (acad_cfg.get("huggingface_daily_papers", {}) or {}).get("enabled", True):
            hf_cfg = acad_cfg.get("huggingface_daily_papers", {}) or {}
            raw_papers.extend(
                HuggingFacePapersClient(http_client).fetch_daily(
                    limit=int(hf_cfg.get("limit", 30)),
                    min_upvotes=int(hf_cfg.get("min_upvotes", 0)),
                )
            )

        if (acad_cfg.get("arxiv", {}) or {}).get("enabled", True):
            arxiv_client = ArxivClient(http_client)
            cats = sorted({c for d in domains.values() for c in d.arxiv_categories})
            if cats:
                raw_papers.extend(
                    arxiv_client.search(
                        categories=cats,
                        max_results=int((acad_cfg.get("arxiv", {}) or {}).get("max_results_per_query", 25)),
                        days_back=days,
                    )
                )

        if (acad_cfg.get("openalex", {}) or {}).get("enabled", True):
            oa_client = OpenAlexClient(http_client)
            oa_queries = [q for d in domains.values() for q in d.openalex_queries][:4]
            for q in oa_queries:
                raw_papers.extend(
                    oa_client.search(
                        query=q,
                        limit=int((acad_cfg.get("openalex", {}) or {}).get("max_results_per_query", 10)),
                        days_back=max(days, 7),
                    )
                )

        papers = merge_papers(raw_papers)
        scored_papers = [score_paper(p, domains) for p in papers]
        scored_papers = [
            p for p in scored_papers if p.relevance_score >= cfg.defaults.min_relevance_score
        ]
        scored_papers.sort(
            key=lambda p: (p.relevance_score, p.upvotes, p.citation_count), reverse=True
        )
        top_papers = scored_papers[:paper_limit]

        # Full-text deep read for top N papers of the day
        ft_cfg = cfg.sources.get("fulltext", {}) or {}
        reader = FullTextReader(
            http_client,
            enable_html=bool(ft_cfg.get("enable_html_reader", True)),
            enable_pdf=bool(ft_cfg.get("enable_pdf_fallback", True)),
            max_pdf_bytes=int(ft_cfg.get("max_pdf_bytes", 15_728_640)),
            max_pdf_pages=int(ft_cfg.get("max_pdf_pages", 18)),
            max_chars=int(ft_cfg.get("max_chars_per_paper", 28_000)),
        )
        for p in top_papers[:deep_n]:
            text, source_kind = reader.read_paper(p)
            p.deep_notes = _extract_quick_deep_notes(p, text, source_kind, llm_router)

        # News collection
        raw_news = NewsCollector(http_client).collect_all(cfg.sources, lookback_days=days)
        scored_news = [score_news_item(item, domains) for item in raw_news]
        scored_news.sort(key=lambda n: (n.relevance_score, n.score), reverse=True)
        top_news = scored_news[:news_limit]

        # Executive brief via LLM (graceful zero-LLM fallback)
        date_str = datetime.now(UTC).strftime("%Y-%m-%d")
        executive_summary = ""
        if llm_router.has_available_provider() and (top_papers or top_news):
            paper_bullets = "\n".join(
                f"- {p.title} ({p.published_date}): {p.deep_notes.core_claim if p.deep_notes else p.abstract[:220]}"
                for p in top_papers[:8]
            )
            news_bullets = "\n".join(
                f"- {n.title} [{n.source}]: {n.summary[:160]}" for n in top_news[:8]
            )
            try:
                resp = llm_router.complete_text(
                    system_prompt=(
                        "You write crisp daily AI research & industry briefs. Highlight 3-5 key themes, "
                        "notable breakthroughs, and practical engineering takeaways in 150-250 words."
                        + (f"\nRoutine guidance: {prompt_instructions}" if prompt_instructions else "")
                    ),
                    user_prompt=f"Date: {date_str}\n\nTop Papers:\n{paper_bullets}\n\nTop News:\n{news_bullets}",
                    prefer_long_context=False,
                    max_tokens=700,
                )
                executive_summary = resp.text
            except ZeroLLMUnavailableError:
                executive_summary = ""

        if not executive_summary:
            top_titles = "; ".join(p.title for p in top_papers[:3]) or "None"
            top_news_titles = "; ".join(n.title for n in top_news[:3]) or "None"
            executive_summary = (
                f"Automated radar collected **{len(top_papers)}** high-relevance papers and "
                f"**{len(top_news)}** AI news items (extractive summary mode).\n\n"
                f"- **Top Papers:** {top_titles}\n"
                f"- **Top News:** {top_news_titles}"
            )

        chatgpt_prompt = (
            f"Here is my Daily AI Research & News Radar for {date_str}.\n"
            f"Top papers:\n"
            + "\n".join(f"- {p.title} ({p.url})" for p in top_papers[:5])
            + "\n\nTop news:\n"
            + "\n".join(f"- {n.title} ({n.url})" for n in top_news[:5])
            + "\n\nPlease: (1) identify the single highest-leverage idea to prototype this week, "
            "(2) flag any questionable benchmark claims, and (3) suggest 2 deep-research follow-up topics."
        )

        markdown_body = _render_daily_markdown(
            date_str=date_str,
            papers=top_papers,
            news=top_news,
            executive_summary=executive_summary,
            chatgpt_prompt=chatgpt_prompt,
            provider_stats=llm_router.stats,
            domains_used=list(domains.keys()),
        )

        if not dry_run:
            kb_store.upsert_papers(top_papers, write_notes=True)
            kb_store.upsert_articles(top_news)

        rel_path = f"digests/daily/{date_str}.md"
        short_summary = (
            f"{executive_summary[:1400]}\n\n"
            f"Top Papers ({len(top_papers)}):\n"
            + "\n".join(f"• {p.title} — {p.url}" for p in top_papers[:3])
        )
        payload = NotificationPayload(
            title=f"Daily AI Radar — {date_str}",
            short_summary=short_summary,
            markdown_body=markdown_body,
            report_rel_path=rel_path,
            labels=["daily-digest"],
            telegram_chat_id=telegram_chat_id,
        )
        notif.dispatch(payload, channels=notifiers, dry_run=dry_run)
        if not dry_run:
            write_github_step_summary(f"## {payload.title}\n\n{short_summary}")

        return ResearchReport(
            run_id=f"daily-{date_str}",
            title=payload.title,
            topic="Daily AI Research & News Radar",
            depth="radar",
            created_at=date_str,
            report_path=rel_path,
            markdown_body=markdown_body,
            short_summary=short_summary,
            papers_analyzed=len(top_papers),
            chatgpt_followup_prompt=chatgpt_prompt,
            provider_stats=llm_router.stats,
        )
    finally:
        if own_http:
            http_client.close()
        if own_llm:
            llm_router.close()
