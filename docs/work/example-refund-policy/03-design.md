# Design: Order Refund Policy (`example-refund-policy`)

## Public API / Contract

### Domain Errors (`src/app/core/errors.py`)

- `DomainError(Exception)`
- `OrderNotFoundError(DomainError)` -> HTTP `404`
- `InvalidStateTransitionError(DomainError)` -> HTTP `409`
- `CurrencyMismatchError(DomainError)` -> HTTP `409`
- `RefundLimitExceededError(DomainError)` -> HTTP `409`
- `RefundWindowExpiredError(DomainError)` -> HTTP `409`

### Core Models & Service (`src/app/core/models.py`, `src/app/core/service.py`)

- `RefundPolicy(window_days: int = 30)`:
  - `validate(order: Order, amount: Money, now: datetime) -> None` checks:
    1. `amount.currency != order.currency` -> `CurrencyMismatchError`
    2. `order.status not in (OrderStatus.PAID, OrderStatus.PARTIALLY_REFUNDED)` -> `InvalidStateTransitionError`
    3. `order.paid_at is None` or `now - order.paid_at > timedelta(days=window_days)` -> `RefundWindowExpiredError`
    4. `amount.amount_minor <= 0` or `amount.amount_minor > order.remaining_refundable.amount_minor` -> `RefundLimitExceededError`
- `Order.apply_refund(refund_id: str, amount: Money, reason: str, now: datetime, policy: RefundPolicy) -> RefundRecord`:
  - Validates via `policy.validate(self, amount, now)`, appends `RefundRecord`, and updates status:
    `REFUNDED` when `remaining_refundable.amount_minor == 0`, else `PARTIALLY_REFUNDED`.
- `OrderService.refund_order(order_id: str, amount: Money, reason: str) -> Order`:
  - Loads order (`OrderNotFoundError` if absent), obtains `now = clock.now()`, validates eligibility,
    calls `gateway.refund(order_id, amount)`, applies refund on `Order`, and saves via `repo.save(order)`.

### HTTP Endpoint (`src/app/supporting/api.py`, `src/app/supporting/schemas.py`)

- `POST /orders/{order_id}/refund` accepts `RefundRequest(amount_minor: int, currency: str, reason: str)`
  and returns HTTP `200` with `OrderResponse` (`status`, `total_minor`, `refunded_minor`,
  `remaining_refundable_minor`, `refunds`).
- Any `DomainError` other than `OrderNotFoundError` is handled globally and returns HTTP `409`.

## Diagrams

```mermaid
sequenceDiagram
    participant C as Client
    participant API as FastAPI Supporting
    participant Svc as OrderService
    participant Ord as Order & RefundPolicy
    participant GW as PaymentGateway
    participant Repo as OrderRepository

    C->>API: POST /orders/{id}/refund (RefundRequest)
    API->>Svc: refund_order(id, Money, reason)
    Svc->>Repo: get(id)
    Repo-->>Svc: Order
    Svc->>Ord: policy.validate(order, amount, clock.now())
    alt Domain rule violated
        Ord-->>Svc: raise DomainError
        Svc-->>API: DomainError
        API-->>C: 409 Conflict
    else Valid refund
        Svc->>GW: refund(id, amount)
        Svc->>Ord: apply_refund(...)
        Svc->>Repo: save(order)
        Svc-->>API: updated Order
        API-->>C: 200 OK (OrderResponse)
    end
```

## ADR Alignment

- **ADR-0001:** `RefundPolicy`, `Order`, `Money`, `OrderService`, and all `DomainError` classes
  reside in `src/app/core/` with zero framework imports; `FastAPI` and `Pydantic` stay in
  `src/app/supporting/`.
- **ADR-0002:** This design file is SHA-256 approved before `QA_PLAN`, `PLAN`, and `CODE`.
- **ADR-0003:** Cross-vendor judge verifies core isolation and contract adherence.

## Non-Goals

- Multi-currency conversion during refunds.
- Line-item partial refund allocation or asynchronous webhook retry orchestration.
