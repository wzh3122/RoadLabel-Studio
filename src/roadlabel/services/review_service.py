"""Human review queue workflows with immutable audit records delegated to storage."""

from __future__ import annotations

from typing import Any, Protocol
from roadlabel.dto import ImageAnnotationDTO, ReviewRecordDTO

from .common import Page, ServiceResult, app_error, unexpected_error
from .events import EventBus, ServiceEvent


class ReviewStore(Protocol):
    def queue(self, filters: dict[str, object], offset: int, limit: int) -> tuple[list[ImageAnnotationDTO], int]: ...
    def record(self, image_id: str, action: str, reason: str, actor_type: str, metadata: dict[str, Any]) -> ReviewRecordDTO: ...
    def accept(self, image_id: str, reason: str) -> ImageAnnotationDTO: ...
    def mark(self, image_id: str, action: str, reason: str) -> ImageAnnotationDTO: ...


class ReviewService:
    def __init__(self, store: ReviewStore, events: EventBus) -> None:
        self._store = store
        self._events = events

    def query_risk_queue(self, filters: dict[str, object], page: int = 1, page_size: int = 50) -> ServiceResult[Page[ImageAnnotationDTO]]:
        try:
            items, total = self._store.queue(filters, (page - 1) * page_size, page_size)
            return ServiceResult.success(Page(items=tuple(items), total=total, page=page, page_size=page_size))
        except Exception:
            return ServiceResult.failure(unexpected_error("ANNOTATION", operation="query_review_queue"))

    def accept(self, image_id: str, reason: str, *, actor_type: str = "human") -> ServiceResult[ImageAnnotationDTO]:
        if not reason.strip():
            return ServiceResult.failure(app_error("ANNOTATION_REVIEW_REASON_REQUIRED", "审核操作需要填写原因"))
        try:
            value = self._store.accept(image_id, reason)
            self._store.record(image_id, "accept", reason, actor_type, {})
        except Exception:
            return ServiceResult.failure(unexpected_error("ANNOTATION", operation="accept_review"))
        self._events.publish(ServiceEvent("ReviewQueueChanged", str(image_id), payload={"action": "accept"}))
        return ServiceResult.success(value)

    def mark_uncertain(self, image_id: str, reason: str) -> ServiceResult[ImageAnnotationDTO]:
        return self._mark(image_id, "uncertain", reason)

    def exclude(self, image_id: str, reason: str) -> ServiceResult[ImageAnnotationDTO]:
        return self._mark(image_id, "exclude", reason)

    def request_retry(self, image_id: str, reason: str) -> ServiceResult[ImageAnnotationDTO]:
        return self._mark(image_id, "retry", reason)

    def _mark(self, image_id: str, action: str, reason: str) -> ServiceResult[ImageAnnotationDTO]:
        if not reason.strip():
            return ServiceResult.failure(app_error("ANNOTATION_REVIEW_REASON_REQUIRED", "审核操作需要填写原因"))
        try:
            value = self._store.mark(image_id, action, reason)
            self._store.record(image_id, action, reason, "human", {})
            return ServiceResult.success(value)
        except Exception:
            return ServiceResult.failure(unexpected_error("ANNOTATION", operation=f"review_{action}"))

    def batch_accept_low_risk(self, image_ids: list[str], reason: str) -> ServiceResult[dict[str, int]]:
        accepted = failed = 0
        for image_id in image_ids:
            result = self.accept(image_id, reason)
            if result.ok:
                accepted += 1
            else:
                failed += 1
        return ServiceResult.success({"accepted": accepted, "failed": failed})
