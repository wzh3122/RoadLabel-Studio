"""Repository protocols consumed by the service layer."""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class ProjectRepository(Protocol):
    def get(self, project_id: str) -> Any | None: ...
    def add(self, project: Any) -> Any: ...


@runtime_checkable
class ModelProfileRepository(Protocol):
    def get(self, profile_id: str) -> Any | None: ...
    def add(self, profile: Any) -> Any: ...
    def activate(self, project_id: str, profile_id: str) -> Any: ...


@runtime_checkable
class PolicyRepository(Protocol):
    def publish(self, project_id: str, version_id: str) -> Any: ...


@runtime_checkable
class ImageRepository(Protocol):
    def get(self, image_id: str) -> Any | None: ...
    def add(self, image: Any) -> Any: ...


@runtime_checkable
class AnnotationRepository(Protocol):
    def save_model_result(self, annotation_set: Any, annotations: list[Any]) -> Any: ...
    def save_human_patch(self, annotation_id: str, expected_version: int, changes: dict[str, Any], *, reason: str | None = None) -> Any: ...


@runtime_checkable
class TaskRepository(Protocol):
    def claim_next(self, task_id: str) -> Any | None: ...


@runtime_checkable
class ReviewRepository(Protocol):
    def list_for_image(self, image_id: str) -> list[Any]: ...


@runtime_checkable
class ExportRepository(Protocol):
    def create_snapshot(self, project_id: str, request: dict[str, Any], target_path: str) -> Any: ...

