# AGENTS.md — Правила работы с agentic-gateflow

Этот репозиторий — **Antigravity-first** референсная реализация агентного SDLC с разделением по фазам,
изоляцией контекста, нативными кастомизациями `.agents/` + `GEMINI.md`, подключением **Codex**
как дополнительной кросс-вендорной модели (`.codex/`) и трехуровневыми воротами качества (`gateflow`).

## Обязательные правила для агентов

1. **Один запуск — одна фаза в чистом контексте.** Не смешивайте исследование, проектирование,
   написание кода и QA-проверку в одном промпте или контексте.
2. **Не обходите ворота качества.** Запрещено использовать `--no-verify` в git-командах,
   отключать линтеры/типизацию или править артефакт `03-design.md` после утверждения человеком
   без повторного согласования.
3. **Соблюдайте границы DDD-зон** (см. `gateflow.toml`):
   - **Core** (`src/app/core/**`, `docs/adr/**`): чистая доменная логика и порты (`Protocol`).
     **ЗАПРЕЩЕНЫ** импорты `fastapi`, `starlette`, `pydantic`, `uvicorn`, `httpx`, `app.supporting`.
     Пороги: coverage >= 95%, CRAP <= 15.0, cognitive complexity <= 12, mutation score >= 85%,
     обязательное PR-ревью человеком.
   - **Supporting** (`src/app/supporting/**`, `src/gateflow/**`): адаптеры, HTTP API, схемы,
     репозитории, CLI и сам оркестратор.
     Пороги: coverage >= 85%, CRAP <= 25.0, cognitive complexity <= 18, mutation score >= 70%.
   - **Generic** (`src/app/generic/**`, `docs/guide/**`, `docs/work/**`, `prompts/**`,
     `scripts/**`, `README.md`): инфраструктурная обвязка, конфигурация, логирование, health-чеки,
     документация. Пороги: coverage >= 70%, CRAP <= 35.0, cognitive complexity <= 25.
4. **Два трека разработки (`Track`):**
   - `FEATURE`: `enrich -> research -> design -> qa_plan -> plan -> code -> qa_check -> verify -> pr_review -> done`.
     Требует human-in-the-loop утверждения на `enrich` и `design` (с SHA-256 фиксацией `03-design.md`).
   - `BUGFIX`: `enrich -> code -> qa_check -> verify -> pr_review -> done`.
     Ускоренный трек для локальных исправлений, также проходящий детерминированные ворота и QA-проверку.
5. **Кросс-вендорная проверка (Cross-Vendor Judge) и Codex как дополнительная модель.**
   Агент-судья (по умолчанию `codex` с `gpt-6.2-sol`) не может совпадать по вендору с агентом-автором
   (по умолчанию `antigravity` / `agy` с `gemini-4-neon-high`), кроме тестового `mock`.
   Судья запускается в режиме read-only и возвращает строгий JSON с решением. Для ручных
   консультаций из Antigravity используйте `uv run gateflow ask-codex "..." --role architecture`.
6. **Правило архитектурной эскалации.** При любом решении `ARCHITECTURE_ESCALATION` от судьи
   (или при обнаружении расхождения SHA-256 утвержденного дизайна, или нарушения границ `core`)
   оркестратор **немедленно останавливает** выполнение (`status = ESCALATED`) и передает задачу
   человеку. Самостоятельные попытки «обойти» архитектурное замечание запрещены.

## Команды проверки

```bash
uv run ruff check src tests scripts
uv run mypy src tests scripts
uv run pytest tests
uv run gateflow gate all --slug <slug>
```
