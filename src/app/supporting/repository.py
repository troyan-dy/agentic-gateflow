"""In-memory repository, stub payment gateway, and system clock adapters."""

from __future__ import annotations

from copy import deepcopy
from datetime import UTC, datetime
from itertools import count

from app.core.models import Money, Order


class InMemoryOrderRepository:
    """In-memory OrderRepository implementation backed by a dictionary."""

    def __init__(self) -> None:
        self._orders: dict[str, Order] = {}

    def save(self, order: Order) -> None:
        """Store a deep copy of the order."""
        self._orders[order.order_id] = deepcopy(order)

    def get(self, order_id: str) -> Order | None:
        """Return a deep copy of the order if found, else None."""
        order = self._orders.get(order_id)
        return deepcopy(order) if order is not None else None


class StubPaymentGateway:
    """Deterministic in-memory PaymentGateway stub for local runs and tests."""

    def __init__(self) -> None:
        self._charge_seq = count(1)
        self._refund_seq = count(1)
        self.charges: list[tuple[str, Money]] = []
        self.refunds: list[tuple[str, Money, str]] = []

    def charge(self, order_id: str, amount: Money) -> str:
        """Record a charge and return a synthetic payment reference."""
        self.charges.append((order_id, amount))
        return f"pay-{next(self._charge_seq):06d}"

    def refund(self, payment_reference: str, amount: Money, reason: str) -> str:
        """Record a refund and return a synthetic refund ID."""
        self.refunds.append((payment_reference, amount, reason))
        return f"ref-{next(self._refund_seq):06d}"


class SystemClock:
    """Clock adapter returning the current UTC timestamp."""

    def now(self) -> datetime:
        """Return the current timezone-aware UTC datetime."""
        return datetime.now(UTC)
