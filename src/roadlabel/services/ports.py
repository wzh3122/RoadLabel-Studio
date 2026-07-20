"""Ports owned by services for unfinished infrastructure and agent modules."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Protocol, Sequence


class UnitOfWork(Protocol):
    def __enter__(self) -> "UnitOfWork": ...
    def __exit__(self, exc_type: object, exc: object, traceback: object) -> bool | None: ...


class SecretVault(Protocol):
    def set(self, reference: str, secret: str) -> None: ...
    def delete(self, reference: str) -> None: ...
    def exists(self, reference: str) -> bool: ...


class ImageInspector(Protocol):
    def inspect(self, path: Path) -> tuple[int, int, str]: ...
    def create_thumbnail(self, source: Path, target: Path) -> None: ...


class Scheduler(Protocol):
    def submit(self, callback: Callable[[], None]) -> None: ...


class CapabilityTester(Protocol):
    def run(self, test_kind: str, profile: Any, *, cancelled: Callable[[], bool]) -> dict[str, Any]: ...


class PolicyCompiler(Protocol):
    def compile_patch(self, draft: Any, message: str, history: Sequence[dict[str, Any]]) -> dict[str, Any]: ...


class Exporter(Protocol):
    def export(self, snapshot: Any, target: Path, *, cancelled: Callable[[], bool]) -> Any: ...

