"""Weekly Research Synthesis pipeline rolling up Knowledge Base entries."""

from __future__ import annotations

import json
from datetime import UTC, datetime

from research_agent.config import AppConfig
from research_agent.kb.store import KnowledgeBaseStore
from research_agent.llm.router import LLMRouter, ZeroLLMUnavailableError
from research_agent.models import ResearchReport
from research_agent.notifiers.base import NotificationPayload, write_github_step_summary
from research_agent.notifiers.dispatcher import NotificationDispatcher


def run_weekly_synthesis(
    cfg: AppConfig,
    days: int = 7,
    max_papers: int = 30,
    max_news: int = 25,
    notifiers: list[str] | None = None,
    telegram_chat_id: str | None = None,
    prompt_instructions: str = "",
    llm: LLMRouter | None = None,
    kb: KnowledgeBaseStore | None = None,
    dispatcher: NotificationDispatcher | None = None,
    dry_run: bool = False,
    no_llm: bool = False,
) -> ResearchReport:
    """Synthesize the last N days of Knowledge Base papers and AI news into a weekly report."""
    own_llm = llm is None
    llm_router = llm or LLMRouter(cfg.providers, disabled=no_llm)
    kb_store = kb or KnowledgeBaseStore(cfg.root_dir)
    notif = dispatcher or NotificationDispatcher(root_dir=cfg.root_dir)

    try:
        papers = kb_store.get_recent_papers(days=days)[:max_papers]
        articles = kb_store.get_recent_articles(days=days)[:max_news]
        now = datetime.now(UTC)
        iso_year, iso_week, _ = now.isocalendar()
        week_id = f"{iso_year}-W{iso_week:02d}"

        synthesis_text = ""
        if llm_router.has_available_provider() and (papers or articles):
            paper_lines = "\n".join(
                f"[{i}] {p.title} (score={p.relevance_score}, cites={p.citation_count}, upvotes={p.upvotes}): "
                f"{p.deep_notes.core_claim if p.deep_notes else p.abstract[:220]}"
                for i, p in enumerate(papers[:20], start=1)
            )
            news_lines = "\n".join(
                f"- {a.title} ({a.source}): {a.summary[:160]}" for a in articles[:15]
            )
            try:
                resp = llm_router.complete_text(
                    system_prompt=(
                        "You are authoring a Weekly AI & Science Research Synthesis. "
                        "Cluster the week's work into 3-5 major trajectories, highlight concrete breakthroughs "
                        "with [n] paper citations, flag emerging open-source tooling, and list 3 strategic bets "
                        "or deep-research questions for next week."
                        + (f"\nGuidance: {prompt_instructions}" if prompt_instructions else "")
                    ),
                    user_prompt=f"Week: {week_id} (last {days} days)\n\nPapers:\n{paper_lines}\n\nNews:\n{news_lines}",
                    prefer_long_context=True,
                    max_tokens=2400,
                )
                synthesis_text = resp.text
            except ZeroLLMUnavailableError:
                synthesis_text = ""

        if not synthesis_text:
            synthesis_text = "\n".join(
                [
                    "## Weekly Overview (Extractive Mode)",
                    f"Collected **{len(papers)}** papers and **{len(articles)}** articles over the last **{days}** days.",
                    "",
                    "### Top Papers This Week",
                    *([f"- [{p.title}]({p.url}) (score `{p.relevance_score}`)" for p in papers[:12]] or ["- *No papers recorded yet.*"]),
                    "",
                    "### Top AI News This Week",
                    *([f"- [{a.title}]({a.url}) ({a.source})" for a in articles[:12]] or ["- *No news recorded yet.*"]),
                ]
            )

        chatgpt_prompt = (
            f"Review my Weekly AI Research Synthesis ({week_id}) covering {len(papers)} papers and "
            f"{len(articles)} news stories. Help me prioritize 2 topics for a deep-research run next week "
            "and identify what skills/tools are worth adopting immediately."
        )

        markdown_body = "\n".join(
            [
                f"# Weekly AI & Science Research Synthesis — {week_id}",
                "",
                f"- **Window:** Last {days} days | **Papers:** {len(papers)} | **News:** {len(articles)}",
                "",
                synthesis_text.strip(),
                "",
                "## Continue in ChatGPT Free",
                "```text",
                chatgpt_prompt,
                "```",
                "",
                "---",
                f"*LLM Telemetry:* `{json.dumps(llm_router.stats)}`",
            ]
        ).rstrip() + "\n"

        rel_path = f"digests/weekly/{week_id}.md"
        payload = NotificationPayload(
            title=f"Weekly AI Research Synthesis — {week_id}",
            short_summary=synthesis_text[:1400],
            markdown_body=markdown_body,
            report_rel_path=rel_path,
            labels=["weekly-synthesis"],
            telegram_chat_id=telegram_chat_id,
        )
        notif.dispatch(payload, channels=notifiers, dry_run=dry_run)
        if not dry_run:
            write_github_step_summary(f"## {payload.title}\n\n{payload.short_summary}")

        return ResearchReport(
            run_id=f"weekly-{week_id}",
            title=payload.title,
            topic=f"Weekly Synthesis {week_id}",
            depth="weekly",
            created_at=now.strftime("%Y-%m-%d"),
            report_path=rel_path,
            markdown_body=markdown_body,
            short_summary=payload.short_summary,
            papers_analyzed=len(papers),
            chatgpt_followup_prompt=chatgpt_prompt,
            provider_stats=llm_router.stats,
        )
    finally:
        if own_llm:
            llm_router.close()
