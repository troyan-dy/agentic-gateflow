# Phase: QA PLAN (`04-qa-plan.md`)

You are running in a clean context for **Phase 4: QA_PLAN**.
Read `01-enrich.md` and `03-design.md` (do NOT modify `03-design.md`). Write `docs/work/<slug>/04-qa-plan.md`.

## Requirements

- Define at least 3 scenarios using sequential IDs `QA-01`, `QA-02`, `QA-03`, ...
- Explicitly tag scenarios across all three categories: `happy-path`, `error`, and `edge-case`.
- State precondition, input/action, and expected outcome (including exact `DomainError` subclass or HTTP status) for each `QA-XX`.

## Hard Limits

- Do NOT include any ```` ```python ```` fenced code blocks. Write test specifications, not test code.
- Every `QA-XX` defined here MUST be mapped to a concrete pytest node ID in `06-qa-check.md`.
