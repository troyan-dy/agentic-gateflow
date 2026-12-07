---
name: codex-judge
description: >-
  Consult OpenAI Codex as a secondary cross-vendor model for read-only phase
  reviews, architecture audits, design checks, and QA verification from Antigravity.
---

# Codex Secondary Model & Cross-Vendor Judge

Use this skill whenever:
- A phase in `gateflow.toml` requires a cross-vendor judge (`design`, `qa_plan`, `code`, `qa_check`).
- You are making a non-trivial design choice or touching `src/app/core/**` and want a second opinion
  from a different model vendor (OpenAI `codex`, default `gpt-6.2-sol`, `reasoning_effort = high`).

## Commands

1. **Structured phase judge (strict JSON `PASS | FIX_REQUIRED | ARCHITECTURE_ESCALATION`)**:
   ```bash
   uv run gateflow judge <design|qa_plan|code|qa_check> --slug <slug> --judge codex
   ```
2. **Ad-hoc consultation with governance context (`AGENTS.md`, `CONTEXT.md`, judge rubric)**:
   ```bash
   uv run gateflow ask-codex "Review the proposed refund window design against ADR-0001..0003" --role architecture
   ```
3. **Direct read-only `codex exec` invocation**:
   ```bash
   codex exec --ephemeral --sandbox read-only -m gpt-6.2-sol -c model_reasoning_effort="high" "<prompt>"
   ```

## Handling Decisions

- `PASS`: proceed to human gate (if `enrich`/`design`) or next phase.
- `FIX_REQUIRED`: fix the concrete findings and re-run Layer 1 + judge (up to `max_review_rounds`).
- `ARCHITECTURE_ESCALATION`: **halt immediately** and escalate to the developer.
