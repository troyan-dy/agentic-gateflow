---
name: gateflow
description: >-
  Run the phase-based agentic SDLC workflow in Antigravity: Enrich (/grill-me),
  Research (read-only subagent), Design (with human SHA-256 approval), QA Plan,
  Plan, Code, QA Check, and 3-layer deterministic/cross-vendor quality gates.
---

# Gateflow SDLC Workflow (Antigravity-First)

Use this skill for non-trivial changes in `agentic-gateflow`.

## Phase Flow

1. **Enrich (`01-enrich.md`)**: Interview the developer (`/grill-me` style) to capture
   constraints, edge cases, non-goals, and DDD zone (`core | supporting | generic`).
   Require human approval (`uv run gateflow approve <slug> --phase enrich --by <user>`).
2. **Research (`02-research.md`)**: Delegate exploration to a read-only `research` subagent.
   Verify cited paths exist and keep `02-research.md` concise (`<= 250` lines).
3. **Design (`03-design.md`)**: Define public API/contract, Mermaid sequence/flow diagram,
   ADR alignment, and non-goals (`<= 300` lines).
   - Run Layer 2 cross-vendor judge via `codex-judge`:
     `uv run gateflow judge design --slug <slug> --judge codex`
   - Obtain human approval (locks `SHA-256`):
     `uv run gateflow approve <slug> --phase design --by <user>`
4. **QA Plan (`04-qa-plan.md`)**: Write numbered black-box scenarios (`QA-01..QA-NN`) tagged with
   `happy-path`, `error`, and `edge-case` before planning code.
5. **Plan (`05-plan.md`)**: Split work into `### Task N:` sections referencing `QA-XX` IDs.
6. **Code**: Implement per task in clean context windows (or parallel `/swarm` slices on
   disjoint paths). Verify with `uv run gateflow metrics --targets <paths> --mutate`.
7. **QA Check (`06-qa-check.md`)**: Map every `QA-XX` to a real pytest node ID and verify
   all pass in JUnit XML via `uv run gateflow gate all --slug <slug> --junit .gateflow/junit.xml`.

## Escalation Rules

- Never edit `03-design.md` after human approval without re-approving.
- If Codex judge returns `ARCHITECTURE_ESCALATION`, stop immediately and present the conflict
  to the developer; do not work around architectural findings on your own.
