"""Register or inspect Telegram Bot webhook for the 24/7 Cloudflare Worker bridge."""

from __future__ import annotations

import argparse
import os
import sys

import httpx


def main() -> int:
    parser = argparse.ArgumentParser(description="Configure Telegram Bot webhook.")
    parser.add_argument("--webhook-url", default="", help="HTTPS URL of deployed Cloudflare Worker.")
    parser.add_argument("--delete", action="store_true", help="Delete existing webhook (for Layer 2 poller mode).")
    parser.add_argument("--info", action="store_true", help="Print current getWebhookInfo.")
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
            return 0 if resp.status_code == 200 else 1

        if not args.webhook_url:
            print("Error: Provide --webhook-url, --delete, or --info.", file=sys.stderr)
            return 1

        payload: dict[str, object] = {
            "url": args.webhook_url,
            "allowed_updates": ["message", "edited_message"],
        }
        secret = os.environ.get("TELEGRAM_WEBHOOK_SECRET", "").strip()
        if secret:
            payload["secret_token"] = secret
        resp = client.post(f"{base}/setWebhook", json=payload)
        print(resp.text)
        return 0 if resp.status_code == 200 else 1


if __name__ == "__main__":
    raise SystemExit(main())
