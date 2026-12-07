# Hermes Agent Natural-Language Cron & Telegram Recipes

When running **Nous Research Hermes Agent** (`hermes gateway`) locally or on a free cloud VM (e.g., Oracle Cloud Always-Free ARM VM), you can schedule routines in plain English and receive outputs directly on Telegram:

## 1. Daily Morning AI Radar -> Telegram
Send this message to Hermes (in CLI or Telegram):
> "Every morning at 8:00 AM IST, run the `daily-ai-radar` skill (`research-agent run-cadence daily`) and send me the executive summary plus top 3 paper links on Telegram."

## 2. Weekly Sunday Synthesis -> Telegram
> "Every Sunday at 9:00 AM IST, run the `weekly-synthesis` skill (`research-agent weekly --days 7`) and deliver the trend brief to Telegram."

## 3. Custom Watchdog Routine (No-Agent / Low-Token Mode)
> "Every day at 7:30 PM, run `research-agent kb search 'autonomous agents' --limit 5` and ping me on Telegram only if new high-score papers arrived today."

## 4. On-Demand Heavy Research from Anywhere
Message your Hermes Telegram bot anytime:
> "Run heavy-research on 'test-time compute scaling and verifier-guided search' at deep depth and send me the report."
