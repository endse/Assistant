"""Layer 2 Zero-Extra-Account Telegram Inbox Poller (getUpdates -> execute -> reply)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import httpx

from research_agent.config import AppConfig
from research_agent.kb.store import KnowledgeBaseStore
from research_agent.models import TelegramCommand
from research_agent.notifiers.telegram import TelegramNotifier
from research_agent.pipelines.daily_radar import run_daily_radar
from research_agent.pipelines.deep_research import run_deep_research
from research_agent.pipelines.routine_runner import run_routine
from research_agent.pipelines.weekly_synthesis import run_weekly_synthesis

HELP_TEXT = (
    "Hermes Research Agent Commands:\n"
    "/research <topic> — Standard 7-stage deep research + .md report\n"
    "/deep <topic> — Heavy 14-paper deep research + citation snowball + gap-fill\n"
    "/quick <topic> — Fast 4-paper synthesis\n"
    "/hermes <task> — Run topic/question via research pipeline\n"
    "/daily — Run Daily AI Research & News Radar\n"
    "/weekly — Run Weekly Synthesis\n"
    "/routine <id> — Run a custom YAML routine\n"
    "/routines — List configured routines\n"
    "/search <query> — Search your Research Knowledge Base\n"
    "/status — Show KB stats, active LLMs, and routine status\n"
    "/help — Show this command list"
)

HEAVY_COMMANDS = {"research", "deep", "quick", "hermes", "daily", "weekly", "routine"}


def parse_telegram_command(
    update: dict[str, Any],
    allowed_user_id: str = "",
) -> TelegramCommand | None:
    """Parse and authorize an incoming Telegram update dict."""
    msg = update.get("message")  # edited messages ignored: editing must not re-trigger commands
    if not isinstance(msg, dict):
        return None
    text = str(msg.get("text") or "").strip()
    if not text:
        return None

    sender = msg.get("from") or {}
    user_id = str(sender.get("id") or "")
    chat_id = str((msg.get("chat") or {}).get("id") or "")
    if not chat_id:
        return None

    if not str(allowed_user_id).strip() or user_id != str(allowed_user_id).strip():
        return None  # fail closed: no allowed ID configured -> nobody is authorized

    update_id = int(update.get("update_id") or 0)
    if text.startswith("/"):
        parts = text.split(None, 1)
        cmd = parts[0].lstrip("/").split("@")[0].lower()
        arg = parts[1].strip() if len(parts) > 1 else ""
    else:
        cmd = "hermes"
        arg = text

    return TelegramCommand(
        update_id=update_id,
        chat_id=chat_id,
        user_id=user_id,
        command=cmd,
        argument=arg,
        raw_text=text,
    )


def _load_offset(offset_path: Path) -> int:
    if not offset_path.exists():
        return 0
    try:
        data = json.loads(offset_path.read_text(encoding="utf-8"))
        return int(data.get("offset", 0))
    except Exception:
        return 0


def _save_offset(offset_path: Path, offset: int) -> None:
    offset_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = offset_path.with_name(offset_path.name + ".tmp")
    tmp.write_text(json.dumps({"offset": offset}, indent=2), encoding="utf-8")
    tmp.replace(offset_path)


def _format_status(cfg: AppConfig, kb: KnowledgeBaseStore) -> str:
    stats = kb.stats()
    active_llms = [p.name for p in cfg.providers if p.enabled and p.resolve_api_key()]
    enabled_routines = [r.id for r in cfg.routines.values() if r.enabled]
    return (
        "Hermes Research Agent Status:\n"
        f"• KB Papers: {stats['total_papers']} ({stats['deep_analyzed_papers']} deep-analyzed)\n"
        f"• KB News/Articles: {stats['total_articles']}\n"
        f"• Active Free LLMs: {', '.join(active_llms) if active_llms else 'Zero-LLM fallback mode'}\n"
        f"• Enabled Routines: {', '.join(enabled_routines) if enabled_routines else 'none'}"
    )


def _format_routines(cfg: AppConfig) -> str:
    if not cfg.routines:
        return "No routines found under config/routines/."
    lines = ["Configured Routines:"]
    for r in cfg.routines.values():
        flag = "ON" if r.enabled else "OFF"
        lines.append(f"• {r.id} [{flag}] ({r.cadence}, mode={r.mode}) — {r.name}")
    lines.append("\nRun any with: /routine <id>")
    return "\n".join(lines)


def poll_telegram_inbox(
    cfg: AppConfig,
    bot_token: str | None = None,
    allowed_user_id: str | None = None,
    max_heavy_commands: int = 3,
    dry_run: bool = False,
    no_llm: bool = False,
    transport: httpx.BaseTransport | None = None,
) -> list[str]:
    """Poll Telegram getUpdates, execute authorized commands, and reply in Telegram."""
    token = (bot_token if bot_token is not None else os.environ.get("TELEGRAM_BOT_TOKEN", "")).strip()
    allowed = (
        allowed_user_id
        if allowed_user_id is not None
        else os.environ.get("TELEGRAM_ALLOWED_USER_ID", "")
    ).strip()
    if not token:
        return ["skipped:TELEGRAM_BOT_TOKEN_missing"]
    if not allowed:
        return ["skipped:TELEGRAM_ALLOWED_USER_ID_missing"]

    offset_path = cfg.root_dir / ".state" / "telegram_offset.json"
    offset = _load_offset(offset_path)

    with httpx.Client(timeout=30.0, transport=transport) as client:
        resp = client.get(
            f"https://api.telegram.org/bot{token}/getUpdates",
            params={"offset": offset, "limit": 20, "timeout": 0},
        )
        if resp.status_code != 200:
            return [f"error:getUpdates_{resp.status_code}"]
        payload = resp.json()
        updates = payload.get("result", []) or []

    if not updates:
        return ["no_new_updates"]

    notifier = TelegramNotifier(bot_token=token, chat_id=allowed or "0", transport=transport)
    kb = KnowledgeBaseStore(cfg.root_dir)
    results: list[str] = []
    last_processed_uid = offset - 1
    heavy_executed = 0

    for upd in updates:
        uid = int(upd.get("update_id") or 0)
        cmd = parse_telegram_command(upd, allowed_user_id=allowed)
        if cmd is None:
            last_processed_uid = max(last_processed_uid, uid)
            results.append(f"ignored:{uid}")
            continue

        if cmd.command in HEAVY_COMMANDS and heavy_executed >= max_heavy_commands:
            results.append(f"deferred:{uid}")
            break

        try:
            if cmd.command in ("help", "start"):
                if not dry_run:
                    notifier.send_text(HELP_TEXT, chat_id=cmd.chat_id)
                results.append(f"help:{uid}")
            elif cmd.command == "status":
                if not dry_run:
                    notifier.send_text(_format_status(cfg, kb), chat_id=cmd.chat_id)
                results.append(f"status:{uid}")
            elif cmd.command == "routines":
                if not dry_run:
                    notifier.send_text(_format_routines(cfg), chat_id=cmd.chat_id)
                results.append(f"routines:{uid}")
            elif cmd.command == "search":
                hits = kb.search_papers(cmd.argument, limit=5) if cmd.argument else []
                reply = (
                    f"Knowledge Base matches for '{cmd.argument}':\n"
                    + "\n".join(f"• {p.title} ({p.url})" for p in hits)
                    if hits
                    else f"No Knowledge Base matches for '{cmd.argument}'."
                )
                if not dry_run:
                    notifier.send_text(reply, chat_id=cmd.chat_id)
                results.append(f"search:{uid}")
            elif cmd.command == "daily":
                heavy_executed += 1
                run_daily_radar(
                    cfg,
                    notifiers=["repo_archive", "telegram"],
                    telegram_chat_id=cmd.chat_id,
                    dry_run=dry_run,
                    no_llm=no_llm,
                )
                results.append(f"daily:{uid}")
            elif cmd.command == "weekly":
                heavy_executed += 1
                run_weekly_synthesis(
                    cfg,
                    notifiers=["repo_archive", "telegram"],
                    telegram_chat_id=cmd.chat_id,
                    dry_run=dry_run,
                    no_llm=no_llm,
                )
                results.append(f"weekly:{uid}")
            elif cmd.command == "routine" and cmd.argument:
                heavy_executed += 1
                run_routine(
                    cfg,
                    cmd.argument,
                    telegram_chat_id=cmd.chat_id,
                    dry_run=dry_run,
                    no_llm=no_llm,
                )
                results.append(f"routine:{cmd.argument}")
            elif cmd.command in ("research", "deep", "quick", "hermes"):
                heavy_executed += 1
                topic = cmd.argument or "Latest breakthroughs in autonomous AI agents"
                depth = "deep" if cmd.command == "deep" else ("quick" if cmd.command == "quick" else "standard")
                run_deep_research(
                    cfg,
                    topic=topic,
                    depth=depth,
                    telegram_chat_id=cmd.chat_id,
                    notifiers=["repo_archive", "telegram"],
                    dry_run=dry_run,
                    no_llm=no_llm,
                )
                results.append(f"{cmd.command}:{uid}")
            else:
                if not dry_run:
                    notifier.send_text(f"Unknown command '/{cmd.command}'.\n\n{HELP_TEXT}", chat_id=cmd.chat_id)
                results.append(f"unknown:{cmd.command}")
        except Exception as exc:
            if not dry_run:
                try:
                    notifier.send_text(f"Command '/{cmd.command}' failed: {exc}", chat_id=cmd.chat_id)
                except Exception:
                    pass
            results.append(f"error:{cmd.command}:{exc}")

        last_processed_uid = max(last_processed_uid, uid)
        if not dry_run and last_processed_uid >= offset:
            _save_offset(offset_path, last_processed_uid + 1)  # per-update: a crash must not replay finished commands

    return results
