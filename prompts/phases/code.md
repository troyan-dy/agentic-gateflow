# Phase: CODE (`src/` + `tests/`)

You are running in a clean context for **Phase 6: CODE**.
Read `03-design.md`, `04-qa-plan.md`, `05-plan.md`, `AGENTS.md`, and `CONTEXT.md`.

## Rules

1. Do NOT modify `03-design.md` (its SHA-256 is verified before and after coding).
2. Keep `src/app/core/` 100% pure Python: zero imports from `fastapi`, `starlette`, `pydantic`, `uvicorn`, `httpx`, or `app.supporting`.
3. Keep functions small and readable to satisfy `gateflow.toml` thresholds:
   - `core`: coverage >= 95%, CRAP <= 15.0, cognitive complexity <= 12, mutation score >= 85%
   - `supporting`: coverage >= 85%, CRAP <= 25.0, cognitive complexity <= 18, mutation score >= 70%
   - `generic`: coverage >= 70%, CRAP <= 35.0, cognitive complexity <= 25
4. Implement tests covering every `QA-XX` scenario from `04-qa-plan.md`.
5. Update checkboxes in `05-plan.md` to `- [x]` as tasks complete.
6. Run `uv run ruff check src tests`, `uv run mypy src tests`, and `uv run pytest tests`.
