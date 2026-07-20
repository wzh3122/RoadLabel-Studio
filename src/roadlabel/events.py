"""Shared immutable event envelope."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field


def utc_now() -> datetime:
    """Return a timezone-aware UTC timestamp."""

    return datetime.now(timezone.utc)


class DomainEvent(BaseModel):
    """Transport-neutral event emitted across application module boundaries."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: str = Field(default_factory=lambda: str(uuid4()))
    event_type: str = Field(min_length=1)
    occurred_at: datetime = Field(default_factory=utc_now)
    aggregate_id: str | None = None
    payload: dict[str, object] = Field(default_factory=dict)

