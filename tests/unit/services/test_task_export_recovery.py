from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from roadlabel.dto import ExportRequestDTO, TaskDTO
from roadlabel.services.events import EventBus
from roadlabel.services.export_service import ExportService
from roadlabel.services.recovery_service import RecoveryService
from roadlabel.services.task_service import CreateTaskCommand, ItemRunResult, TaskService


class QueueScheduler:
    def __init__(self): self.callbacks = []
    def submit(self, callback): self.callbacks.append(callback)
    def run_all(self):
        while self.callbacks: self.callbacks.pop(0)()


class TaskStore:
    def __init__(self):
        self.tasks = {}; self.items = {}; self.meta = {}; self.unknown = set(); self.retry_pending = set()

    def create(self, task, items, metadata):
        task = task.model_copy(update={"items": tuple(items)})
        self.tasks[task.id] = task; self.meta[task.id] = metadata
        self.items.update({item.id: item for item in items})
        return task

    def get(self, task_id): return self.tasks.get(task_id)

    def update_task_status(self, task_id, expected, new_status):
        task = self.tasks.get(task_id)
        if not task or task.status not in expected: return None
        task = task.model_copy(update={"status": new_status})
        self.tasks[task_id] = task
        return task

    def claim_next(self, task_id):
        for item in self.items.values():
            if item.task_id == task_id and item.status in {"queued", "retry_pending"}:
                claimed = item.model_copy(update={"status": "processing", "attempt_count": item.attempt_count + 1})
                self.items[item.id] = claimed
                return claimed
        return None

    def complete_item(self, item_id, result):
        item = self.items[item_id].model_copy(update={"status": "completed"})
        self.items[item_id] = item
        task = self.tasks[item.task_id]
        task = task.model_copy(update={"completed_count": task.completed_count + 1, "review_count": task.review_count + int(result.review_required)})
        self.tasks[task.id] = task
        return task

    def fail_item(self, item_id, error_code):
        item = self.items[item_id].model_copy(update={"status": "failed", "error_code": error_code})
        self.items[item_id] = item
        task = self.tasks[item.task_id].model_copy(update={"failed_count": self.tasks[item.task_id].failed_count + 1})
        self.tasks[task.id] = task
        return task

    def retry_items(self, task_id, item_ids):
        count = 0
        for item_id in item_ids:
            if self.items[item_id].status == "failed":
                self.items[item_id] = self.items[item_id].model_copy(update={"status": "retry_pending"}); count += 1
        return count

    def skip_item(self, item_id): return None
    def list(self, filters, offset, limit):
        values = list(self.tasks.values()); return values[offset:offset+limit], len(values)
    def metadata(self, task_id): return self.meta[task_id]
    def recover_processing(self): return [item.id for item in self.items.values() if item.status == "processing"]
    def has_unknown_submitted_request(self, item_id): return item_id in self.unknown
    def mark_retry_pending(self, item_id): self.retry_pending.add(item_id); self.items[item_id] = self.items[item_id].model_copy(update={"status": "retry_pending"})


class Runner:
    def __init__(self, confirmed=()): self.confirmed = set(confirmed); self.calls = []
    def is_human_confirmed(self, image_id): return image_id in self.confirmed
    def process(self, task, item): self.calls.append(item.id); return ItemRunResult("completed")


def command(images):
    return CreateTaskCommand("project", "batch_annotation", "policy", "profile", images)


def test_task_persists_before_schedule_and_pause_stops_claiming() -> None:
    store, scheduler, runner = TaskStore(), QueueScheduler(), Runner()
    service = TaskService(store, runner, scheduler, EventBus())
    task = service.create_task(command(["image-1"])).value
    service.start_task(task.id)
    assert store.get(task.id).status == "running"
    assert runner.calls == []
    service.pause_task(task.id)
    scheduler.run_all()
    assert runner.calls == []


def test_task_protects_confirmed_human_result_and_completes_once() -> None:
    store, scheduler, runner = TaskStore(), QueueScheduler(), Runner({"image-1"})
    service = TaskService(store, runner, scheduler, EventBus())
    task = service.create_task(command(["image-1", "image-2", "image-2"])).value
    service.start_task(task.id); scheduler.run_all()
    completed = store.get(task.id)
    assert completed.status == "completed"
    assert completed.total_count == 2
    assert completed.completed_count == 2
    assert completed.review_count == 1
    assert len(runner.calls) == 1


def test_recovery_quarantines_unknown_submitted_request() -> None:
    store, scheduler = TaskStore(), QueueScheduler()
    service = TaskService(store, Runner(), scheduler, EventBus())
    task = service.create_task(command(["safe", "unknown"])).value
    first, second = task.items
    store.items[first.id] = first.model_copy(update={"status": "processing"})
    store.items[second.id] = second.model_copy(update={"status": "processing"})
    store.unknown.add(second.id)
    result = service.recover_interrupted_items()
    assert result.value == {"retry_pending": 1, "quarantined": 1}
    assert first.id in store.retry_pending and second.id not in store.retry_pending


@dataclass
class Snapshot:
    image_count: int


class ExportStore:
    def __init__(self): self.records = {}; self.snapshot = Snapshot(2); self.snapshot_calls = 0
    def create_snapshot(self, request): self.snapshot_calls += 1; return self.snapshot
    def save_record(self, report): self.records[report.export_id] = report
    def get_record(self, export_id): return self.records.get(export_id)


class Exporter:
    def __init__(self): self.received = None
    def export(self, snapshot, target, *, cancelled):
        self.received = snapshot
        (target / "data.txt").write_text("done", encoding="utf-8")
        return type("Result", (), {"exported_images": snapshot.image_count, "skipped_images": 0, "warnings": ()})()


def test_export_uses_frozen_snapshot_and_atomic_target(tmp_path: Path) -> None:
    store, exporter, scheduler = ExportStore(), Exporter(), QueueScheduler()
    service = ExportService(store, exporter, scheduler, EventBus())
    target = tmp_path / "dataset"
    request = ExportRequestDTO(project_id="project", target_path=str(target), formats=("yolo",))
    operation = service.start_export(request).value
    store.snapshot = Snapshot(99)
    scheduler.run_all()
    report = service.get_export_record(operation.operation_id).value
    assert report.status == "completed" and report.exported_images == 2
    assert exporter.received.image_count == 2
    assert (target / "data.txt").read_text(encoding="utf-8") == "done"


class Probe:
    def unclean_shutdown(self): return True
    def running_task_ids(self): return ["task"]
    def uncommitted_draft_ids(self): return []
    def temporary_export_paths(self): return ["temp"]
    def database_integrity(self): return True, "ok"
    def missing_image_ids(self): return []


def test_recovery_only_returns_options() -> None:
    result = RecoveryService(Probe()).assess_startup()
    assert result.value.needs_attention
    assert {option.code for option in result.value.options} == {"RECOVERY_UNCLEAN_SHUTDOWN", "RECOVERY_TASKS", "RECOVERY_EXPORTS"}
    assert next(item for item in result.value.options if item.code == "RECOVERY_EXPORTS").destructive
