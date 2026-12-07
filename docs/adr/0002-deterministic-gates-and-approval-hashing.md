# ADR-0002: Детерминированные ворота качества и SHA-256 фиксация утверждений

- **Статус:** Принято
- **Зона DDD:** `supporting` (`src/gateflow/gates/**`, `src/gateflow/orchestrator/**`)

## Контекст

LLM-агенты недетерминированы: даже при подробных промптах агент может пропустить секцию в
артефакте проектирования, сослаться на несуществующий файл, выбросить QA-сценарий при
реализации или изменить утвержденный дизайн во время написания кода.

## Решение

1. Каждая фаза имеет формальный контракт артефакта, проверяемый детерминированным Python-кодом
   (`gateflow.gates.artifacts.run_phase_artifact_gate`) до вызова LLM-судьи (Layer 1 перед Layer 2).
2. Метрики кода (`ruff`, `mypy --strict`, `radon` CRAP + branch coverage, `complexipy` cognitive
   complexity, `pytest-gremlins` mutation score) заданы декларативно по DDD-зонам в `gateflow.toml`.
3. На фазах `enrich` и `design` человек утверждает артефакт (`gateflow approve`), после чего
   вычисляется и сохраняется `artifact_sha256` (с нормализацией `\r\n -> \n`).
4. Перед фазами `qa_plan`, `plan` и `code` оркестратор повторно проверяет SHA-256 файла
   `03-design.md` (`verify_design_approval_intact`). При несовпадении хэша выполнение
   переводится в статус `ESCALATED`.
5. Pre-tool и Stop хуки Antigravity (`.agents/hooks.json` -> `scripts/agy_hook.py`, всегда
   возвращают exit `0` и JSON `decision: "deny"` / `"continue"` на `stdout`) блокируют
   редактирование `src/app/core/`, если активный `feature`-прогон не имеет утвержденного дизайна,
   запрещают флаг `--no-verify` и проверяют метрики на `Stop`.

## Последствия

- Исключается «тихий дрейф» дизайна и пропуск тест-кейсов между `04-qa-plan.md` и `06-qa-check.md`.
- Ошибки структуры и метрик отлавливаются быстро и бесплатно без траты токенов судьи.
