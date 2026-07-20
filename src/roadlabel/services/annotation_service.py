"""Optimistic manual annotation editing and history."""

from __future__ import annotations

from typing import Any, Protocol
from roadlabel.dto import ImageAnnotationDTO

from .common import ServiceResult, app_error, unexpected_error
from .events import EventBus, ServiceEvent


class AnnotationVersionConflict(Exception):
    """Raised by an adapter when expected_version is stale."""


class AnnotationStore(Protocol):
    def current(self, image_id: str) -> ImageAnnotationDTO | None: ...
    def history(self, image_id: str) -> list[ImageAnnotationDTO]: ...
    def apply_patch(self, image_id: str, expected_version: int, patch: dict[str, Any], reason: str) -> ImageAnnotationDTO: ...
    def undo(self, image_id: str, expected_version: int) -> ImageAnnotationDTO: ...
    def redo(self, image_id: str, expected_version: int) -> ImageAnnotationDTO: ...
    def confirm(self, image_id: str, expected_version: int) -> ImageAnnotationDTO: ...


class AnnotationService:
    def __init__(self, store: AnnotationStore | None = None, events: EventBus | None = None) -> None:
        self._store = store
        self._events = events or EventBus()
        self._legacy_active: dict[str, Any] = {}

    def save_candidate(self, annotation: Any) -> bool:
        """Store an in-memory candidate unless a confirmed human result is active."""

        active = self._legacy_active.get(annotation.image_id)
        if active is not None and str(active.source) == "human" and str(active.review_status) == "confirmed":
            return False
        self._legacy_active[annotation.image_id] = annotation
        return True

    def confirm_human(self, annotation: Any, *, expected_version: int) -> Any:
        active = self._legacy_active.get(annotation.image_id)
        if active is None or active.version != expected_version:
            raise AnnotationVersionConflict(annotation.image_id)
        confirmed = active.model_copy(
            update={"source": "human", "review_status": "confirmed", "version": expected_version + 1}, deep=True
        )
        self._legacy_active[annotation.image_id] = confirmed
        return confirmed

    def get_active(self, image_id: str) -> Any | None:
        return self._legacy_active.get(image_id)

    def get_current(self, image_id: str) -> ServiceResult[ImageAnnotationDTO]:
        if self._store is None:
            annotation = self._legacy_active.get(image_id)
        else:
            annotation = self._store.current(image_id)
        return ServiceResult.success(annotation) if annotation else ServiceResult.failure(app_error("ANNOTATION_NOT_FOUND", "标注不存在"))

    def get_history(self, image_id: str) -> ServiceResult[list[ImageAnnotationDTO]]:
        try:
            if self._store is None:
                return ServiceResult.success([])
            return ServiceResult.success(self._store.history(image_id))
        except Exception:
            return ServiceResult.failure(unexpected_error("ANNOTATION", operation="get_history"))

    def save_human_patch(
        self, image_id: str, expected_version: int, patch: dict[str, Any], *, reason: str
    ) -> ServiceResult[ImageAnnotationDTO]:
        if not reason.strip():
            return ServiceResult.failure(app_error("ANNOTATION_REASON_REQUIRED", "人工编辑需要记录原因"))
        return self._mutate("patch", image_id, expected_version, patch=patch, reason=reason)

    def add_object(self, image_id: str, expected_version: int, obj: dict[str, Any], reason: str) -> ServiceResult[ImageAnnotationDTO]:
        return self.save_human_patch(image_id, expected_version, {"add_objects": [obj]}, reason=reason)

    def update_object(self, image_id: str, expected_version: int, object_id: str, changes: dict[str, Any], reason: str) -> ServiceResult[ImageAnnotationDTO]:
        return self.save_human_patch(image_id, expected_version, {"update_objects": {str(object_id): changes}}, reason=reason)

    def delete_object(self, image_id: str, expected_version: int, object_id: str, reason: str) -> ServiceResult[ImageAnnotationDTO]:
        return self.save_human_patch(image_id, expected_version, {"delete_objects": [str(object_id)]}, reason=reason)

    def lock_object(self, image_id: str, expected_version: int, object_id: str, locked: bool, reason: str) -> ServiceResult[ImageAnnotationDTO]:
        return self.update_object(image_id, expected_version, object_id, {"locked": locked}, reason)

    def update_image_attributes(self, image_id: str, expected_version: int, attributes: dict[str, Any], reason: str) -> ServiceResult[ImageAnnotationDTO]:
        return self.save_human_patch(image_id, expected_version, {"image_attributes": attributes}, reason=reason)

    def undo(self, image_id: str, expected_version: int) -> ServiceResult[ImageAnnotationDTO]:
        return self._mutate("undo", image_id, expected_version)

    def redo(self, image_id: str, expected_version: int) -> ServiceResult[ImageAnnotationDTO]:
        return self._mutate("redo", image_id, expected_version)

    def confirm_image(self, image_id: str, expected_version: int) -> ServiceResult[ImageAnnotationDTO]:
        return self._mutate("confirm", image_id, expected_version)

    def _mutate(self, action: str, image_id: str, expected_version: int, **kwargs: Any) -> ServiceResult[ImageAnnotationDTO]:
        if self._store is None:
            return ServiceResult.failure(app_error("ANNOTATION_STORE_MISSING", "标注仓储尚未连接"))
        try:
            if action == "patch":
                value = self._store.apply_patch(image_id, expected_version, kwargs["patch"], kwargs["reason"])
            elif action == "undo":
                value = self._store.undo(image_id, expected_version)
            elif action == "redo":
                value = self._store.redo(image_id, expected_version)
            else:
                value = self._store.confirm(image_id, expected_version)
        except AnnotationVersionConflict:
            return ServiceResult.failure(
                app_error(
                    "ANNOTATION_VERSION_CONFLICT",
                    "标注已被其他操作更新",
                    recoverable=True,
                    suggested_action="请刷新后重新应用修改",
                    context={"image_id": str(image_id)},
                )
            )
        except Exception:
            return ServiceResult.failure(unexpected_error("ANNOTATION", operation=action))
        self._events.publish(ServiceEvent("AnnotationChanged", str(image_id), payload={"action": action, "version": value.version}))
        return ServiceResult.success(value)
