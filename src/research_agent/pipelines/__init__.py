"""Research pipelines, heavy research engine, custom routine runner, and Telegram poller."""

from research_agent.pipelines.daily_radar import run_daily_radar
from research_agent.pipelines.deep_research import run_deep_research
from research_agent.pipelines.routine_runner import run_cadence, run_routine
from research_agent.pipelines.telegram_inbox import parse_telegram_command, poll_telegram_inbox
from research_agent.pipelines.weekly_synthesis import run_weekly_synthesis

__all__ = [
    "parse_telegram_command",
    "poll_telegram_inbox",
    "run_cadence",
    "run_daily_radar",
    "run_deep_research",
    "run_routine",
    "run_weekly_synthesis",
]
