"""Application configuration loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class AppSettings:
    """Runtime settings for the FastAPI application."""

    env: str = "development"
    log_level: str = "INFO"
    refund_window_days: int = 30

    @classmethod
    def from_env(cls) -> AppSettings:
        """Build settings from environment variables with safe defaults."""
        return cls(
            env=os.environ.get("APP_ENV", "development"),
            log_level=os.environ.get("LOG_LEVEL", "INFO"),
            refund_window_days=int(os.environ.get("REFUND_WINDOW_DAYS", "30")),
        )
