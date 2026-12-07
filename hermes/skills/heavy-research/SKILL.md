---
name: heavy-research
description: Run 7-stage deep academic & web research with full-paper reading and citations.
version: 1.0.0
license: MIT
metadata:
  hermes:
    tags: [research, arxiv, papers, synthesis, deep-research]
    related_skills: [knowledge-base-query, daily-ai-radar]
    requires_toolsets: [terminal]
---

# Heavy Deep Research Skill

## When to Use
Use this skill whenever the user asks for an in-depth literature review, multi-paper comparison, state-of-the-art analysis, or deep technical research on any AI or scientific topic.

## Procedure
1. First check if prior findings already exist in the persistent Knowledge Base:
   ```bash
   research-agent kb search "<topic keywords>" --limit 8
   ```
2. Run the 7-stage Heavy Deep-Research Engine (`quick`, `standard`, or `deep` depth):
   ```bash
   research-agent deep-research --topic "<topic>" --depth standard
   ```
   - Use `--depth deep` when the user asks for exhaustive or heavy research (reads up to 14 full papers + 1-hop citation snowballing).
   - Use `--telegram-chat-id <id>` if responding directly to a Telegram request.
3. Inspect the generated Markdown report under `reports/deep-research/` and verify:
   - Inline citations `[1]`, `[2]` map accurately to the Annotated Bibliography.
   - Cross-paper comparison matrix is populated.
   - New paper notes were persisted to `knowledge_base/papers/`.
4. Return a crisp executive summary to the user with the report path and key takeaways.

## Verification
Confirm `reports/deep-research/*.md` exists and `research-agent kb stats` shows updated paper counts.
