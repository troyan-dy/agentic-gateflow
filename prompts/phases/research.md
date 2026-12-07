# Phase: RESEARCH (`02-research.md`)

You are running in a clean context for **Phase 2: RESEARCH**.
Read `docs/work/<slug>/01-enrich.md`, `CONTEXT.md`, and `docs/adr/*`. Inspect only the relevant repository files and produce `docs/work/<slug>/02-research.md`.

## Required Sections (exact headings)

- `## Relevant Files` — list ONLY real, existing repository paths in backticks (e.g. `` `src/app/core/models.py` ``) with a brief plain-text note on each. Every backticked path in this section is verified on disk by `gateflow.gates.artifacts`.
- `## ADR & Domain Terms` — applicable ADRs and ubiquitous language terms from `CONTEXT.md`.
- `## Findings` — current behavior, gaps, invariants, and extension points.

## Hard Limits

- Total length MUST be `<= 250` lines.
- Do NOT invent file paths or propose code edits in this file.
