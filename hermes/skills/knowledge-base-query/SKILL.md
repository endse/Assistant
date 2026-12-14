---
name: knowledge-base-query
description: Search saved research papers, deep notes, and citations via SQLite FTS5.
version: 1.0.0
license: MIT
metadata:
  hermes:
    tags: [kb, search, fts5, citations, memory]
    related_skills: [heavy-research]
    requires_toolsets: [terminal]
---

# Knowledge Base Query Skill

## When to Use
Use this skill whenever the user asks about previously analyzed papers, wants to recall findings from past digests, or asks what is currently in the Knowledge Base.

## Procedure
1. Check Knowledge Base totals:
   ```bash
   research-agent kb stats
   ```
2. Search indexed papers, abstracts, and extracted deep notes using BM25 FTS5:
   ```bash
   research-agent kb search "<keywords>" --limit 10
   ```
3. Export citations in BibTeX, Markdown, or JSON whenever needed:
   ```bash
   research-agent kb export --format bibtex --out references.bib
   ```
4. For detailed methodology/results of any hit, read its corresponding Markdown note in `knowledge_base/papers/`.

## Verification
Ensure returned citations match actual entries in `knowledge_base/papers.jsonl`.
