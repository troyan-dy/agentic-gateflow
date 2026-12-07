"""Abstract ports (protocols) for persistence, time, and payment processing."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from app.core.models import Money, Order


class OrderRepository(Protocol):
    """Persistence port for Order aggregates."""

    def save(self, order: Order) -> None:
        """Persist or update an order."""

    def get(self, order_id: str) -> Order | None:
        """Retrieve an order by ID, or None if missing."""


class Clock(Protocol):
    """Time source port returning timezone-aware datetimes."""

    def now(self) -> datetime:
        """Return the current timestamp."""


class PaymentGateway(Protocol):
    """External payment processor port."""

    def charge(self, order_id: str, amount: Money) -> str:
        """Capture payment and return a payment reference."""

    def refund(self, payment_reference: str, amount: Money, reason: str) -> str:
        """Process a refund and return a refund identifier."""
