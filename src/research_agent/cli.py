"""Command-line interface for the Hermes Heavy Research & AI News Automation Agent."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import httpx

from research_agent.config import AppConfig, load_config
from research_agent.kb.export import export_kb
from research_agent.kb.store import KnowledgeBaseStore
from research_agent.llm.router import LLMRouter
from research_agent.notifiers.email_notifier import EmailNotifier
from research_agent.notifiers.github_issue import GitHubIssueNotifier
from research_agent.notifiers.telegram import TelegramNotifier
from research_agent.notifiers.webhooks import DiscordNotifier, SlackNotifier
from research_agent.pipelines.daily_radar import run_daily_radar
from research_agent.pipelines.deep_research import run_deep_research
from research_agent.pipelines.routine_runner import run_cadence, run_routine
from research_agent.pipelines.telegram_inbox import poll_telegram_inbox
from research_agent.pipelines.weekly_synthesis import run_weekly_synthesis


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="research-agent",
        description="Hermes-powered Heavy Research & AI News Automation Agent.",
    )
    parser.add_argument(
        "--root",
        default=".",
        help="Repository root directory containing config/ and knowledge_base/.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # daily
    p_daily = sub.add_parser("daily", help="Run Daily Research Papers Radar + AI News Pulse.")
    p_daily.add_argument("--routine", default="", help="Optional routine ID from config/routines/.")
    p_daily.add_argument("--dry-run", action="store_true", help="Do not write files or send notifications.")
    p_daily.add_argument("--no-llm", action="store_true", help="Force zero-LLM extractive mode.")

    # weekly
    p_weekly = sub.add_parser("weekly", help="Run Weekly Synthesis Digest from the Knowledge Base.")
    p_weekly.add_argument("--days", type=int, default=7, help="Lookback window in days.")
    p_weekly.add_argument("--dry-run", action="store_true")
    p_weekly.add_argument("--no-llm", action="store_true")

    # deep-research
    p_deep = sub.add_parser("deep-research", help="Run the 7-stage Heavy Deep-Research Engine.")
    p_deep.add_argument("--topic", required=True, help="Research topic or question.")
    p_deep.add_argument("--depth", choices=["quick", "standard", "deep"], default="standard")
    p_deep.add_argument("--max-papers", type=int, default=None)
    p_deep.add_argument("--domains", nargs="*", default=None, help="Optional domain keys from config/topics.yaml.")
    p_deep.add_argument("--issue-number", type=int, default=None, help="Triggering GitHub issue number.")
    p_deep.add_argument("--telegram-chat-id", default=None, help="Optional Telegram chat ID reply target.")
    p_deep.add_argument("--resume", default=None, help="Checkpoint run_id to resume.")
    p_deep.add_argument("--dry-run", action="store_true")
    p_deep.add_argument("--no-llm", action="store_true")

    # run-routine
    p_routine = sub.add_parser("run-routine", help="Run a custom YAML routine by ID.")
    p_routine.add_argument("routine_id", help="Routine id defined in config/routines/*.yaml.")
    p_routine.add_argument("--dry-run", action="store_true")
    p_routine.add_argument("--no-llm", action="store_true")

    # run-cadence
    p_cad = sub.add_parser("run-cadence", help="Run all enabled routines matching a cadence.")
    p_cad.add_argument("cadence", choices=["daily", "weekly", "manual"])
    p_cad.add_argument("--dry-run", action="store_true")
    p_cad.add_argument("--no-llm", action="store_true")

    # telegram-poll
    p_tg_poll = sub.add_parser("telegram-poll", help="Poll Telegram getUpdates and execute queued commands.")
    p_tg_poll.add_argument("--dry-run", action="store_true")
    p_tg_poll.add_argument("--no-llm", action="store_true")

    # telegram-send
    p_tg_send = sub.add_parser("telegram-send", help="Send a text message and optional file to Telegram.")
    p_tg_send.add_argument("--text", required=True, help="Message body or summary.")
    p_tg_send.add_argument("--file", default="", help="Optional Markdown/text file path to attach.")
    p_tg_send.add_argument("--chat-id", default=None, help="Optional chat_id override.")

    # kb
    p_kb = sub.add_parser("kb", help="Query or inspect the persistent Research Knowledge Base.")
    kb_sub = p_kb.add_subparsers(dest="kb_cmd", required=True)
    p_kb_search = kb_sub.add_parser("search", help="BM25 FTS5 search over saved papers.")
    p_kb_search.add_argument("query", help="Search keywords.")
    p_kb_search.add_argument("--limit", type=int, default=10)
    kb_sub.add_parser("stats", help="Show Knowledge Base statistics.")
    p_kb_export = kb_sub.add_parser("export", help="Export Knowledge Base papers to BibTeX, Markdown, or JSON.")
    p_kb_export.add_argument("--format", choices=["bibtex", "markdown", "json"], default="bibtex")
    p_kb_export.add_argument("--limit", type=int, default=None)
    p_kb_export.add_argument("--out", default="", help="Optional output file path (prints to stdout if omitted).")

    # doctor
    p_doctor = sub.add_parser("doctor", help="Validate YAML configs and check active providers/notifiers.")
    p_doctor.add_argument("--live", action="store_true", help="Probe configured LLM, Telegram, and GitHub APIs live.")
    return parser


def _run_doctor(cfg: AppConfig, live: bool = False) -> int:
    print(f"Workspace root: {cfg.root_dir}")
    print(f"Domains loaded: {len(cfg.domains)} ({sum(1 for d in cfg.domains.values() if d.enabled)} enabled)")
    print(f"Routines loaded: {len(cfg.routines)} ({sum(1 for r in cfg.routines.values() if r.enabled)} enabled)")
    for r in cfg.routines.values():
        print(f"  - {r.id}: cadence={r.cadence}, mode={r.mode}, enabled={r.enabled}")

    print("\nFree LLM Providers:")
    active_llms = 0
    for p in cfg.providers:
        has_key = bool(p.resolve_api_key())
        if has_key and p.enabled:
            active_llms += 1
        status = "ACTIVE" if (has_key and p.enabled) else ("DISABLED" if not p.enabled else f"NO_KEY ({p.api_key_env})")
        print(f"  - {p.name}: {status} | models={p.resolve_models()} | max_input_chars={p.max_input_chars}")
    if active_llms == 0:
        print("  ! Note: No LLM keys set locally; agent will run in Zero-LLM Extractive Fallback mode.")

    print("\nAcademic Boost Keys (Optional):")
    print(f"  - OPENALEX_API_KEY: {'SET' if os.environ.get('OPENALEX_API_KEY') else 'NOT_SET (uses $0.10/day unauth tier)'}")
    print(f"  - SEMANTIC_SCHOLAR_API_KEY: {'SET' if os.environ.get('SEMANTIC_SCHOLAR_API_KEY') else 'NOT_SET (uses shared pool)'}")

    print("\nNotifiers:")
    print("  - repo_archive: ACTIVE (always enabled)")
    print(f"  - github_issue: {'ACTIVE' if GitHubIssueNotifier().is_configured() else 'INACTIVE (auto-active in GitHub Actions)'}")
    print(f"  - telegram: {'ACTIVE' if TelegramNotifier().is_configured() else 'INACTIVE (set TELEGRAM_BOT_TOKEN & TELEGRAM_CHAT_ID)'}")
    print(f"  - discord: {'ACTIVE' if DiscordNotifier().is_configured() else 'INACTIVE'}")
    print(f"  - slack: {'ACTIVE' if SlackNotifier().is_configured() else 'INACTIVE'}")
    print(f"  - email: {'ACTIVE' if EmailNotifier().is_configured() else 'INACTIVE'}")

    kb_stats = KnowledgeBaseStore(cfg.root_dir).stats()
    print(f"\nKnowledge Base: {kb_stats}")

    if live:
        print("\nLive API Probes:")
        with LLMRouter(cfg.providers) as router:
            for name, probe_status in router.probe_providers().items():
                print(f"  - LLM/{name}: {probe_status}")

        tg = TelegramNotifier()
        if tg.bot_token:
            try:
                with httpx.Client(timeout=15.0) as client:
                    resp = client.get(f"https://api.telegram.org/bot{tg.bot_token}/getMe")
                    ok = resp.status_code == 200 and resp.json().get("ok")
                    uname = (resp.json().get("result") or {}).get("username", "") if ok else ""
                    print(f"  - Telegram getMe: {'OK (@' + uname + ')' if ok else f'FAIL (HTTP {resp.status_code})'}")
            except Exception as exc:
                print(f"  - Telegram getMe: ERROR ({exc})")
        else:
            print("  - Telegram getMe: SKIPPED (TELEGRAM_BOT_TOKEN not set)")

        gh_tok = os.environ.get("GITHUB_TOKEN", "").strip()
        gh_repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
        if gh_tok:
            try:
                target = f"https://api.github.com/repos/{gh_repo}" if gh_repo else "https://api.github.com/user"
                with httpx.Client(timeout=15.0) as client:
                    resp = client.get(
                        target,
                        headers={"Authorization": f"Bearer {gh_tok}", "Accept": "application/vnd.github+json"},
                    )
                    print(f"  - GitHub API: {'OK' if resp.status_code == 200 else f'FAIL (HTTP {resp.status_code})'}")
            except Exception as exc:
                print(f"  - GitHub API: ERROR ({exc})")
        else:
            print("  - GitHub API: SKIPPED (GITHUB_TOKEN not set)")

    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    cfg = load_config(Path(args.root))

    if args.command == "doctor":
        return _run_doctor(cfg, live=args.live)

    if args.command == "daily":
        if args.routine:
            report = run_routine(cfg, args.routine, dry_run=args.dry_run, no_llm=args.no_llm)
        else:
            report = run_daily_radar(cfg, dry_run=args.dry_run, no_llm=args.no_llm)
        print(f"Completed: {report.title} -> {report.report_path} ({report.papers_analyzed} papers)")
        return 0

    if args.command == "weekly":
        report = run_weekly_synthesis(
            cfg, days=args.days, dry_run=args.dry_run, no_llm=args.no_llm
        )
        print(f"Completed: {report.title} -> {report.report_path}")
        return 0

    if args.command == "deep-research":
        report = run_deep_research(
            cfg,
            topic=args.topic,
            depth=args.depth,
            max_papers=args.max_papers,
            domain_keys=args.domains,
            issue_number=args.issue_number,
            telegram_chat_id=args.telegram_chat_id,
            resume_run_id=args.resume,
            dry_run=args.dry_run,
            no_llm=args.no_llm,
        )
        print(
            f"Completed: {report.title} -> {report.report_path} "
            f"(papers={report.papers_analyzed}, kb_recalled={report.kb_recalled_count})"
        )
        return 0

    if args.command == "run-routine":
        report = run_routine(cfg, args.routine_id, dry_run=args.dry_run, no_llm=args.no_llm)
        print(f"Completed routine '{args.routine_id}' -> {report.report_path}")
        return 0

    if args.command == "run-cadence":
        reports = run_cadence(cfg, args.cadence, dry_run=args.dry_run, no_llm=args.no_llm)
        print(f"Executed {len(reports)} routine(s) for cadence '{args.cadence}'.")
        return 0

    if args.command == "telegram-poll":
        outcomes = poll_telegram_inbox(cfg, dry_run=args.dry_run, no_llm=args.no_llm)
        print("Telegram poll results:", ", ".join(outcomes))
        return 0

    if args.command == "telegram-send":
        tg = TelegramNotifier()
        if not tg.bot_token or not (args.chat_id or tg.chat_id):
            print("Telegram not configured (TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID missing).", file=sys.stderr)
            return 1
        tg.send_text(args.text, chat_id=args.chat_id)
        if args.file:
            tg.send_document(Path(args.file), caption=args.text[:180], chat_id=args.chat_id)
        print("Telegram message delivered.")
        return 0

    if args.command == "kb":
        kb = KnowledgeBaseStore(cfg.root_dir)
        if args.kb_cmd == "stats":
            print(kb.stats())
            return 0
        if args.kb_cmd == "search":
            hits = kb.search_papers(args.query, limit=args.limit)
            if not hits:
                print("No matching papers in Knowledge Base.")
            for idx, p in enumerate(hits, start=1):
                print(f"[{idx}] {p.title} ({p.canonical_id}) — {p.url}")
            return 0
        if args.kb_cmd == "export":
            exported = export_kb(kb, fmt=args.format, limit=args.limit)
            if args.out:
                out_path = Path(args.out)
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_text(exported, encoding="utf-8")
                print(f"Exported Knowledge Base ({args.format}) -> {out_path}")
            else:
                print(exported, end="")
            return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
