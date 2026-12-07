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
    "/deep <topic> — Heavy 14-paper deep research + citation snowball\n"
    "/quick <topic> — Fast 4-paper synthesis\n"
    "/hermes <task> — Run topic/question via research pipeline\n"
    "/daily — Run Daily AI Research & News Radar\n"
    "/weekly — Run Weekly Synthesis\n"
    "/routine <id> — Run a custom YAML routine\n"
    "/search <query> — Search your Research Knowledge Base\n"
    "/help — Show this command list"
)


def parse_telegram_command(
    update: dict[str, Any],
    allowed_user_id: str = "",
) -> TelegramCommand | None:
    """Parse and authorize an incoming Telegram update dict."""
    msg = update.get("message") or update.get("edited_message")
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

    if allowed_user_id and user_id != str(allowed_user_id).strip():
        return None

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
    offset_path.write_text(json.dumps({"offset": offset}, indent=2), encoding="utf-8")


def poll_telegram_inbox(
    cfg: AppConfig,
    bot_token: str | None = None,
    allowed_user_id: str | None = None,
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
    max_update_id = offset - 1

    for upd in updates:
        uid = int(upd.get("update_id") or 0)
        if uid > max_update_id:
            max_update_id = uid
        cmd = parse_telegram_command(upd, allowed_user_id=allowed)
        if cmd is None:
            results.append(f"ignored:{uid}")
            continue

        try:
            if cmd.command in ("help", "start"):
                if not dry_run:
                    notifier.send_text(HELP_TEXT, chat_id=cmd.chat_id)
                results.append(f"help:{uid}")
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
                run_daily_radar(cfg, notifiers=["repo_archive", "telegram"], dry_run=dry_run, no_llm=no_llm)
                results.append(f"daily:{uid}")
            elif cmd.command == "weekly":
                run_weekly_synthesis(cfg, notifiers=["repo_archive", "telegram"], dry_run=dry_run, no_llm=no_llm)
                results.append(f"weekly:{uid}")
            elif cmd.command == "routine" and cmd.argument:
                run_routine(cfg, cmd.argument, dry_run=dry_run, no_llm=no_llm)
                results.append(f"routine:{cmd.argument}")
            elif cmd.command in ("research", "deep", "quick", "hermes"):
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

    if not dry_run and max_update_id >= offset:
        _save_offset(offset_path, max_update_id + 1)
    return results
