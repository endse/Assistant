---
name: weekly-synthesis
description: Roll up the past 7 days of Knowledge Base papers and news into a trend brief.
version: 1.0.0
license: MIT
metadata:
  hermes:
    tags: [weekly, synthesis, trends, digest]
    related_skills: [daily-ai-radar, knowledge-base-query]
    requires_toolsets: [terminal]
---

# Weekly Research Synthesis Skill

## When to Use
Use this skill for weekly roundups, identifying shifting research trajectories, or clustering recent papers saved in the Knowledge Base.

## Procedure
1. Run the weekly synthesis pipeline:
   ```bash
   research-agent weekly --days 7
   ```
2. Inspect the generated file in `digests/weekly/` and summarize the 3-5 dominant research trajectories and next-week deep-research recommendations.

## Verification
Confirm `digests/weekly/YYYY-Www.md` exists and is linked in `README.md`.
