# Implementation Plan: Order Refund Policy (`example-refund-policy`)

### Task 1: Domain errors, Money, Order, and RefundPolicy (`core`)

- [x] Define `DomainError` hierarchy (`InvalidStateTransitionError`, `CurrencyMismatchError`,
  `RefundLimitExceededError`, `RefundWindowExpiredError`) in `src/app/core/errors.py` (covers `QA-03`, `QA-04`, `QA-05`, `QA-06`).
- [x] Implement `Money`, `RefundRecord`, `RefundPolicy`, and `Order` refund transitions in
  `src/app/core/models.py` keeping cognitive complexity <= 10 (covers `QA-01`, `QA-02`, `QA-03`, `QA-04`, `QA-05`, `QA-06`).
- [x] Verify zero forbidden framework imports in `src/app/core/`.

### Task 2: OrderService refund orchestration (`core` + `supporting`)

- [x] Implement `OrderService.refund_order` using `OrderRepository`, `Clock`, `PaymentGateway`,
  and `RefundPolicy` in `src/app/core/service.py` (covers `QA-01`, `QA-02`, `QA-06`).
- [x] Wire `RefundRequest`, `OrderResponse`, `POST /orders/{order_id}/refund`, and `DomainError -> 409`
  exception handler in `src/app/supporting/schemas.py` and `src/app/supporting/api.py` (covers `QA-07`, `QA-08`).

### Task 3: QA verification and metric gates (`tests/app`)

- [x] Implement Contract A test functions in `tests/app/test_refund_policy.py` covering
  `QA-01`, `QA-02`, `QA-03`, `QA-04`, `QA-05`, `QA-06`, `QA-07`, and `QA-08`.
- [x] Confirm `src/app/core/` branch coverage >= 95%, CRAP <= 15.0, cognitive complexity <= 12,
  and mutation score >= 85%.
