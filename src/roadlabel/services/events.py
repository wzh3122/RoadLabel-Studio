"""Thread-safe in-process event bus used by long-running services."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from threading import RLock
from typing import Any, Callable


@dataclass(frozen=True, slots=True)
class ServiceEvent:
    name: str
    aggregate_id: str | None = None
    operation_id: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)
    occurred_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


EventHandler = Callable[[ServiceEvent], None]


class EventBus:
    """Publish events synchronously while isolating handler list mutations."""

    def __init__(self) -> None:
        self._handlers: dict[str, list[EventHandler]] = defaultdict(list)
        self._lock = RLock()

    def subscribe(self, name: str, handler: EventHandler) -> Callable[[], None]:
        with self._lock:
            self._handlers[name].append(handler)

        def unsubscribe() -> None:
            with self._lock:
                if handler in self._handlers[name]:
                    self._handlers[name].remove(handler)

        return unsubscribe

    def publish(self, event: ServiceEvent) -> None:
        with self._lock:
            handlers = tuple(self._handlers.get(event.name, ())) + tuple(self._handlers.get("*", ()))
        for handler in handlers:
            handler(event)

