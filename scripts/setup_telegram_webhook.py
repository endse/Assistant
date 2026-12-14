"""Register Telegram Bot webhook and sync native /commands autocomplete menu."""

from __future__ import annotations

import argparse
import os
import sys

import httpx

BOT_COMMANDS: list[dict[str, str]] = [
    {"command": "research", "description": "Run 7-stage standard deep research on a topic"},
    {"command": "deep", "description": "Run exhaustive 14-paper deep research + gap-fill"},
    {"command": "quick", "description": "Run fast 4-paper research synthesis"},
    {"command": "hermes", "description": "Run autonomous Hermes Agent on a prompt"},
    {"command": "daily", "description": "Trigger Daily AI Research & News Radar"},
    {"command": "weekly", "description": "Trigger Weekly Research Synthesis"},
    {"command": "routine", "description": "Run a custom YAML routine by ID"},
    {"command": "routines", "description": "List available custom routines"},
    {"command": "search", "description": "Search your persistent Knowledge Base"},
    {"command": "status", "description": "Check agent or recent GitHub Actions status"},
    {"command": "help", "description": "Show all available commands"},
]


def sync_bot_commands(client: httpx.Client, base_url: str) -> httpx.Response:
    """Register BOT_COMMANDS with Telegram BotFather menu via setMyCommands."""
    return client.post(f"{base_url}/setMyCommands", json={"commands": BOT_COMMANDS})


def main() -> int:
    parser = argparse.ArgumentParser(description="Configure Telegram Bot webhook and command menu.")
    parser.add_argument("--webhook-url", default="", help="HTTPS URL of deployed Cloudflare Worker.")
    parser.add_argument("--delete", action="store_true", help="Delete existing webhook (for Layer 2 poller mode).")
    parser.add_argument("--info", action="store_true", help="Print current getWebhookInfo.")
    parser.add_argument("--sync-commands", action="store_true", help="Register native Telegram /commands menu.")
    args = parser.parse_args()

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        print("Error: TELEGRAM_BOT_TOKEN environment variable is required.", file=sys.stderr)
        return 1

    base = f"https://api.telegram.org/bot{token}"
    with httpx.Client(timeout=20.0) as client:
        if args.info:
            resp = client.get(f"{base}/getWebhookInfo")
            print(resp.text)
            return 0 if resp.status_code == 200 else 1

        if args.delete:
            resp = client.post(f"{base}/deleteWebhook", json={"drop_pending_updates": False})
            print(resp.text)
            if args.sync_commands:
                cmd_resp = sync_bot_commands(client, base)
                print("setMyCommands:", cmd_resp.text)
            return 0 if resp.status_code == 200 else 1

        if args.sync_commands and not args.webhook_url:
            cmd_resp = sync_bot_commands(client, base)
            print("setMyCommands:", cmd_resp.text)
            return 0 if cmd_resp.status_code == 200 else 1

        if not args.webhook_url:
            print("Error: Provide --webhook-url, --sync-commands, --delete, or --info.", file=sys.stderr)
            return 1

        payload: dict[str, object] = {
            "url": args.webhook_url,
            "allowed_updates": ["message", "edited_message"],
        }
        secret = os.environ.get("TELEGRAM_WEBHOOK_SECRET", "").strip()
        if secret:
            payload["secret_token"] = secret
        resp = client.post(f"{base}/setWebhook", json=payload)
        print("setWebhook:", resp.text)
        cmd_resp = sync_bot_commands(client, base)
        print("setMyCommands:", cmd_resp.text)
        return 0 if resp.status_code == 200 and cmd_resp.status_code == 200 else 1


if __name__ == "__main__":
    raise SystemExit(main())
