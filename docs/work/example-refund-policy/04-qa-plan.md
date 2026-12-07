# QA Plan: Order Refund Policy (`example-refund-policy`)

## Scenarios

### QA-01 — Full refund within window succeeds `[happy-path]`

- **Precondition:** Order is `PAID` within `window_days` (30 days from `paid_at`).
- **Action:** Call `OrderService.refund_order` with full `total` amount in matching currency.
- **Expected:** `Order.status` becomes `OrderStatus.REFUNDED`, `refunded_total == total`,
  `remaining_refundable.amount_minor == 0`, and `RefundRecord` is appended.

### QA-02 — Partial refund reduces remaining refundable amount `[edge-case]`

- **Precondition:** Order is `PAID` with `total` > 0 within window.
- **Action:** Issue a partial refund less than `total`, followed by querying `remaining_refundable`.
- **Expected:** `Order.status` becomes `OrderStatus.PARTIALLY_REFUNDED`, `remaining_refundable`
  equals `total - partial_amount`, and a subsequent refund up to the remainder is allowed.

### QA-03 — Refund rejected when order is not paid `[error]`

- **Precondition:** Order is in `DRAFT` (or `CANCELLED` / `REFUNDED`) status.
- **Action:** Attempt `refund_order` on the order.
- **Expected:** Raises `InvalidStateTransitionError`; no `RefundRecord` is recorded and payment
  gateway refund is not invoked.

### QA-04 — Refund rejected when amount exceeds remaining refundable `[error]`

- **Precondition:** Order is `PAID` or `PARTIALLY_REFUNDED`.
- **Action:** Request a refund greater than `remaining_refundable` (or `<= 0` as boundary).
- **Expected:** Raises `RefundLimitExceededError`; `remaining_refundable` remains unchanged.

### QA-05 — Refund rejected on currency mismatch `[error]`

- **Precondition:** Order is `PAID` in `"USD"`.
- **Action:** Request a refund in `"EUR"`.
- **Expected:** Raises `CurrencyMismatchError`; order status and refunds remain unchanged.

### QA-06 — Refund rejected after window expired `[edge-case]`

- **Precondition:** Order was paid more than `window_days` (e.g., 31 days) before `Clock.now()`.
- **Action:** Attempt `refund_order` within valid amount and matching currency.
- **Expected:** Raises `RefundWindowExpiredError`; order stays `PAID`.

### QA-07 — API refund endpoint returns 200 and updates status `[happy-path]`

- **Precondition:** FastAPI app created via `create_app`, order created and paid via API.
- **Action:** `POST /orders/{order_id}/refund` with valid `RefundRequest`.
- **Expected:** Returns HTTP `200` with `OrderResponse` reflecting updated `status` and
  `remaining_refundable_minor`.

### QA-08 — API refund endpoint maps domain error to 409 `[error]`

- **Precondition:** Order exists in `DRAFT` state (or refund exceeds remaining amount).
- **Action:** `POST /orders/{order_id}/refund` triggering a `DomainError`.
- **Expected:** Exception handler returns HTTP `409` with JSON error detail.
