# Hermes-Powered Heavy Research & AI News Automation Agent

A **$0/month**, GitHub Actions–first autonomous research and AI news agent powered by **Nous Research Hermes Agent**, **free cloud LLM APIs** (Google Gemini AI Studio → Groq → OpenRouter `openrouter/free` → zero-LLM fallback), **24/7 two-way reachable Telegram**, and a **ChatGPT Free Plan companion workflow**.

## Highlights

- **Heavy Multi-Stage Deep Research (`deep-research`):** Query expansion → arXiv + Hugging Face Daily Papers + Semantic Scholar + OpenAlex + Web retrieval → 1-hop citation-graph snowballing → **full arXiv HTML/PDF reading** → checkpointed Map-Reduce synthesis → cross-paper comparison matrices, contradictions, research gaps, and inline citations.
- **Nous Research Hermes Agent (`hermes/`):** Ships with 4 `agentskills.io`-compatible `SKILL.md` skills (`heavy-research`, `daily-ai-radar`, `weekly-synthesis`, `knowledge-base-query`), headless GitHub Actions integration (`.github/workflows/hermes-agent.yml`), and one-command local/VPS gateway setup.
- **Daily Radar & Weekly Synthesis:** Scheduled GitHub Actions workflows track new papers, AI lab blogs, Hacker News, and Reddit (`r/MachineLearning`, `r/LocalLLaMA`), plus pluggable YAML custom routines (`config/routines/*.yaml`).
- **24/7 Two-Way Reachable Telegram:**
  - Sends both an executive summary **and** the full `.md` report attachment (`sendDocument`).
  - Command your agent anytime from Telegram (`/research`, `/deep`, `/quick`, `/hermes`, `/daily`, `/weekly`, `/search`) via the **Cloudflare Worker instant webhook bridge** (`$0/mo`) **or** the **zero-extra-account GitHub Actions Telegram Inbox Poller** **or** live **Hermes Gateway**.
- **Persistent Git-Friendly Knowledge Base:** Stores canonical JSONL (`knowledge_base/papers.jsonl`, `articles.jsonl`), per-paper Markdown notes, and resumable checkpoints, backed by an ephemeral auto-rebuilt **SQLite FTS5 (BM25)** search index.
- **ChatGPT Free Plan Companion:** Every report embeds a ready-to-paste follow-up prompt, and [`docs/CHATGPT_FREE_ROUTINES.md`](docs/CHATGPT_FREE_ROUTINES.md) provides 3 native ChatGPT Free Scheduled Tasks.

<!-- DASHBOARD:START -->
## Research Dashboard

- **Knowledge Base:** `0` papers (`0` deeply analyzed) | `0` news/articles | `0` checkpoints

### Latest Daily Radars
- *No daily digests yet.*

### Heavy Deep-Research Reports
- *No deep-research reports yet.*

### Weekly Syntheses
- [2026-W52](digests/weekly/2026-W52.md)
- [2026-W51](digests/weekly/2026-W51.md)
- [2026-W50](digests/weekly/2026-W50.md)
<!-- DASHBOARD:END -->

## Quick Start

1. **Read the full setup guide:** [`docs/SETUP.md`](docs/SETUP.md)
2. **Local installation (Python 3.12+):**
   ```bash
   python -m venv .venv
   # Windows PowerShell: .venv\Scripts\Activate.ps1
   # Linux/macOS: source .venv/bin/activate
   pip install -e ".[dev]"
   research-agent doctor
   ```
3. **Run a dry-run smoke test:**
   ```bash
   research-agent daily --dry-run --no-llm
   research-agent deep-research --topic "test-time compute scaling" --depth quick --max-papers 3 --dry-run --no-llm
   ```
4. **Configure GitHub Secrets & Push:** Add free keys (`GEMINI_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `TELEGRAM_ALLOWED_USER_ID`) in **Repository Settings → Secrets and variables → Actions**.

## Architecture

- [`config/`](config/) — Editable YAML configs for topics, sources, LLM providers, and custom routines
- [`src/research_agent/`](src/research_agent/) — Core Python CLI, connectors, LLM router, KB FTS5 store, pipelines, and notifiers
- [`hermes/`](hermes/) — Nous Research Hermes `SKILL.md` skills, `config.yaml.example`, and cron recipes
- [`bridges/cloudflare-worker/`](bridges/cloudflare-worker/) — Always-on `$0/mo` Telegram webhook → GitHub Actions dispatcher
- [`.github/workflows/`](.github/workflows/) — Daily Radar, Weekly Synthesis, Deep Research (manual + Issue trigger), Hermes Agent, Telegram Inbox Poller, and CI
- [`docs/CHATGPT_FREE_ROUTINES.md`](docs/CHATGPT_FREE_ROUTINES.md) — ChatGPT Free Scheduled Tasks & interactive deep-dive workflows
