"""Contract A tests for refund policy rules and HTTP refund endpoint."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.errors import (
    CurrencyMismatchError,
    InvalidStateTransitionError,
    RefundLimitExceededError,
    RefundWindowExpiredError,
)
from app.core.models import Money, Order, OrderItem, OrderStatus, PricingPolicy, RefundPolicy
from app.core.service import OrderService
from app.supporting.api import create_app
from app.supporting.repository import InMemoryOrderRepository, StubPaymentGateway


class FakeClock:
    """Mutable deterministic clock for testing time-window boundaries."""

    def __init__(self, current: datetime) -> None:
        self._current = current

    def now(self) -> datetime:
        return self._current

    def advance(self, delta: timedelta) -> None:
        self._current = self._current + delta


def _make_service(
    start: datetime | None = None,
    window_days: int = 30,
) -> tuple[OrderService, FakeClock, StubPaymentGateway]:
    clock = FakeClock(start or datetime(2026, 1, 1, 12, 0, tzinfo=UTC))
    repo = InMemoryOrderRepository()
    gateway = StubPaymentGateway()
    service = OrderService(
        repo=repo,
        clock=clock,
        gateway=gateway,
        pricing_policy=PricingPolicy(),
        refund_policy=RefundPolicy(window_days=window_days),
    )
    return service, clock, gateway


def _create_paid_order(
    service: OrderService,
    amount_minor: int = 5_000,
    currency: str = "USD",
) -> Order:
    order = service.create_order(
        items=[OrderItem(sku="SKU-1", quantity=1, unit_price=Money(amount_minor, currency))],
        currency=currency,
    )
    return service.pay_order(order.order_id)


def test_full_refund_within_window_succeeds() -> None:
    service, clock, gateway = _make_service()
    paid = _create_paid_order(service, amount_minor=4_000)

    clock.advance(timedelta(days=10))
    refunded = service.refund_order(paid.order_id, Money(4_000, "USD"), reason="customer request")

    assert refunded.status == OrderStatus.REFUNDED
    assert refunded.refunded_total == Money(4_000, "USD")
    assert refunded.remaining_refundable == Money(0, "USD")
    assert len(refunded.refunds) == 1
    assert refunded.refunds[0].reason == "customer request"
    assert len(gateway.refunds) == 1
    assert gateway.refunds[0][0] == paid.payment_reference


def test_partial_refund_reduces_remaining_refundable_amount() -> None:
    service, clock, _gateway = _make_service()
    paid = _create_paid_order(service, amount_minor=5_000)

    clock.advance(timedelta(days=5))
    after_first = service.refund_order(paid.order_id, Money(2_000, "USD"), reason="partial-1")

    assert after_first.status == OrderStatus.PARTIALLY_REFUNDED
    assert after_first.refunded_total == Money(2_000, "USD")
    assert after_first.remaining_refundable == Money(3_000, "USD")

    clock.advance(timedelta(days=5))
    after_second = service.refund_order(paid.order_id, Money(3_000, "USD"), reason="partial-2")

    assert after_second.status == OrderStatus.REFUNDED
    assert after_second.refunded_total == Money(5_000, "USD")
    assert after_second.remaining_refundable == Money(0, "USD")
    assert len(after_second.refunds) == 2


def test_refund_rejected_when_order_not_paid() -> None:
    service, _clock, gateway = _make_service()
    draft = service.create_order(
        items=[OrderItem(sku="SKU-1", quantity=1, unit_price=Money(2_000, "USD"))],
        currency="USD",
    )

    with pytest.raises(InvalidStateTransitionError):
        service.refund_order(draft.order_id, Money(1_000, "USD"), reason="not paid")

    assert gateway.refunds == []


def test_refund_rejected_when_amount_exceeds_remaining() -> None:
    service, _clock, gateway = _make_service()
    paid = _create_paid_order(service, amount_minor=5_000)
    service.refund_order(paid.order_id, Money(3_000, "USD"), reason="partial")

    with pytest.raises(RefundLimitExceededError):
        service.refund_order(paid.order_id, Money(2_001, "USD"), reason="too much")

    with pytest.raises(RefundLimitExceededError):
        service.refund_order(paid.order_id, Money(0, "USD"), reason="zero")

    assert len(gateway.refunds) == 1


def test_refund_rejected_on_currency_mismatch() -> None:
    service, _clock, gateway = _make_service()
    paid = _create_paid_order(service, amount_minor=5_000, currency="USD")

    with pytest.raises(CurrencyMismatchError):
        service.refund_order(paid.order_id, Money(1_000, "EUR"), reason="wrong currency")

    assert gateway.refunds == []


def test_refund_rejected_after_window_expired() -> None:
    service, clock, gateway = _make_service(window_days=30)
    paid = _create_paid_order(service, amount_minor=5_000)

    clock.advance(timedelta(days=30, seconds=1))

    with pytest.raises(RefundWindowExpiredError):
        service.refund_order(paid.order_id, Money(1_000, "USD"), reason="too late")

    assert gateway.refunds == []


def test_api_refund_endpoint_returns_200_and_updates_status() -> None:
    service, _clock, _gateway = _make_service()
    client = TestClient(create_app(service=service))

    create_resp = client.post(
        "/orders",
        json={
            "currency": "USD",
            "items": [{"sku": "BOOK-1", "quantity": 2, "unit_price_minor": 1_500}],
        },
    )
    assert create_resp.status_code == 201
    order_id = create_resp.json()["order_id"]

    pay_resp = client.post(f"/orders/{order_id}/pay")
    assert pay_resp.status_code == 200
    assert pay_resp.json()["status"] == "PAID"

    refund_resp = client.post(
        f"/orders/{order_id}/refund",
        json={"amount_minor": 1_000, "currency": "USD", "reason": "damaged"},
    )
    assert refund_resp.status_code == 200
    body = refund_resp.json()
    assert body["status"] == "PARTIALLY_REFUNDED"
    assert body["refunded_minor"] == 1_000
    assert body["remaining_refundable_minor"] == 2_000
    assert len(body["refunds"]) == 1
    assert body["refunds"][0]["reason"] == "damaged"


def test_api_refund_endpoint_maps_domain_error_to_409() -> None:
    service, _clock, _gateway = _make_service()
    client = TestClient(create_app(service=service))

    create_resp = client.post(
        "/orders",
        json={
            "currency": "USD",
            "items": [{"sku": "BOOK-1", "quantity": 1, "unit_price_minor": 2_000}],
        },
    )
    assert create_resp.status_code == 201
    order_id = create_resp.json()["order_id"]

    refund_resp = client.post(
        f"/orders/{order_id}/refund",
        json={"amount_minor": 1_000, "currency": "USD", "reason": "unpaid"},
    )
    assert refund_resp.status_code == 409
    assert "detail" in refund_resp.json()
