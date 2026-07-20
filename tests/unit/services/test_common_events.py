from __future__ import annotations

import pytest

from roadlabel.services.common import ServiceResult, unexpected_error
from roadlabel.services.events import EventBus, ServiceEvent


def test_service_result_requires_one_outcome() -> None:
    assert ServiceResult.success(None).ok
    with pytest.raises(ValueError):
        ServiceResult(value=True, error=unexpected_error("TASK", operation="x"))


def test_unexpected_error_never_contains_adapter_exception() -> None:
    error = unexpected_error("MODEL", operation="connection_test")
    assert error.code == "MODEL_INTERNAL"
    assert "secret-value" not in error.model_dump_json()


def test_event_bus_can_unsubscribe() -> None:
    bus = EventBus()
    seen: list[str] = []
    unsubscribe = bus.subscribe("TaskProgressed", lambda event: seen.append(event.name))
    bus.publish(ServiceEvent("TaskProgressed"))
    unsubscribe()
    bus.publish(ServiceEvent("TaskProgressed"))
    assert seen == ["TaskProgressed"]
