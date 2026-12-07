"""Unit tests for core domain models, policies, and OrderService edge cases."""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta

import pytest

from app.core.errors import (
    CurrencyMismatchError,
    DomainError,
    InvalidQuantityError,
    InvalidStateTransitionError,
    OrderNotFoundError,
)
from app.core.models import (
    Money,
    Order,
    OrderItem,
    OrderStatus,
    PricingPolicy,
    RefundPolicy,
    RefundRecord,
)
from app.core.service import OrderService
from app.supporting.repository import InMemoryOrderRepository, StubPaymentGateway


class StepClock:
    """Simple clock advancing optionally."""

    def __init__(self, current: datetime) -> None:
        self.current = current

    def now(self) -> datetime:
        return self.current


def test_money_validation_and_arithmetic() -> None:
    zero = Money.zero("USD")
    assert zero == Money(0, "USD")
    assert Money(100, "USD") + Money(50, "USD") == Money(150, "USD")
    assert Money(100, "USD") - Money(40, "USD") == Money(60, "USD")
    assert Money(100, "USD") - Money(100, "USD") == Money(0, "USD")

    with pytest.raises(DomainError, match="non-negative"):
        Money(-1, "USD")

    for bad_currency in ("US", "USDD", "US1", "usd", "ÄÖÜ"):
        with pytest.raises(DomainError):
            Money(10, bad_currency)

    with pytest.raises(CurrencyMismatchError):
        _ = Money(10, "USD") + Money(10, "EUR")

    with pytest.raises(CurrencyMismatchError):
        _ = Money(10, "USD") - Money(5, "EUR")


def test_order_item_validation() -> None:
    item = OrderItem(sku="SKU-A", quantity=3, unit_price=Money(250, "USD"))
    assert item.line_total == Money(750, "USD")

    with pytest.raises(DomainError, match="sku"):
        OrderItem(sku="   ", quantity=1, unit_price=Money(100, "USD"))

    for bad_qty in (0, -2):
        with pytest.raises(InvalidQuantityError):
            OrderItem(sku="SKU-A", quantity=bad_qty, unit_price=Money(100, "USD"))


def test_pricing_policy_tiers_and_cap() -> None:
    policy = PricingPolicy()
    assert policy.calculate_total(Money(9_999, "USD")) == Money(9_999, "USD")
    assert policy.calculate_discount(Money(10_000, "USD")) == Money(500, "USD")
    assert policy.calculate_discount(Money(10_010, "USD")) == Money(500, "USD")
    assert policy.calculate_total(Money(10_000, "USD")) == Money(9_500, "USD")
    assert policy.calculate_discount(Money(50_000, "USD")) == Money(5_000, "USD")
    assert policy.calculate_discount(Money(200_000, "USD")) == Money(10_000, "USD")
    assert policy.calculate_total(Money(200_000, "USD")) == Money(190_000, "USD")

    zero_cap = PricingPolicy(max_discount_minor=0)
    assert zero_cap.calculate_discount(Money(20_000, "USD")) == Money(0, "USD")

    uncapped = PricingPolicy(tiers=((10_000, 15), (5_000, 10)), max_discount_minor=None)
    assert uncapped.calculate_discount(Money(200_000, "USD")) == Money(30_000, "USD")

    with pytest.raises(DomainError, match="max_discount_minor"):
        PricingPolicy(max_discount_minor=-1)


def test_refund_policy_validation_and_exact_window_boundary() -> None:
    with pytest.raises(DomainError, match="window_days"):
        RefundPolicy(window_days=0)
    with pytest.raises(DomainError, match="window_days"):
        RefundPolicy(window_days=-1)

    one_day_policy = RefundPolicy(window_days=1)
    assert one_day_policy.window_days == 1

    now = datetime(2026, 2, 1, 10, 0, tzinfo=UTC)
    item = OrderItem(sku="SKU-1", quantity=1, unit_price=Money(1_000, "USD"))

    broken_paid = Order(
        order_id="ord-1",
        items=(item,),
        currency="USD",
        subtotal=Money(1_000, "USD"),
        total=Money(1_000, "USD"),
        created_at=now,
        status=OrderStatus.PAID,
        paid_at=None,
    )
    policy = RefundPolicy(window_days=30)
    with pytest.raises(InvalidStateTransitionError, match="paid_at"):
        policy.validate(broken_paid, Money(500, "USD"), now)

    valid_paid = Order(
        order_id="ord-2",
        items=(item,),
        currency="USD",
        subtotal=Money(1_000, "USD"),
        total=Money(1_000, "USD"),
        created_at=now,
        status=OrderStatus.PAID,
        paid_at=now,
    )
    policy.validate(valid_paid, Money(1_000, "USD"), now + timedelta(days=30))


