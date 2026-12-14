# Cloudflare Worker 24/7 Telegram Bridge ($0/Month)

Cloudflare Workers Free Plan gives **100,000 requests/day** at \$0/month, making your Telegram bot instantly reachable 24/7 from your phone without renting a VPS.

## Deploy Steps
1. Sign up for a free Cloudflare account.
2. From this directory:
   ```bash
   npx wrangler login
   npx wrangler deploy
   ```
3. Add the 5 Worker secrets:
   ```bash
   npx wrangler secret put TELEGRAM_BOT_TOKEN
   npx wrangler secret put TELEGRAM_ALLOWED_USER_ID
   npx wrangler secret put TELEGRAM_WEBHOOK_SECRET   # any random secret string
   npx wrangler secret put GITHUB_TOKEN              # fine-grained PAT with Actions: Read & Write
   npx wrangler secret put GITHUB_REPO               # e.g. yourname/research-agent
   ```
4. Register the webhook and native Telegram `/` command autocomplete menu using the helper script from the repo root:
   ```bash
   python scripts/setup_telegram_webhook.py --webhook-url https://<your-worker>.workers.dev
   ```
5. Message your bot on Telegram: `/research multi-agent memory architectures`, `/hermes find today's top inference papers`, `/search RAG`, `/status`, or `/routines`.
