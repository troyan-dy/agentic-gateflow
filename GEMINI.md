# GEMINI.md — Antigravity Workspace Rules

`agentic-gateflow` is an **Antigravity-first** project with **OpenAI Codex** wired as the secondary cross-vendor judge and consultation model.

## Always Follow

1. Read [AGENTS.md](AGENTS.md), [CONTEXT.md](CONTEXT.md), and [gateflow.toml](gateflow.toml) before changing code.
2. Follow the phase workflow in [.agents/skills/gateflow/SKILL.md](.agents/skills/gateflow/SKILL.md) for features and `BUGFIX` track for small fixes.
3. Never bypass [.agents/hooks.json](.agents/hooks.json) or `--no-verify`, and never edit `src/app/core/**` while an active `feature` run lacks an approved `03-design.md`.
4. Consult Codex as the independent secondary model using [.agents/skills/codex-judge/SKILL.md](.agents/skills/codex-judge/SKILL.md):
   - `uv run gateflow judge <phase> --slug <slug> --judge codex`
   - `uv run gateflow ask-codex "<question or review prompt>" --role architecture`
5. Stop immediately and escalate to the user on any `ARCHITECTURE_ESCALATION` finding or `03-design.md` SHA-256 mismatch.
