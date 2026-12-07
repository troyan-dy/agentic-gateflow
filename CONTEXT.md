# CONTEXT.md — Доменный глоссарий и единый язык (Ubiquitous Language)

Проект моделирует домен управления заказами и возвратами средств (`Order` / `Refund`),
демонстрирующий строгую изоляцию доменного ядра (`src/app/core/`) от транспортного и
инфраструктурного слоев.

## Ключевые доменные термины

| Термин | Слой / Модуль | Определение и инварианты |
| --- | --- | --- |
| `Order` | `src/app/core/models.py` | Корень агрегата заказа. Содержит позиции (`OrderItem`), статус (`OrderStatus`), скидочную политику, временные метки и историю возвратов (`RefundRecord`). Управляет жизненным циклом: `DRAFT -> PAID -> PARTIALLY_REFUNDED -> REFUNDED` или `DRAFT -> CANCELLED`. |
| `Money` | `src/app/core/models.py` | Неизменяемый value object для денежных сумм в минимальных единицах (`amount_minor: int`, напр. центы/копейки) и 3-буквенной ISO-валюте верхнего регистра (`currency: str`). Сложение и вычитание разрешены только для одинаковых валют (иначе `CurrencyMismatchError`). |
| `OrderItem` | `src/app/core/models.py` | Позиция заказа (`sku`, `quantity`, `unit_price: Money`). Инвариант: `quantity > 0`, иначе выбрасывается `InvalidQuantityError`. |
| `RefundPolicy` | `src/app/core/models.py` | Доменная политика возвратов (`window_days: int = 30`). Проверяет допустимость возврата: совпадение валюты (`CurrencyMismatchError`), оплаченный статус заказа (`InvalidStateTransitionError`), соблюдение окна возврата относительно `paid_at` (`RefundWindowExpiredError`) и лимит остатка к возврату (`RefundLimitExceededError`). |
| `PricingPolicy` | `src/app/core/models.py` | Доменная политика ценообразования со ступенчатой скидкой и ограничением максимальной скидки (cap). Вычисляет итоговую стоимость (`total`) на основании `subtotal`. |
| `DomainError` | `src/app/core/errors.py` | Базовое исключение домена. Наследники: `OrderNotFoundError`, `InvalidStateTransitionError`, `CurrencyMismatchError`, `RefundLimitExceededError`, `RefundWindowExpiredError`, `InvalidQuantityError`. В HTTP-слое (`app.supporting.api`) `OrderNotFoundError` отображается в `404`, прочие `DomainError` — в `409`. |

## Сопутствующие абстракции и порты

- `OrderStatus`: перечисление состояний заказа (`DRAFT`, `PAID`, `PARTIALLY_REFUNDED`, `REFUNDED`, `CANCELLED`).
- `RefundRecord`: запись о совершенном возврате (`refund_id`, `amount`, `reason`, `created_at`).
- `OrderRepository`, `Clock`, `PaymentGateway`: порты (`typing.Protocol`) в `src/app/core/ports.py`,
  реализуемые адаптерами в `src/app/supporting/repository.py`.
- `OrderService`: сервис приложения в `src/app/core/service.py`, координирующий сценарии
  `create_order`, `pay_order`, `refund_order`, `cancel_order`, `get_order`.

## Запрещенные синонимы (Avoided Synonyms)

Чтобы не размывать единый язык в коде, тестах и артефактах `docs/work/`, **не используйте**
следующие заменители:

- Вместо `Order` не использовать: `Cart`, `Basket`, `Purchase`, `Invoice`, `Deal`.
- Вместо `Money` не использовать: `Price` (как тип), `Amount` (как тип), `CurrencyValue`, `float`.
- Вместо `OrderItem` не использовать: `LineItem`, `ProductLine`, `CartEntry`.
- Вместо `RefundPolicy` / `RefundRecord` не использовать: `Chargeback`, `ReturnRequest`, `Reimbursement`, `Rollback`.
- Вместо `PricingPolicy` не использовать: `DiscountCalculator`, `Tariff`, `PromoEngine`.
- Вместо `DomainError` не использовать: `BusinessException`, `AppError`, `ValidationError` (из Pydantic в ядре).
