"""YAML-driven custom routine runner (by routine ID or cadence)."""

from __future__ import annotations

from research_agent.config import AppConfig
from research_agent.models import ResearchReport, RoutineConfig
from research_agent.pipelines.daily_radar import run_daily_radar
from research_agent.pipelines.deep_research import run_deep_research
from research_agent.pipelines.weekly_synthesis import run_weekly_synthesis


def execute_routine(
    cfg: AppConfig,
    routine: RoutineConfig,
    telegram_chat_id: str | None = None,
    dry_run: bool = False,
    no_llm: bool = False,
) -> ResearchReport:
    """Execute a single RoutineConfig object."""
    if routine.mode == "weekly":
        return run_weekly_synthesis(
            cfg,
            days=routine.lookback_days,
            max_papers=routine.max_papers,
            max_news=routine.max_news,
            notifiers=routine.notifiers,
            telegram_chat_id=telegram_chat_id,
            prompt_instructions=routine.prompt_instructions,
            dry_run=dry_run,
            no_llm=no_llm,
        )
    if routine.mode == "deep_research":
        topic = routine.topic or routine.name
        return run_deep_research(
            cfg,
            topic=topic,
            depth=routine.depth,
            max_papers=routine.max_papers,
            domain_keys=routine.domains or None,
            telegram_chat_id=telegram_chat_id,
            prompt_instructions=routine.prompt_instructions,
            notifiers=routine.notifiers,
            dry_run=dry_run,
            no_llm=no_llm,
        )
    return run_daily_radar(
        cfg,
        domain_keys=routine.domains or None,
        lookback_days=routine.lookback_days,
        max_papers=routine.max_papers,
        max_news=routine.max_news,
        deep_read_top_n=routine.deep_read_top_n,
        notifiers=routine.notifiers,
        telegram_chat_id=telegram_chat_id,
        prompt_instructions=routine.prompt_instructions,
        dry_run=dry_run,
        no_llm=no_llm,
    )


def run_routine(
    cfg: AppConfig,
    routine_id: str,
    telegram_chat_id: str | None = None,
    dry_run: bool = False,
    no_llm: bool = False,
) -> ResearchReport:
    """Run a specific routine from config/routines/*.yaml by ID."""
    routine = cfg.routines.get(routine_id)
    if not routine:
        available = ", ".join(sorted(cfg.routines.keys())) or "none"
        raise KeyError(f"Routine '{routine_id}' not found. Available: {available}")
    return execute_routine(
        cfg,
        routine,
        telegram_chat_id=telegram_chat_id,
        dry_run=dry_run,
        no_llm=no_llm,
    )


def run_cadence(
    cfg: AppConfig,
    cadence: str,
    dry_run: bool = False,
    no_llm: bool = False,
) -> list[ResearchReport]:
    """Run all enabled routines matching the requested cadence ('daily' | 'weekly')."""
    reports: list[ResearchReport] = []
    for routine in cfg.routines.values():
        if routine.enabled and routine.cadence == cadence:
            reports.append(execute_routine(cfg, routine, dry_run=dry_run, no_llm=no_llm))
    return reports
