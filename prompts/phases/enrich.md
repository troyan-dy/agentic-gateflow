# Phase: ENRICH (`01-enrich.md`)

You are running in a clean context for **Phase 1: ENRICH**.
Do NOT write production code or inspect unrelated code in depth. Your task is to formalize the user request into `docs/work/<slug>/01-enrich.md`.

## Required Sections (exact headings)

- `## Goal` — clear business and technical objective.
- `## Constraints` — invariants, security/performance/compatibility limits, DDD boundaries (`AGENTS.md`, `CONTEXT.md`).
- `## Edge Cases` — boundary inputs, invalid states, concurrency/time/currency edge cases.
- `## DDD Zone` — must contain a single primary zone token (`core`, `supporting`, or `generic`) matching `gateflow.toml`.
- `## Non-Goals` — explicitly excluded scope so downstream phases do not overbuild.

## Quality Criteria

- Use domain terms from `CONTEXT.md` (`Order`, `Money`, `OrderItem`, `RefundPolicy`, `PricingPolicy`, `DomainError`).
- After writing `01-enrich.md`, stop: this phase requires human approval (`gateflow approve <slug> --phase enrich`).
