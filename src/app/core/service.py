"""Application service orchestrating order lifecycle use cases."""

from __future__ import annotations

from collections.abc import Sequence
from uuid import uuid4

from app.core.errors import DomainError, InvalidStateTransitionError, OrderNotFoundError
from app.core.models import (
    Money,
    Order,
    OrderItem,
    OrderStatus,
    PricingPolicy,
    RefundPolicy,
    RefundRecord,
)
from app.core.ports import Clock, OrderRepository, PaymentGateway


def _sum_items(items: Sequence[OrderItem], currency: str) -> Money:
    if not items:
        raise DomainError("Order must contain at least one item")
    total = Money.zero(currency)
    for item in items:
        total = total + item.line_total
    return total


class OrderService:
    """Use-case service coordinating Order aggregates and external ports."""

    def __init__(
        self,
        repo: OrderRepository,
        clock: Clock,
        gateway: PaymentGateway,
        pricing_policy: PricingPolicy | None = None,
        refund_policy: RefundPolicy | None = None,
    ) -> None:
        self._repo = repo
        self._clock = clock
        self._gateway = gateway
        self._pricing_policy = pricing_policy if pricing_policy is not None else PricingPolicy()
        self._refund_policy = refund_policy if refund_policy is not None else RefundPolicy()

    def create_order(self, items: Sequence[OrderItem], currency: str) -> Order:
        """Create and persist a new draft order."""
        subtotal = _sum_items(items, currency)
        total = self._pricing_policy.calculate_total(subtotal)
        order = Order(
            order_id=f"ord-{uuid4().hex[:12]}",
            items=tuple(items),
            currency=currency,
            subtotal=subtotal,
            total=total,
            created_at=self._clock.now(),
        )
        self._repo.save(order)
        return order

    def get_order(self, order_id: str) -> Order:
        """Fetch an order by ID or raise OrderNotFoundError."""
        order = self._repo.get(order_id)
        if order is None:
            raise OrderNotFoundError(f"Order {order_id!r} not found")
        return order

    def pay_order(self, order_id: str) -> Order:
        """Charge payment and mark a draft order as paid."""
        order = self.get_order(order_id)
        if order.status != OrderStatus.DRAFT:
            raise InvalidStateTransitionError(f"Cannot pay order in status {order.status}")
        payment_ref = self._gateway.charge(order.order_id, order.total)
        order.mark_paid(paid_at=self._clock.now(), payment_reference=payment_ref)
        self._repo.save(order)
        return order

    def refund_order(self, order_id: str, amount: Money, reason: str = "") -> Order:
        """Validate refund rules, invoke the gateway, and record the refund."""
        order = self.get_order(order_id)
        now = self._clock.now()
        self._refund_policy.validate(order, amount, now)
        payment_ref = order.payment_reference or ""
        refund_id = self._gateway.refund(payment_ref, amount, reason)
        record = RefundRecord(
            refund_id=refund_id,
            amount=amount,
            reason=reason,
            created_at=now,
        )
        order.apply_refund(record, self._refund_policy)
        self._repo.save(order)
        return order

    def cancel_order(self, order_id: str) -> Order:
        """Cancel a draft order."""
        order = self.get_order(order_id)
        order.cancel(cancelled_at=self._clock.now())
        self._repo.save(order)
        return order
