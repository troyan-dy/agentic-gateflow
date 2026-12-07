# Enrich: Order Refund Policy (`example-refund-policy`)

## Goal

Implement full and partial refunds for paid `Order` aggregates governed by `RefundPolicy`,
exposing domain operations through `OrderService.refund_order` and HTTP endpoint
`POST /orders/{order_id}/refund`.

## Constraints

- Pure domain core (`src/app/core/`): zero imports from `fastapi`, `starlette`, `pydantic`,
  `uvicorn`, `httpx`, or `app.supporting` (ADR-0001).
- All monetary values use `Money(amount_minor: int, currency: str)` in minor units.
- Refund window defaults to `30` days (`RefundPolicy(window_days=30)`) measured from `paid_at`
  via the injected `Clock` port.
- Core thresholds (`gateflow.toml`): branch coverage >= 95%, CRAP <= 15.0,
  cognitive complexity <= 12, mutation score >= 85%.
- HTTP mapping: `OrderNotFoundError -> 404`, any other `DomainError -> 409`.

## Edge Cases

- Partial refunds: multiple sequential partial refunds up to `remaining_refundable` transition
  `PAID -> PARTIALLY_REFUNDED -> REFUNDED`.
- Refund amount `<= 0` or exceeding `remaining_refundable` raises `RefundLimitExceededError`.
- Currency mismatch between refund `Money` and order currency raises `CurrencyMismatchError`.
- Refund attempted on `DRAFT`, `CANCELLED`, or already `REFUNDED` order raises
  `InvalidStateTransitionError`.
- Refund attempted after `paid_at + timedelta(days=window_days)` raises `RefundWindowExpiredError`.

## DDD Zone

core

## Non-Goals

- Asynchronous payment webhook reconciliation or multi-currency FX conversion.
- Per-item partial return tracking or inventory restocking.
- Automated retry queues for failed gateway refunds.
