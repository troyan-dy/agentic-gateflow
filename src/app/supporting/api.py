"""FastAPI application factory and order lifecycle HTTP routes."""

from __future__ import annotations

from fastapi import APIRouter, FastAPI, Request, status
from fastapi.responses import JSONResponse

from app.core.errors import DomainError, OrderNotFoundError
from app.core.models import Money, OrderItem
from app.core.service import OrderService
from app.generic.config import AppSettings
from app.generic.health import router as health_router
from app.generic.logging import RequestIDMiddleware, configure_logging
from app.supporting.repository import InMemoryOrderRepository, StubPaymentGateway, SystemClock
from app.supporting.schemas import CreateOrderRequest, OrderResponse, RefundRequest


def _register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(OrderNotFoundError)
    async def handle_not_found(_request: Request, exc: OrderNotFoundError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content={"detail": str(exc)},
        )

    @app.exception_handler(DomainError)
    async def handle_domain_error(_request: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={"detail": str(exc)},
        )


def _build_orders_router(service: OrderService) -> APIRouter:
    router = APIRouter(prefix="/orders", tags=["orders"])

    @router.post("", response_model=OrderResponse, status_code=status.HTTP_201_CREATED)
    def create_order(payload: CreateOrderRequest) -> OrderResponse:
        items = [
            OrderItem(
                sku=item.sku,
                quantity=item.quantity,
                unit_price=Money(item.unit_price_minor, payload.currency),
            )
            for item in payload.items
        ]
        order = service.create_order(items=items, currency=payload.currency)
        return OrderResponse.from_domain(order)

    @router.get("/{order_id}", response_model=OrderResponse)
    def get_order(order_id: str) -> OrderResponse:
        return OrderResponse.from_domain(service.get_order(order_id))

    @router.post("/{order_id}/pay", response_model=OrderResponse)
    def pay_order(order_id: str) -> OrderResponse:
        return OrderResponse.from_domain(service.pay_order(order_id))

    @router.post("/{order_id}/refund", response_model=OrderResponse)
    def refund_order(order_id: str, payload: RefundRequest) -> OrderResponse:
        amount = Money(payload.amount_minor, payload.currency)
        order = service.refund_order(order_id=order_id, amount=amount, reason=payload.reason)
        return OrderResponse.from_domain(order)

    @router.post("/{order_id}/cancel", response_model=OrderResponse)
    def cancel_order(order_id: str) -> OrderResponse:
        return OrderResponse.from_domain(service.cancel_order(order_id))

    return router


def create_app(service: OrderService | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    settings = AppSettings.from_env()
    configure_logging(settings.log_level)
    resolved_service = (
        service
        if service is not None
        else OrderService(
            repo=InMemoryOrderRepository(),
            clock=SystemClock(),
            gateway=StubPaymentGateway(),
        )
    )
    app = FastAPI(title="agentic-gateflow orders API", version="0.1.0")
    app.add_middleware(RequestIDMiddleware)
    _register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(_build_orders_router(resolved_service))
    return app
