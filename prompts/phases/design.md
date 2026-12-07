# Phase: DESIGN (`03-design.md`)

You are running in a clean context for **Phase 3: DESIGN**.
Read `01-enrich.md`, `02-research.md`, `CONTEXT.md`, and `docs/adr/*`. Write `docs/work/<slug>/03-design.md`.

## Required Sections (exact headings)

- `## Public API / Contract` — exact classes, methods, error types, HTTP endpoints, and state transitions.
- `## Diagrams` — MUST include at least one fenced ```` ```mermaid ```` diagram (e.g. `sequenceDiagram` or `stateDiagram-v2`).
- `## ADR Alignment` — confirm compliance with ADR-0001 (no framework imports in `src/app/core/`), ADR-0002, and ADR-0003.
- `## Non-Goals` — explicit scope boundaries matching `01-enrich.md`.

## Hard Limits

- Total length MUST be `<= 300` lines.
- Once approved by a human, `03-design.md` is SHA-256 locked; any subsequent edit triggers `ESCALATED`.
