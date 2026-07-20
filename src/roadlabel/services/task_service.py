"""Persistent-first task state machine and item orchestration."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol
from uuid import uuid4

from roadlabel.dto import TaskDTO, TaskItemDTO

from .common import Page, ServiceResult, app_error, unexpected_error
from .events import EventBus, ServiceEvent
from .ports import Scheduler
from .states import TaskItemStatus, TaskStatus


TASK_TYPES = {"sample_annotation", "batch_annotation", "review_retry", "reannotate", "export", "maintenance"}


@dataclass(frozen=True, slots=True)
class CreateTaskCommand:
    project_id: str
    task_type: str
    policy_version_id: str
    model_profile_id: str
    image_ids: list[str]
    stage: str = "annotation"
    slice_id: str = "full"
    overwrite_confirmed_human: bool = False


@dataclass(frozen=True, slots=True)
class TaskEstimate:
    item_count: int
    estimated_requests: int


@dataclass(frozen=True, slots=True)
class ItemRunResult:
    status: str
    review_required: bool = False
    error_code: str | None = None


class TaskRunner(Protocol):
    def is_human_confirmed(self, image_id: str) -> bool: ...
    def process(self, task: TaskDTO, item: TaskItemDTO) -> ItemRunResult: ...


class TaskStore(Protocol):
    def create(self, task: TaskDTO, items: list[TaskItemDTO], metadata: dict[str, Any]) -> TaskDTO: ...
    def get(self, task_id: str) -> TaskDTO | None: ...
    def update_task_status(self, task_id: str, expected: set[str], new_status: str) -> TaskDTO | None: ...
    def claim_next(self, task_id: str) -> TaskItemDTO | None: ...
    def complete_item(self, item_id: str, result: ItemRunResult) -> TaskDTO: ...
    def fail_item(self, item_id: str, error_code: str) -> TaskDTO: ...
    def retry_items(self, task_id: str, item_ids: list[str]) -> int: ...
    def skip_item(self, item_id: str) -> TaskDTO | None: ...
    def list(self, filters: dict[str, object], offset: int, limit: int) -> tuple[list[TaskDTO], int]: ...
    def metadata(self, task_id: str) -> dict[str, Any]: ...
    def recover_processing(self) -> list[str]: ...
    def has_unknown_submitted_request(self, item_id: str) -> bool: ...
    def mark_retry_pending(self, item_id: str) -> None: ...


class TaskService:
    """Coordinate task transitions; actual stages are delegated to a runner."""

    def __init__(
        self,
        store: TaskStore,
        runner: TaskRunner | None = None,
        scheduler: Scheduler | None = None,
        events: EventBus | None = None,
    ) -> None:
        self._store = store
        self._runner = runner
        self._scheduler = scheduler
        self._events = events or EventBus()
        self._legacy_status: dict[str, str] = {}

    def estimate_task(self, command: CreateTaskCommand) -> ServiceResult[TaskEstimate]:
        unique = len(set(command.image_ids))
        return ServiceResult.success(TaskEstimate(unique, unique))

    def create_task(
        self,
        command: CreateTaskCommand | str,
        task_type: str | None = None,
        image_ids: list[str] | None = None,
    ) -> ServiceResult[TaskDTO] | Any:
        if isinstance(command, str):
            return self._create_legacy_task(command, task_type, image_ids)
        if command.task_type not in TASK_TYPES:
            return ServiceResult.failure(app_error("TASK_TYPE_INVALID", "任务类型无效"))
        image_ids = list(dict.fromkeys(command.image_ids))
        if not image_ids:
            return ServiceResult.failure(app_error("TASK_EMPTY", "任务没有可处理图片"))
        if command.overwrite_confirmed_human:
            return ServiceResult.failure(
                app_error(
                    "TASK_MANUAL_OVERWRITE_CONFIRMATION_REQUIRED",
                    "覆盖已确认人工标注需要独立二次确认流程",
                    recoverable=True,
                )
            )
        task_id = str(uuid4())
        task = TaskDTO(
            id=task_id,
            project_id=command.project_id,
            task_type=command.task_type,
            status=TaskStatus.CREATED,
            policy_version_id=command.policy_version_id,
            model_profile_id=command.model_profile_id,
            total_count=len(image_ids),
            completed_count=0,
            failed_count=0,
            review_count=0,
        )
        items = [
            TaskItemDTO(
                id=str(uuid4()),
                task_id=task_id,
                image_id=image_id,
                stage=command.stage,
                status=TaskItemStatus.QUEUED,
                attempt_count=0,
                idempotency_key=f"{task_id}:{image_id}:{command.slice_id}:{command.stage}",
            )
            for image_id in image_ids
        ]
        try:
            saved = self._store.create(task, items, {"overwrite_confirmed_human": False})
        except Exception:
            return ServiceResult.failure(unexpected_error("TASK", operation="create_task"))
        self._events.publish(ServiceEvent("TaskProgressed", str(saved.id), payload={"status": saved.status}))
        return ServiceResult.success(saved)

    def _create_legacy_task(self, project_id: str, task_type: str | None, image_ids: list[str] | None) -> Any:
        from roadlabel.domain.dto import TaskDTO as LegacyTaskDTO, TaskItemDTO as LegacyTaskItemDTO

        if task_type not in TASK_TYPES:
            raise ValueError("invalid task type")
        task_id = str(uuid4())
        unique_images = list(dict.fromkeys(image_ids or []))
        items = [
            LegacyTaskItemDTO(
                id=str(uuid4()), task_id=task_id, image_id=image_id,
                idempotency_key=f"{task_id}:{image_id}:full:annotation",
            )
            for image_id in unique_images
        ]
        task = LegacyTaskDTO(id=task_id, project_id=project_id, task_type=task_type, items=items)
        saved = self._store.create_task(task)
        self._legacy_status[task_id] = str(saved.status)
        return saved

    def transition(self, task_id: str, target: Any) -> None:
        """Compatibility state transition for the initial SQLite adapter."""

        target_value = str(target)
        current = self._legacy_status.get(task_id, "created")
        allowed = {
            "created": {"queued"}, "queued": {"running", "cancelled"},
            "running": {"paused", "completed", "cancelled"}, "paused": {"running", "cancelled"},
        }
        if target_value not in allowed.get(current, set()):
            raise ValueError(f"invalid task transition: {current} -> {target_value}")
        self._store.set_task_status(task_id, target)
        self._legacy_status[task_id] = target_value

    def claim_next(self, task_id: str) -> Any | None:
        if self._legacy_status.get(task_id) != "running":
            return None
        return self._store.claim_next_item(task_id)

    def recover(self) -> int:
        return int(self._store.recover_processing_items())

    def start_task(self, task_id: str) -> ServiceResult[TaskDTO]:
        queued = self._transition(task_id, {TaskStatus.CREATED.value}, TaskStatus.QUEUED)
        if not queued.ok:
            return queued
        running = self._transition(task_id, {TaskStatus.QUEUED.value}, TaskStatus.RUNNING)
        if running.ok and self._scheduler is not None:
            self._scheduler.submit(lambda: self._drain(task_id))
        return running

    def pause_task(self, task_id: str) -> ServiceResult[TaskDTO]:
        return self._transition(task_id, {TaskStatus.RUNNING.value}, TaskStatus.PAUSED)

    def resume_task(self, task_id: str) -> ServiceResult[TaskDTO]:
        result = self._transition(task_id, {TaskStatus.PAUSED.value}, TaskStatus.RUNNING)
        if result.ok and self._scheduler is not None:
            self._scheduler.submit(lambda: self._drain(task_id))
        return result

    def cancel_task(self, task_id: str) -> ServiceResult[TaskDTO]:
        return self._transition(
            task_id,
            {TaskStatus.CREATED.value, TaskStatus.QUEUED.value, TaskStatus.RUNNING.value, TaskStatus.PAUSED.value},
            TaskStatus.CANCELLED,
        )

    def _transition(self, task_id: str, expected: set[str], target: TaskStatus) -> ServiceResult[TaskDTO]:
        try:
            updated = self._store.update_task_status(task_id, expected, target.value)
        except Exception:
            return ServiceResult.failure(unexpected_error("TASK", operation="transition"))
        if updated is None:
            return ServiceResult.failure(
                app_error("TASK_STATE_CONFLICT", "任务状态已变化", recoverable=True, suggested_action="请刷新任务状态")
            )
        self._events.publish(ServiceEvent("TaskProgressed", str(task_id), payload={"status": target.value}))
        return ServiceResult.success(updated)

    def _drain(self, task_id: str) -> None:
        if self._runner is None:
            return
        while True:
            task = self._store.get(task_id)
            if task is None or task.status != TaskStatus.RUNNING:
                return
            item = self._store.claim_next(task_id)
            if item is None:
                final = TaskStatus.COMPLETED_WITH_ERRORS if task.failed_count else TaskStatus.COMPLETED
                self._transition(task_id, {TaskStatus.RUNNING.value}, final)
                return
            if self._runner.is_human_confirmed(item.image_id) and not self._store.metadata(task_id).get("overwrite_confirmed_human"):
                updated = self._store.complete_item(item.id, ItemRunResult("skipped_manual", review_required=True))
                self._publish_progress(updated)
                continue
            try:
                result = self._runner.process(task, item)
                updated = self._store.complete_item(item.id, result)
            except Exception:
                updated = self._store.fail_item(item.id, "TASK_ITEM_FAILED")
            self._publish_progress(updated)

    def _publish_progress(self, task: TaskDTO) -> None:
        self._events.publish(
            ServiceEvent(
                "TaskProgressed",
                str(task.id),
                payload={
                    "status": task.status,
                    "completed": task.completed_count,
                    "failed": task.failed_count,
                    "total": task.total_count,
                },
            )
        )

    def retry_items(self, task_id: str, item_ids: list[str]) -> ServiceResult[int]:
        task = self._store.get(task_id)
        if task is None or task.status not in {TaskStatus.PAUSED, TaskStatus.COMPLETED_WITH_ERRORS, TaskStatus.FAILED}:
            return ServiceResult.failure(app_error("TASK_RETRY_STATE_INVALID", "当前任务状态不能重试"))
        try:
            return ServiceResult.success(self._store.retry_items(task_id, item_ids))
        except Exception:
            return ServiceResult.failure(unexpected_error("TASK", operation="retry_items"))

    def skip_item(self, task_item_id: str) -> ServiceResult[TaskDTO]:
        try:
            task = self._store.skip_item(task_item_id)
        except Exception:
            return ServiceResult.failure(unexpected_error("TASK", operation="skip_item"))
        return ServiceResult.success(task) if task else ServiceResult.failure(app_error("TASK_ITEM_NOT_SKIPPABLE", "任务项不能跳过"))

    def get_task(self, task_id: str) -> ServiceResult[TaskDTO]:
        task = self._store.get(task_id)
        return ServiceResult.success(task) if task else ServiceResult.failure(app_error("TASK_NOT_FOUND", "任务不存在"))

    def list_tasks(self, filters: dict[str, object], page: int = 1, page_size: int = 50) -> ServiceResult[Page[TaskDTO]]:
        if page < 1 or page_size < 1:
            return ServiceResult.failure(app_error("TASK_PAGE_INVALID", "分页参数无效"))
        try:
            items, total = self._store.list(filters, (page - 1) * page_size, page_size)
            return ServiceResult.success(Page(items=tuple(items), total=total, page=page, page_size=page_size))
        except Exception:
            return ServiceResult.failure(unexpected_error("TASK", operation="list_tasks"))

    def recover_interrupted_items(self) -> ServiceResult[dict[str, int]]:
        """Quarantine unknown submitted requests; mark safe items retry-pending."""

        quarantined = retry_pending = 0
        try:
            for item_id in self._store.recover_processing():
                if self._store.has_unknown_submitted_request(item_id):
                    quarantined += 1
                    continue
                self._store.mark_retry_pending(item_id)
                retry_pending += 1
        except Exception:
            return ServiceResult.failure(unexpected_error("TASK", operation="recover_interrupted_items"))
        return ServiceResult.success({"retry_pending": retry_pending, "quarantined": quarantined})
