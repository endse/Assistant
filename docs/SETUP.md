# Complete Setup Guide ($0/Month Stack)

This guide walks you through deploying the **Hermes-Powered Heavy Research & AI News Automation Agent** on GitHub Actions, connecting free LLM APIs, and making the agent reachable 24/7 from Telegram.

---

## 1. Push to GitHub

1. Create a new repository on GitHub (**public** repositories get unlimited free GitHub Actions minutes; **private** repositories get 2,000 free minutes/month).
2. Push this project to `main`:
   ```bash
   git init
   git add .
   git commit -m "Initialize Hermes Heavy Research Automation Agent"
   git branch -M main
   git remote add origin https://github.com/<YOUR_USER>/<YOUR_REPO>.git
   git push -u origin main
   ```
3. Under **Settings → Actions → General → Workflow permissions**, ensure **Read and write permissions** is enabled so workflows can commit digests, reports, and Knowledge Base updates.

---

## 2. Quick Setup Wizard (Recommended)

Configure `.env`, auto-detect your Telegram User/Chat ID (without needing `@userinfobot`), and push all secrets straight to GitHub Actions in one flow:

```bash
python scripts/setup_wizard.py
# Or auto-detect Telegram ID after messaging your bot once:
python scripts/setup_wizard.py --detect-telegram-id
# Sync all non-empty keys from .env to GitHub Secrets (requires GitHub CLI `gh`):
python scripts/setup_wizard.py --sync-gh-secrets
```

Check live API & secret health anytime with:
```bash
research-agent doctor --live
```

---

## 3. Get Free Cloud LLM API Keys (No Credit Card Required)

The LLM Router tries providers in order and automatically fails over on HTTP `429` or quota exhaustion. Setting **at least 2 keys** makes heavy research virtually unbreakable:

| Provider | Where to Get Free Key | GitHub Secret Name | Why It's Used |
|---|---|---|---|
| **Google Gemini AI Studio** | [aistudio.google.com](https://aistudio.google.com/apikey) | `GEMINI_API_KEY` | Large context window; primary for full-paper reading & synthesis |
| **Groq** | [console.groq.com](https://console.groq.com/keys) | `GROQ_API_KEY` | Ultra-fast triage & chunked extraction (auto-capped for 8k TPM limit) |
| **OpenRouter** | [openrouter.ai/keys](https://openrouter.ai/keys) | `OPENROUTER_API_KEY` | Auto-routes via `openrouter/free` across free open-weight models |

Add these under **GitHub Repo → Settings → Secrets and variables → Actions → New repository secret**.

### Optional Free Academic API Keys (Recommended for Heavy Research)
- `OPENALEX_API_KEY` (free at [openalex.org](https://openalex.org)): raises your daily OpenAlex budget 10× (\$0.10 → \$1.00/day) and speed to 30 RPS.
- `SEMANTIC_SCHOLAR_API_KEY` (free at [semanticscholar.org/product/api](https://www.semanticscholar.org/product/api)): gives a dedicated RPS quota for 1-hop citation-graph snowballing.

---

## 3. Set Up Telegram Delivery & 24/7 Reachability

### Step 3A: Create Your Telegram Bot
1. Open Telegram and message **`@BotFather`** → send `/newbot` → copy the bot token (`TELEGRAM_BOT_TOKEN`).
2. Message **`@userinfobot`** (or message your new bot and check `getUpdates`) to get your numeric User ID (`TELEGRAM_USER_ID` / `TELEGRAM_CHAT_ID`).
3. Add these 3 secrets to GitHub Repository Secrets:
   - `TELEGRAM_BOT_TOKEN`
   - `TELEGRAM_CHAT_ID` (your user ID for DMs, or group chat ID)
   - `TELEGRAM_ALLOWED_USER_ID` (your numeric Telegram user ID — locks commands so only **you** can trigger runs)

Every digest and deep-research run will now automatically deliver both an **executive summary** and the **full `.md` report document** directly to your Telegram chat!

### Step 3B: Make the Agent 24/7 Two-Way Reachable (Choose Your Layer)

#### Option 1 (Recommended — Instant 24/7, \$0/mo): Cloudflare Worker Bridge
1. Install Node.js & Wrangler, or deploy from [bridges/cloudflare-worker/](../bridges/cloudflare-worker/README.md).
2. Set Worker secrets (`TELEGRAM_BOT_TOKEN`, `TELEGRAM_ALLOWED_USER_ID`, `TELEGRAM_WEBHOOK_SECRET`, `GITHUB_TOKEN`, `GITHUB_REPO`).
3. Run `python scripts/setup_telegram_webhook.py --webhook-url https://<your-worker>.workers.dev` to register both the webhook and the native Telegram `/` command menu.
4. Send `/research test-time compute`, `/hermes find new multi-agent papers`, `/search RAG`, `/status`, `/routines`, or `/daily` in Telegram! (`/search`, `/status`, and `/routines` respond in `<500ms` directly from the Cloudflare Worker; heavy runs dispatch GitHub Actions and deliver the `.md` report back to Telegram.)

#### Option 2 (Zero Extra Accounts): GitHub Actions Telegram Inbox Poller
- Already included in `.github/workflows/telegram-inbox.yml`!
- Simply add `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, and `TELEGRAM_ALLOWED_USER_ID` in GitHub Secrets.
- Every 30 minutes (configurable in `.github/workflows/telegram-inbox.yml`), GitHub Actions reads queued commands from your Telegram bot, executes them, and replies in Telegram.
- Note: Do **not** enable both Option 1 webhook and Option 2 poller on the exact same bot token simultaneously, as Telegram disallows `getUpdates` while a webhook is active.

#### Option 3 (Real-Time Interactive Chat + Voice Memos): Nous Hermes Gateway
- Run `scripts/setup_hermes.ps1` (Windows) or `scripts/setup_hermes.sh` (Linux/macOS/free cloud VM).
- Connects `NousResearch/hermes-agent` directly to the skills in `hermes/skills/` and your local/synced Knowledge Base for real-time interactive Telegram conversations and natural-language cron.

---

## 4. Optional Extra Delivery Channels

Each channel activates automatically when its GitHub Secrets are present:

- **GitHub Issues:** Active automatically via built-in `GITHUB_TOKEN`. To launch Heavy Research from the GitHub mobile app or browser, open a new Issue using the **Deep Research Request** template (label `research-request`).
- **Discord:** Add `DISCORD_WEBHOOK_URL`.
- **Slack:** Add `SLACK_WEBHOOK_URL`.
- **Email (Resend Free Tier — 100/day):** Add `RESEND_API_KEY`, `EMAIL_FROM`, `EMAIL_TO`.
- **Email (Gmail SMTP):** Add `SMTP_HOST` (`smtp.gmail.com`), `SMTP_PORT` (`587`), `SMTP_USER`, `SMTP_PASSWORD` (16-char Google App Password), and `EMAIL_TO`.

---

## 5. Customizing Topics, Schedules & Routines

- **Topics & Keywords:** Edit `config/topics.yaml`.
- **Feeds & APIs:** Edit `config/sources.yaml`.
- **Add a Custom Routine:** Copy `config/routines/example-custom-routine.yaml`, set `enabled: true`, customize `topic`/`domains`/`prompt_instructions`, and push!
- **Schedules:** Edit the `cron:` lines in `.github/workflows/daily-radar.yml` and `.github/workflows/weekly-synthesis.yml`.
