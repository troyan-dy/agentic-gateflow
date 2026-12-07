# QA Check: Order Refund Policy (`example-refund-policy`)

## Traceability Matrix

| Scenario | Pytest Node ID | Status |
| --- | --- | --- |
| QA-01 | `tests/app/test_refund_policy.py::test_full_refund_within_window_succeeds` | PASS |
| QA-02 | `tests/app/test_refund_policy.py::test_partial_refund_reduces_remaining_refundable_amount` | PASS |
| QA-03 | `tests/app/test_refund_policy.py::test_refund_rejected_when_order_not_paid` | PASS |
| QA-04 | `tests/app/test_refund_policy.py::test_refund_rejected_when_amount_exceeds_remaining` | PASS |
| QA-05 | `tests/app/test_refund_policy.py::test_refund_rejected_on_currency_mismatch` | PASS |
| QA-06 | `tests/app/test_refund_policy.py::test_refund_rejected_after_window_expired` | PASS |
| QA-07 | `tests/app/test_refund_policy.py::test_api_refund_endpoint_returns_200_and_updates_status` | PASS |
| QA-08 | `tests/app/test_refund_policy.py::test_api_refund_endpoint_maps_domain_error_to_409` | PASS |

## Verification Summary

- All 8 scenarios (`QA-01`..`QA-08`) from `04-qa-plan.md` are mapped 1:1 to Contract A pytest
  node IDs in `tests/app/test_refund_policy.py`.
- No scenarios skipped or dropped.
- Design SHA-256 lock and `src/app/core/` pure-Python architecture constraints preserved.
