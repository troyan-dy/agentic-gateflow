# agentic-gateflow

Эталонный репозиторий FastAPI-бэкенда с фазовым оркестратором агентного SDLC (`gateflow`) и
трехуровневыми воротами качества. Проект показывает, как перевести разработку с AI-агентами из
хаотичного «вайбкодинга» в одном длинном чате в воспроизводимый инженерный конвейер.

## Ключевые идеи подхода

1. **Одна фаза — один чистый контекст.** Оркестратор (`gateflow.orchestrator`) не держит всю
   историю переписки в одном окне: каждая фаза (`enrich -> research -> design -> qa_plan -> plan -> code -> qa_check`)
   запускается с изолированным промптом и читает только формализованные артефакты из `docs/work/<slug>/`.
2. **Два трека разработки (`Track`):**
   - `FEATURE`: полный цикл из 10 состояний (включая `research`, `design`, `qa_plan`, `plan`).
   - `BUGFIX`: сокращенный трек (`enrich -> code -> qa_check -> verify -> pr_review -> done`).
3. **Трехуровневые ворота качества (3-Layer Quality Gates):**
   - **Layer 1 — Детерминированные ворота (`gateflow.gates`):** AST-проверка запрещенных импортов
     в `src/app/core/`, структурная валидация Markdown-артефактов, `ruff`, `mypy --strict`,
     branch coverage, индекс CRAP, когнитивная сложность (`complexipy`) и мутационное тестирование (`pytest-gremlins`).
   - **Layer 2 — Кросс-вендорный read-only судья:** независимая модель другого вендора
     (по умолчанию `author = claude`, `judge = codex`) проверяет `design`, `qa_plan`, `code`, `qa_check`
     и возвращает строгий JSON: `PASS`, `FIX_REQUIRED` (до 2 раундов доработки) или `ARCHITECTURE_ESCALATION`.
   - **Layer 3 — Human-in-the-Loop и криптографическая фиксация:** человек утверждает `01-enrich.md`
     и `03-design.md` (`gateflow approve`). Для `03-design.md` фиксируется `SHA-256`; любая попытка
     изменить утвержденный дизайн перед `qa_plan`, `plan` или `code` немедленно переводит прогон в `ESCALATED`.

## Архитектура оркестратора и 3 уровней ворот

```mermaid
flowchart TD
    Start(["Старт трека FEATURE / BUGFIX"]) --> Phase["Фаза в чистом контексте (Author: claude)"]
    Phase --> L1{"Layer 1: Детерминированные ворота\n(артефакты, AST, ruff, mypy, CRAP, complexity)"}
    L1 -- "Не пройдено (retry <= 3)" --> Phase
    L1 -- "Лимит исчерпан" --> Escalated(["ESCALATED: передача человеку"])
    L1 -- "Пройдено" --> NeedJudge{"Фаза в judge_phases?"}
    NeedJudge -- "Да" --> L2{"Layer 2: Cross-Vendor Judge (read-only)\n(codex != claude)"}
    L2 -- "FIX_REQUIRED (rounds <= 2)" --> Phase
    L2 -- "ARCHITECTURE_ESCALATION" --> Escalated
    L2 -- "PASS" --> NeedHuman{"Фаза в human_in_the_loop_phases?"}
    NeedJudge -- "Нет" --> NeedHuman
    NeedHuman -- "Да (enrich / design)" --> L3["Layer 3: WAITING_HUMAN\ngateflow approve + SHA-256 фиксация"]
    L3 -- "SHA-256 изменен позже" --> Escalated
    L3 -- "Утверждено" --> Next["Следующая фаза / DONE"]
    NeedHuman -- "Нет" --> Next
```

## Среды выполнения (Execution Environments)

| Среда | Механизм изоляции | Контроль и ворота | Когда использовать |
| --- | --- | --- | --- |
| **Локальная IDE (Claude Code)** | Общий рабочий каталог + `.claude/settings.json` (`PreToolUse`, `Stop`) | Блокировка `--no-verify` и правок `src/app/core/` без утвержденного `design`; автопроверка `gateflow metrics --no-mutate` на `Stop` | Интерактивная работа с человеком, быстрые `BUGFIX`-правки и локальное проектирование |
| **Изолированный Worktree / Cloud** | `git worktree` (`.gateflow/worktrees/<slug>`) + свежий контекст на фазу | Полный цикл `gateflow run`: Layer 1 + Layer 2 (`codex` read-only) + паузы Layer 3 | Автономное исполнение `FEATURE`-треков, параллельная работа нескольких агентов без конфликтов |
| **CI / Git Hooks** | `.githooks/pre-commit`, `.githooks/pre-push`, GitHub Actions (`ci.yml`, `mutation-nightly.yml`) | `ruff`, `mypy --strict`, pytest + coverage + JUnit XML, `gateflow gate all`, ночной `gremlins` и `CODEOWNERS` для `core` | Финальная детерминированная проверка перед мержем в `main` |

## Пороги качества по DDD-зонам (`gateflow.toml`)

| DDD-зона | Пути | Min Coverage | Max CRAP | Max Cognitive Complexity | Min Mutation Score | Обязательный Human PR Review |
| --- | --- | --- | --- | --- | --- | --- |
| **Core** | `src/app/core/**`, `docs/adr/**` | `95.0%` | `15.0` | `12` | `85.0%` | Да (`CODEOWNERS`) |
| **Supporting** | `src/app/supporting/**`, `src/gateflow/**` | `85.0%` | `25.0` | `18` | `70.0%` | Нет |
| **Generic** | `src/app/generic/**`, `docs/guide/**`, `docs/work/**`, `prompts/**`, `scripts/**`, `README.md` | `70.0%` | `35.0` | `25` | `0.0%` | Нет |

## Быстрый старт

### 1. Установка зависимостей и git-хуков

```bash
make install
make install-hooks
```

### 2. Проверка линтеров, типизации и тестов

```bash
make lint
make test
```

### 3. Проверка эталонного примера (`docs/work/example-refund-policy`)

```bash
make gate-example
```

Эта команда прогоняет тесты политики возвратов (`tests/app/test_refund_policy.py`) с выгрузкой JUnit XML
и проверяет сквозную трассируемость всех сценариев `QA-01..QA-08` через `gateflow gate all`.

### 4. Демо-прогон оркестратора (на детерминированном `mock`-раннере)

```bash
make demo-orchestrator
# или вручную по шагам:
uv run gateflow init my-feature --track feature --zone core
uv run gateflow run my-feature --runner mock --judge mock --step
uv run gateflow approve my-feature --phase enrich --by developer
uv run gateflow status my-feature
```

### 5. Запуск мутационного тестирования ядра

```bash
make mutate-core
```

## Структура репозитория

- `src/app/` — референсный FastAPI-сервис заказов и возвратов (`core/`, `supporting/`, `generic/`).
- `src/gateflow/` — пакет детерминированных ворот (`gates/`) и фазового оркестратора (`orchestrator/`, `cli.py`).
- `prompts/phases/` и `prompts/judges/` — шаблоны промптов для изолированных фаз и кросс-вендорных судей.
- `docs/adr/` — архитектурные решения (ADR-0001..0003).
- `docs/work/example-refund-policy/` — эталонный комплект артефактов `01-enrich.md..06-qa-check.md`.
- `.claude/`, `.githooks/`, `.github/` — хуки, CI/CD-пайплайны и `CODEOWNERS`.
