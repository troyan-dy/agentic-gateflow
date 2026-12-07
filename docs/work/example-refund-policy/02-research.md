# Research: Order Refund Policy (`example-refund-policy`)

## Relevant Files

- `src/app/core/models.py` — Domain value objects and aggregate models (Money, OrderItem, OrderStatus, RefundRecord, PricingPolicy, RefundPolicy, Order).
- `src/app/core/errors.py` — Domain exception hierarchy rooted at DomainError.
- `src/app/core/ports.py` — Protocol ports (OrderRepository, Clock, PaymentGateway) isolating the core from infrastructure.
- `src/app/core/service.py` — Application service OrderService orchestrating order creation, payment, cancellation, and refunds.
- `src/app/supporting/schemas.py` — Pydantic v2 request/response schemas (RefundRequest, OrderResponse).
- `src/app/supporting/api.py` — FastAPI app factory create_app with the refund route and domain error handlers.
- `tests/app/test_refund_policy.py` — Unit and API tests covering RefundPolicy, OrderService refund flow, and HTTP refund endpoint.

## ADR & Domain Terms

- **ADR-0001 (`0001-pure-core-no-framework-imports.md`):** Domain logic and validation live in
  `Order` and `RefundPolicy` inside `src/app/core/`, using only standard library types.
- **ADR-0002 (`0002-deterministic-gates-and-approval-hashing.md`):** `03-design.md` is SHA-256
  locked after human approval; all `QA-01..QA-08` scenarios must remain traceable.
- **Ubiquitous Language (`CONTEXT.md`):** `Order`, `Money`, `OrderItem`, `OrderStatus`,
  `RefundPolicy`, `RefundRecord`, `DomainError`. Avoid synonyms like `Chargeback` or `Invoice`.

## Findings

1. `Money` enforces matching 3-letter uppercase ISO currencies on arithmetic and raises
   `CurrencyMismatchError` on mismatch.
2. `Order` tracks `paid_at: datetime | None` and `refunds: list[RefundRecord]`, computing
   `refunded_total` and `remaining_refundable` deterministically from `total`.
3. `RefundPolicy` encapsulates the four refund invariants: currency match, refundable status
   (`PAID` or `PARTIALLY_REFUNDED`), time window relative to `paid_at`, and positive amount within
   `remaining_refundable`.
4. `OrderService.refund_order` delegates policy validation to `Order` / `RefundPolicy`, calls
   `PaymentGateway.refund`, records `RefundRecord` with `Clock.now()`, and persists via
   `OrderRepository.save`.
5. `app.supporting.api` maps `OrderNotFoundError` to HTTP `404` and all other `DomainError`
   subclasses to HTTP `409`.
