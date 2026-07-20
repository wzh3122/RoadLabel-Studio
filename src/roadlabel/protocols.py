"""Small infrastructure-neutral protocols shared by modules."""

from __future__ import annotations

from typing import Protocol

from roadlabel.events import DomainEvent


class EventPublisher(Protocol):
    """Publish an immutable application event."""

    def publish(self, event: DomainEvent) -> None: ...


class CancellableOperation(Protocol):
    """Common control surface for non-blocking background operations."""

    def cancel(self) -> None: ...

    @property
    def is_cancelled(self) -> bool: ...

