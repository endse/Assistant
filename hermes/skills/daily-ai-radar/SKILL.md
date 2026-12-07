---
name: daily-ai-radar
description: Run daily Research Papers Radar and AI News & Industry Pulse digest.
version: 1.0.0
license: MIT
metadata:
  hermes:
    tags: [daily, news, arxiv, huggingface, radar]
    related_skills: [heavy-research, weekly-synthesis]
    requires_toolsets: [terminal]
---

# Daily AI Research & News Radar Skill

## When to Use
Use this skill for daily digests, morning briefings, or checking today's top arXiv papers, Hugging Face Daily Papers, AI lab blogs, Hacker News, and Reddit discussions.

## Procedure
1. Execute all enabled daily routines (or the primary radar):
   ```bash
   research-agent run-cadence daily
   ```
   Or run a specific routine directly:
   ```bash
   research-agent daily
   ```
2. Read the newly generated digest in `digests/daily/YYYY-MM-DD.md`.
3. Highlight the top 3 papers (especially those deep-read from full HTML/PDF) and top 3 AI news developments.

## Verification
Check that `digests/daily/YYYY-MM-DD.md` was written and `README.md` dashboard was updated.
