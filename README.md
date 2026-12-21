# agentic-gateflow

[![CI](https://github.com/troyan-dy/agentic-gateflow/actions/workflows/ci.yml/badge.svg)](https://github.com/troyan-dy/agentic-gateflow/actions/workflows/ci.yml)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)](https://www.python.org/downloads/)
[![FastAPI](https://img.shields.io/badge/FastAPI-reference-009688.svg)](https://fastapi.tiangolo.com/)
[![uv](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/uv/main/assets/badge/v0.json)](https://github.com/astral-sh/uv)

**Antigravity-first** эталонный репозиторий FastAPI-бэкенда с фазовым оркестратором агентного SDLC (`gateflow`),
подключением **OpenAI Codex** как дополнительной кросс-вендорной модели и трехуровневыми воротами качества.
Проект показывает, как перевести разработку с AI-агентами из хаотичного «вайбкодинга» в воспроизводимый
инженерный конвейер внутри Google Antigravity (IDE / App / `agy` CLI).

## Ключевые идеи подхода

1. **Antigravity-first управление и одна фаза — один чистый контекст.**
   Основной автор (`antigravity` / `agy`, модель `gemini-4-neon-high`) работает с изолированными
   контекстами фаз (`enrich -> research -> design -> qa_plan -> plan -> code -> qa_check`) и нативными
   кастомизациями в репозитории: `GEMINI.md`, `.agents/hooks.json` и скиллами `.agents/skills/{gateflow,codex-judge}/`.
2. **OpenAI Codex как дополнительная модель и независимый судья.**
   Codex (`codex exec --ephemeral --sandbox read-only`, модель `gpt-6.2-sol`, профили в `.codex/`)
   выступает вторым вендором для кросс-проверки дизайна, QA и архитектуры (`gateflow judge`), а также
   доступен по требованию через `gateflow ask-codex "..." --role architecture|design|qa|general`.
3. **Два трека разработки (`Track`):**
   - `FEATURE`: полный цикл из 10 состояний (включая `research`, `design`, `qa_plan`, `plan`).
   - `BUGFIX`: сокращенный трек (`enrich -> code -> qa_check -> verify -> pr_review -> done`).
4. **Трехуровневые ворота качества (3-Layer Quality Gates):**
   - **Layer 1 — Детерминированные ворота (`gateflow.gates`):** AST-проверка запрещенных импортов
     в `src/app/core/`, структурная валидация Markdown-артефактов, `ruff`, `mypy --strict`,
     branch coverage, индекс CRAP, когнитивная сложность (`complexipy`) и мутационное тестирование (`pytest-gremlins`).
   - **Layer 2 — Кросс-вендорный read-only судья:** независимая модель другого вендора
     (по умолчанию `author = antigravity`, `judge = codex`) проверяет `design`, `qa_plan`, `code`, `qa_check`
     и возвращает строгий JSON: `PASS`, `FIX_REQUIRED` (до 2 раундов доработки) или `ARCHITECTURE_ESCALATION`.
   - **Layer 3 — Human-in-the-Loop и криптографическая фиксация:** человек утверждает `01-enrich.md`
     и `03-design.md` (`gateflow approve`). Для `03-design.md` фиксируется `SHA-256`; любая попытка
     изменить утвержденный дизайн перед `qa_plan`, `plan` или `code` немедленно переводит прогон в `ESCALATED`.

## Архитектура оркестратора и 3 уровней ворот

```mermaid
flowchart TD
    Start(["Старт трека FEATURE / BUGFIX"]) --> Phase["Фаза в чистом контексте (Author: antigravity / agy)"]
    Phase --> L1{"Layer 1: Детерминированные ворота\n(артефакты, AST, ruff, mypy, CRAP, complexity)"}
    L1 -- "Не пройдено (retry <= 3)" --> Phase
    L1 -- "Лимит исчерпан" --> Escalated(["ESCALATED: передача человеку"])
    L1 -- "Пройдено" --> NeedJudge{"Фаза в judge_phases?"}
    NeedJudge -- "Да" --> L2{"Layer 2: Cross-Vendor Judge (read-only)\n(codex != antigravity)"}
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
| **Antigravity IDE / App / `agy`** | Общий рабочий каталог + `GEMINI.md` + `.agents/hooks.json` (`PreToolUse`, `Stop`) | Блокировка `--no-verify` и правок `src/app/core/` без утвержденного `design` (`decision: "deny"`); автопроверка `gateflow metrics --no-mutate` на `Stop` (`decision: "continue"`) | Интерактивная работа с человеком (`/grill-me`), `BUGFIX`-треки, `/swarm` и проектирование |
| **Изолированный Worktree / Cloud** | `git worktree` (`.gateflow/worktrees/<slug>`) + свежий контекст на фазу (`agy -p` / `codex exec`) | Полный цикл `gateflow run`: Layer 1 + Layer 2 (`codex` read-only) + паузы Layer 3 | Автономное исполнение `FEATURE`-треков, кросс-вендорные прогоны без смешивания контекста |
| **CI / Git Hooks** | `.githooks/pre-commit`, `.githooks/pre-push`, GitHub Actions (`ci.yml`, `mutation-nightly.yml`) | `ruff`, `mypy --strict`, pytest + coverage + JUnit XML, `gateflow gate all`, ночной `gremlins` и `CODEOWNERS` для `core` | Финальная детерминированная проверка перед мержем в `main` |

## Пороги качества по DDD-зонам (`gateflow.toml`)

| DDD-зона | Пути | Min Coverage | Max CRAP | Max Cognitive Complexity | Min Mutation Score | Обязательный Human PR Review |
| --- | --- | --- | --- | --- | --- | --- |
| **Core** | `src/app/core/**`, `docs/adr/**` | `95.0%` | `15.0` | `12` | `85.0%` | Да (`CODEOWNERS`) |
| **Supporting** | `src/app/supporting/**`, `src/gateflow/**` | `85.0%` | `25.0` | `18` | `70.0%` | Нет |
| **Generic** | `src/app/generic/**`, `docs/guide/**`, `docs/work/**`, `prompts/**`, `scripts/**`, `.agents/**`, `.codex/**`, `GEMINI.md`, `README.md` | `70.0%` | `35.0` | `25` | `0.0%` | Нет |

## Подключение Codex как дополнительной модели

- Настройки моделей по умолчанию заданы в `[models.antigravity]` и `[models.codex]` файла `gateflow.toml` (а также в `.codex/config.toml` и `.codex/agents/*.toml`).
- **Судья фазы в read-only режиме:**
  ```bash
  uv run gateflow judge design --slug example-refund-policy --judge codex
  ```
- **Прямая консультация Codex с контекстом `AGENTS.md`, `CONTEXT.md` и рубрики судьи:**
  ```bash
  uv run gateflow ask-codex "Проверь граничные случаи политики возврата" --role architecture
  ```

## Быстрый старт

**Требования:** Python 3.12+ и [`uv`](https://docs.astral.sh/uv/) (опционально `make` — все цели также доступны напрямую через `uv run`).

### 1. Установка зависимостей и git-хуков

```bash
make install        # или: uv sync
make install-hooks  # или: git config core.hooksPath .githooks
```

### 2. Проверка линтеров, типизации и тестов

```bash
make lint
make test
```

### 3. Проверка эталонного примера (`docs/work/example-refund-policy`)

```bash
make gate-example
make judge-example
```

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
- `.agents/` и `GEMINI.md` — нативные хуки (`hooks.json`), скиллы (`gateflow`, `codex-judge`) и правила Antigravity.
- `.codex/` — конфиг и read-only профили судей для OpenAI Codex (`architecture_judge`, `design_judge`, `qa_judge`).
- `prompts/phases/` и `prompts/judges/` — шаблоны промптов для изолированных фаз и кросс-вендорных судей.
- `docs/adr/` — архитектурные решения (ADR-0001..0003).
- `docs/work/example-refund-policy/` — эталонный комплект артефактов `01-enrich.md..06-qa-check.md`.
- `.githooks/`, `.github/` — git-хуки, CI/CD-пайплайны и `CODEOWNERS`.
