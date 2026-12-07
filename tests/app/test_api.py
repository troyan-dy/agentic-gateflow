"""Integration tests for FastAPI endpoints, middleware, health, and config."""

from __future__ import annotations

import logging

import pytest
from fastapi.testclient import TestClient

from app.generic.config import AppSettings
from app.generic.logging import configure_logging
from app.supporting.api import create_app


def test_health_and_request_id_middleware() -> None:
    client = TestClient(create_app())

    health = client.get("/healthz")
    assert health.status_code == 200
    assert health.json() == {"status": "ok"}
    assert health.headers["X-Request-ID"]

    ready = client.get("/readyz", headers={"X-Request-ID": "req-123"})
    assert ready.status_code == 200
    assert ready.json() == {"status": "ready"}
    assert ready.headers["X-Request-ID"] == "req-123"


def test_order_crud_pay_cancel_and_error_mapping() -> None:
    client = TestClient(create_app())

    missing = client.get("/orders/ord-does-not-exist")
    assert missing.status_code == 404

    created = client.post(
        "/orders",
        json={
            "currency": "USD",
            "items": [{"sku": "ITEM-1", "quantity": 1, "unit_price_minor": 12_000}],
        },
    )
    assert created.status_code == 201
    order = created.json()
    order_id = order["order_id"]
    assert order["subtotal_minor"] == 12_000
    assert order["total_minor"] == 11_400
    assert order["status"] == "DRAFT"

    fetched = client.get(f"/orders/{order_id}")
    assert fetched.status_code == 200
    assert fetched.json()["order_id"] == order_id

    paid = client.post(f"/orders/{order_id}/pay")
    assert paid.status_code == 200
    assert paid.json()["status"] == "PAID"

    double_pay = client.post(f"/orders/{order_id}/pay")
    assert double_pay.status_code == 409

    cancel_paid = client.post(f"/orders/{order_id}/cancel")
    assert cancel_paid.status_code == 409

    draft = client.post(
        "/orders",
        json={
            "currency": "USD",
            "items": [{"sku": "ITEM-2", "quantity": 1, "unit_price_minor": 500}],
        },
    ).json()
    cancelled = client.post(f"/orders/{draft['order_id']}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED"
    assert cancelled.json()["cancelled_at"] is not None


def test_app_settings_from_env_and_logging(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("REFUND_WINDOW_DAYS", "14")

    settings = AppSettings.from_env()
    assert settings.env == "production"
    assert settings.log_level == "DEBUG"
    assert settings.refund_window_days == 14

    logger = configure_logging("WARNING")
    assert logger.level == logging.WARNING
