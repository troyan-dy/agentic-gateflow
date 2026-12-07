# ADR-0001: Чистое доменное ядро без импортов фреймворков

- **Статус:** Принято
- **Зона DDD:** `core` (`src/app/core/**`)

## Контекст

При разработке агентами HTTP API и бизнес-логики модели склонны смешивать транспортные модели
(Pydantic-схемы, `HTTPException`, `FastAPI`, `httpx`) с доменными правилами. Это приводит к
размытию границ агрегатов, усложнению модульного тестирования и невозможности удерживать
высокий mutation score и низкий CRAP в ядре.

## Решение

1. Модуль `src/app/core/` содержит исключительно стандартную библиотеку Python (`dataclasses`,
   `enum`, `datetime`, `typing.Protocol`).
2. Запрещены импорты из `fastapi`, `starlette`, `pydantic`, `uvicorn`, `httpx` и `app.supporting`
   (перечень зафиксирован в `gateflow.toml` в `[architecture].forbidden_core_imports`).
3. Слой `src/app/supporting/` зависит от `src/app/core/`, но никогда наоборот (инверсия
   зависимостей через `OrderRepository`, `Clock`, `PaymentGateway`).
4. Ворота `check_architecture_imports` выполняют AST-проверку всех `.py` файлов в `src/app/core/`
   и блокируют любое нарушение на уровне Layer 1 до ревью.

## Последствия

- Доменные тесты выполняются без HTTP-сервера и фреймворков за миллисекунды.
- Легче удерживать coverage >= 95%, cognitive complexity <= 12, CRAP <= 15 и mutation score >= 85%.
- Адаптеры и Pydantic-схемы (`src/app/supporting/`) требуют явного маппинга в/из доменных моделей.
