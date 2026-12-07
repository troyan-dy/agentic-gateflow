"""Pydantic v2 request and response schemas for the HTTP API."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.core.models import Order, OrderStatus


class OrderItemIn(BaseModel):
    """Input line item payload."""

    sku: str
    quantity: int
    unit_price_minor: int


class CreateOrderRequest(BaseModel):
    """Request payload for creating an order."""

    currency: str = "USD"
    items: list[OrderItemIn]


class RefundRequest(BaseModel):
    """Request payload for refunding a paid order."""

    amount_minor: int
    currency: str
    reason: str = ""


class OrderItemOut(BaseModel):
    """Serialized order line item."""

    sku: str
    quantity: int
    unit_price_minor: int
    currency: str
    line_total_minor: int


class RefundRecordOut(BaseModel):
    """Serialized refund record."""

    refund_id: str
    amount_minor: int
    currency: str
    reason: str
    created_at: datetime


class OrderResponse(BaseModel):
    """Serialized order representation returned by HTTP endpoints."""

    order_id: str
    status: OrderStatus
    currency: str
    subtotal_minor: int
    total_minor: int
    refunded_minor: int
    remaining_refundable_minor: int
    items: list[OrderItemOut] = Field(default_factory=list)
    refunds: list[RefundRecordOut] = Field(default_factory=list)
    created_at: datetime
    paid_at: datetime | None = None
    cancelled_at: datetime | None = None

    @classmethod
    def from_domain(cls, order: Order) -> OrderResponse:
        """Map a domain Order aggregate into an OrderResponse DTO."""
        return cls(
            order_id=order.order_id,
            status=order.status,
            currency=order.currency,
            subtotal_minor=order.subtotal.amount_minor,
            total_minor=order.total.amount_minor,
            refunded_minor=order.refunded_total.amount_minor,
            remaining_refundable_minor=order.remaining_refundable.amount_minor,
            items=[
                OrderItemOut(
                    sku=item.sku,
                    quantity=item.quantity,
                    unit_price_minor=item.unit_price.amount_minor,
                    currency=item.unit_price.currency,
                    line_total_minor=item.line_total.amount_minor,
                )
                for item in order.items
            ],
            refunds=[
                RefundRecordOut(
                    refund_id=refund.refund_id,
                    amount_minor=refund.amount.amount_minor,
                    currency=refund.amount.currency,
                    reason=refund.reason,
                    created_at=refund.created_at,
                )
                for refund in order.refunds
            ],
            created_at=order.created_at,
            paid_at=order.paid_at,
            cancelled_at=order.cancelled_at,
        )
