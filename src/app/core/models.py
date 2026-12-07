"""Pure domain models and policies for orders and refunds."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum

from app.core.errors import (
    CurrencyMismatchError,
    DomainError,
    InvalidQuantityError,
    InvalidStateTransitionError,
    RefundLimitExceededError,
    RefundWindowExpiredError,
)


def _validate_currency(currency: str) -> None:
    if len(currency) != 3 or not currency.isascii() or not currency.isalpha():
        raise DomainError(f"Invalid currency code: {currency!r}")
    if not currency.isupper():
        raise DomainError(f"Currency code must be uppercase: {currency!r}")


@dataclass(frozen=True)
class Money:
    """Immutable monetary value expressed in minor currency units."""

    amount_minor: int
    currency: str

    def __post_init__(self) -> None:
        if self.amount_minor < 0:
            raise DomainError("Money amount_minor must be non-negative")
        _validate_currency(self.currency)

    @classmethod
    def zero(cls, currency: str) -> Money:
        """Create a zero-value Money instance for the given currency."""
        return cls(amount_minor=0, currency=currency)

    def _require_same_currency(self, other: Money) -> None:
        if self.currency != other.currency:
            raise CurrencyMismatchError(f"Currency mismatch: {self.currency} != {other.currency}")

    def __add__(self, other: Money) -> Money:
        self._require_same_currency(other)
        return Money(self.amount_minor + other.amount_minor, self.currency)

    def __sub__(self, other: Money) -> Money:
        self._require_same_currency(other)
        return Money(self.amount_minor - other.amount_minor, self.currency)


class OrderStatus(StrEnum):
    """Lifecycle states of an order."""

    DRAFT = "DRAFT"
    PAID = "PAID"
    PARTIALLY_REFUNDED = "PARTIALLY_REFUNDED"
    REFUNDED = "REFUNDED"
    CANCELLED = "CANCELLED"


@dataclass(frozen=True)
class OrderItem:
    """Single line item inside an order."""

    sku: str
    quantity: int
    unit_price: Money

    def __post_init__(self) -> None:
        if not self.sku.strip():
            raise DomainError("OrderItem sku must not be empty")
        if self.quantity <= 0:
            raise InvalidQuantityError("OrderItem quantity must be positive")

    @property
    def line_total(self) -> Money:
        """Total monetary value for this line item."""
        return Money(self.unit_price.amount_minor * self.quantity, self.unit_price.currency)


@dataclass(frozen=True)
class RefundRecord:
    """Immutable record of a processed refund."""

    refund_id: str
    amount: Money
    reason: str
    created_at: datetime


@dataclass(frozen=True)
class PricingPolicy:
    """Tiered percentage discount policy with an optional minor-unit cap."""

    tiers: tuple[tuple[int, int], ...] = ((10_000, 5), (50_000, 10))
    max_discount_minor: int | None = 10_000

    def __post_init__(self) -> None:
        if self.max_discount_minor is not None and self.max_discount_minor < 0:
            raise DomainError("max_discount_minor must be non-negative")

    def calculate_discount(self, subtotal: Money) -> Money:
        """Calculate the discount amount for a given subtotal."""
        best_percent = 0
        for threshold_minor, percent in self.tiers:
            if subtotal.amount_minor >= threshold_minor:
                best_percent = max(best_percent, percent)
        raw_discount = (subtotal.amount_minor * best_percent) // 100
        if self.max_discount_minor is not None:
            raw_discount = min(raw_discount, self.max_discount_minor)
        return Money(raw_discount, subtotal.currency)

    def calculate_total(self, subtotal: Money) -> Money:
        """Calculate the net order total after applying the tiered discount."""
        return subtotal - self.calculate_discount(subtotal)


@dataclass(frozen=True)
class RefundPolicy:
    """Domain policy governing when and how much an order can be refunded."""

    window_days: int = 30

    def __post_init__(self) -> None:
        if self.window_days <= 0:
            raise DomainError("window_days must be positive")

    def validate(self, order: Order, amount: Money, now: datetime) -> None:
        """Validate that a refund is allowed under state, currency, window, and limit rules."""
        if order.status not in (OrderStatus.PAID, OrderStatus.PARTIALLY_REFUNDED):
            raise InvalidStateTransitionError(f"Cannot refund order in status {order.status}")
        if order.paid_at is None:
            raise InvalidStateTransitionError("Paid order is missing paid_at timestamp")
        if amount.currency != order.currency:
            raise CurrencyMismatchError(
                f"Refund currency {amount.currency} does not match order currency {order.currency}"
            )
        if now - order.paid_at > timedelta(days=self.window_days):
            raise RefundWindowExpiredError(f"Refund window of {self.window_days} days has expired")
        remaining = order.remaining_refundable.amount_minor
        if amount.amount_minor <= 0 or amount.amount_minor > remaining:
            raise RefundLimitExceededError(
                f"Refund amount {amount.amount_minor} exceeds valid bounds (1..{remaining})"
            )


@dataclass
class Order:
    """Aggregate root representing a customer order and its refund history."""

    order_id: str
    items: tuple[OrderItem, ...]
    currency: str
    subtotal: Money
    total: Money
    created_at: datetime
    status: OrderStatus = OrderStatus.DRAFT
    paid_at: datetime | None = None
    cancelled_at: datetime | None = None
    payment_reference: str | None = None
    refunds: list[RefundRecord] = field(default_factory=list)

    def __post_init__(self) -> None:
        _validate_currency(self.currency)
        if not self.items:
            raise DomainError("Order must contain at least one item")
        for item in self.items:
            if item.unit_price.currency != self.currency:
                raise CurrencyMismatchError(
                    f"Item currency {item.unit_price.currency} != order currency {self.currency}"
                )

    @property
    def refunded_total(self) -> Money:
        """Total amount refunded so far."""
        total_minor = sum(record.amount.amount_minor for record in self.refunds)
        return Money(total_minor, self.currency)

    @property
    def remaining_refundable(self) -> Money:
        """Amount still eligible for refund."""
        return self.total - self.refunded_total

    def mark_paid(self, paid_at: datetime, payment_reference: str) -> None:
        """Transition a draft order to PAID."""
        if self.status != OrderStatus.DRAFT:
            raise InvalidStateTransitionError(f"Cannot pay order in status {self.status}")
        self.status = OrderStatus.PAID
        self.paid_at = paid_at
        self.payment_reference = payment_reference

    def apply_refund(self, record: RefundRecord, policy: RefundPolicy) -> None:
        """Validate and record a refund, updating the order status."""
        policy.validate(self, record.amount, record.created_at)
        self.refunds.append(record)
        if self.remaining_refundable.amount_minor == 0:
            self.status = OrderStatus.REFUNDED
        else:
            self.status = OrderStatus.PARTIALLY_REFUNDED

    def cancel(self, cancelled_at: datetime) -> None:
        """Cancel a draft order."""
        if self.status != OrderStatus.DRAFT:
            raise InvalidStateTransitionError(f"Cannot cancel order in status {self.status}")
        self.status = OrderStatus.CANCELLED
        self.cancelled_at = cancelled_at