def test_order_invariants_and_state_transitions() -> None:
    now = datetime(2026, 2, 1, 10, 0, tzinfo=UTC)
    usd_item = OrderItem(sku="SKU-1", quantity=1, unit_price=Money(1_000, "USD"))
    eur_item = OrderItem(sku="SKU-2", quantity=1, unit_price=Money(1_000, "EUR"))

    with pytest.raises(DomainError, match="at least one item"):
        Order(
            order_id="ord-empty",
            items=(),
            currency="USD",
            subtotal=Money.zero("USD"),
            total=Money.zero("USD"),
            created_at=now,
        )

    with pytest.raises(CurrencyMismatchError):
        Order(
            order_id="ord-mismatch",
            items=(eur_item,),
            currency="USD",
            subtotal=Money(1_000, "USD"),
            total=Money(1_000, "USD"),
            created_at=now,
        )

    order = Order(
        order_id="ord-3",
        items=(usd_item,),
        currency="USD",
        subtotal=Money(1_000, "USD"),
        total=Money(1_000, "USD"),
        created_at=now,
    )
    order.mark_paid(now, "pay-1")
    with pytest.raises(InvalidStateTransitionError):
        order.mark_paid(now, "pay-2")
    with pytest.raises(InvalidStateTransitionError):
        order.cancel(now)


def test_order_service_lifecycle_and_errors() -> None:
    now = datetime(2026, 3, 1, 8, 0, tzinfo=UTC)
    clock = StepClock(now)
    repo = InMemoryOrderRepository()
    gateway = StubPaymentGateway()
    service = OrderService(repo=repo, clock=clock, gateway=gateway)

    with pytest.raises(DomainError, match="at least one item"):
        service.create_order(items=[], currency="USD")

    with pytest.raises(OrderNotFoundError):
        service.get_order("missing-id")

    order = service.create_order(
        items=[OrderItem(sku="A", quantity=2, unit_price=Money(1_000, "USD"))],
        currency="USD",
    )
    assert order.status == OrderStatus.DRAFT

    paid = service.pay_order(order.order_id)
    assert paid.status == OrderStatus.PAID
    assert len(gateway.charges) == 1

    with pytest.raises(InvalidStateTransitionError):
        service.pay_order(order.order_id)
    assert len(gateway.charges) == 1

    draft2 = service.create_order(
        items=[OrderItem(sku="B", quantity=1, unit_price=Money(500, "USD"))],
        currency="USD",
    )
    cancelled = service.cancel_order(draft2.order_id)
    assert cancelled.status == OrderStatus.CANCELLED
    assert cancelled.cancelled_at == now
    with pytest.raises(InvalidStateTransitionError):
        service.refund_order(cancelled.order_id, Money(100, "USD"))


def test_value_objects_are_immutable_and_min_refund_one_minor_unit() -> None:
    now = datetime(2026, 3, 1, 8, 0, tzinfo=UTC)
    money = Money(100, "USD")
    item = OrderItem(sku="SKU-1", quantity=1, unit_price=money)
    record = RefundRecord(refund_id="ref-1", amount=money, reason="test", created_at=now)
    pricing = PricingPolicy()
    refund_policy = RefundPolicy()

    with pytest.raises(FrozenInstanceError):
        money.amount_minor = 200  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        item.quantity = 2  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        record.reason = "changed"  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        pricing.max_discount_minor = 1  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        refund_policy.window_days = 10  # type: ignore[misc]

    service = OrderService(
        repo=InMemoryOrderRepository(),
        clock=StepClock(now),
        gateway=StubPaymentGateway(),
    )
    order = service.create_order([item], "USD")
    service.pay_order(order.order_id)
    refunded = service.refund_order(order.order_id, Money(1, "USD"), reason="penny")
    assert refunded.refunded_total == Money(1, "USD")
