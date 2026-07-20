"""Frozen-snapshot export orchestration with atomic publication."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from typing import Any, Protocol
from uuid import uuid4

from roadlabel.dto import ExportReportDTO, ExportRequestDTO

from .common import OperationRef, ServiceResult, app_error, unexpected_error
from .events import EventBus, ServiceEvent
from .ports import Exporter, Scheduler


class ExportStore(Protocol):
    def create_snapshot(self, request: ExportRequestDTO) -> Any: ...
    def save_record(self, report: ExportReportDTO) -> None: ...
    def get_record(self, export_id: str) -> ExportReportDTO | None: ...


@dataclass(frozen=True, slots=True)
class ValidationReport:
    valid: bool
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ExportEstimate:
    image_count: int
    formats: tuple[str, ...]


class ExportService:
    def __init__(self, store: ExportStore, exporter: Exporter, scheduler: Scheduler, events: EventBus) -> None:
        self._store = store
        self._exporter = exporter
        self._scheduler = scheduler
        self._events = events
        self._cancelled: set[str] = set()
        self._lock = RLock()

    def validate_export(self, request: ExportRequestDTO) -> ServiceResult[ValidationReport]:
        target = Path(request.target_path).expanduser()
        errors: list[str] = []
        if target.exists() and any(target.iterdir() if target.is_dir() else [target]):
            errors.append("target_not_empty")
        if not request.formats:
            errors.append("format_required")
        return ServiceResult.success(ValidationReport(not errors, tuple(errors)))

    def estimate_export(self, request: ExportRequestDTO) -> ServiceResult[ExportEstimate]:
        try:
            snapshot = self._store.create_snapshot(request)
            count = int(getattr(snapshot, "image_count", len(getattr(snapshot, "images", ()))))
            return ServiceResult.success(ExportEstimate(count, tuple(request.formats)))
        except Exception:
            return ServiceResult.failure(unexpected_error("EXPORT", operation="estimate_export"))

    def start_export(self, request: ExportRequestDTO) -> ServiceResult[OperationRef]:
        validation = self.validate_export(request)
        if not validation.value or not validation.value.valid:
            return ServiceResult.failure(
                app_error("EXPORT_VALIDATION_FAILED", "导出校验失败", context={"errors": list(validation.value.errors) if validation.value else []})
            )
        export_id = str(uuid4())
        try:
            snapshot = self._store.create_snapshot(request)
            self._store.save_record(
                ExportReportDTO(export_id=export_id, status="created", exported_images=0, skipped_images=0)
            )
        except Exception:
            return ServiceResult.failure(unexpected_error("EXPORT", operation="create_snapshot"))
        self._scheduler.submit(lambda: self._run_export(export_id, request, snapshot))
        return ServiceResult.success(OperationRef(operation_id=export_id))

    def _run_export(self, export_id: str, request: ExportRequestDTO, snapshot: Any) -> None:
        target = Path(request.target_path).expanduser().resolve()
        temporary = target.parent / f".{target.name}.{export_id}.tmp"
        report: ExportReportDTO
        try:
            temporary.mkdir(parents=True)
            result = self._exporter.export(snapshot, temporary, cancelled=lambda: self._is_cancelled(export_id))
            if self._is_cancelled(export_id):
                report = ExportReportDTO(export_id=export_id, status="cancelled", exported_images=0, skipped_images=0)
            else:
                if target.exists():
                    raise FileExistsError("target appeared during export")
                temporary.replace(target)
                report = ExportReportDTO(
                    export_id=export_id,
                    status="completed",
                    exported_images=int(getattr(result, "exported_images", getattr(snapshot, "image_count", 0))),
                    skipped_images=int(getattr(result, "skipped_images", 0)),
                    warnings=tuple(getattr(result, "warnings", ())),
                    report_path=str(target / "report.json"),
                )
        except Exception:
            report = ExportReportDTO(
                export_id=export_id,
                status="failed",
                exported_images=0,
                skipped_images=0,
                errors=("EXPORT_WRITE_FAILED",),
            )
        finally:
            if temporary.exists():
                shutil.rmtree(temporary, ignore_errors=True)
        self._store.save_record(report)
        self._events.publish(ServiceEvent("ExportProgressed", export_id, export_id, {"status": report.status}))

    def cancel_export(self, operation_id: str) -> ServiceResult[bool]:
        with self._lock:
            self._cancelled.add(operation_id)
        return ServiceResult.success(True)

    def _is_cancelled(self, operation_id: str) -> bool:
        with self._lock:
            return operation_id in self._cancelled

    def get_export_record(self, export_id: str) -> ServiceResult[ExportReportDTO]:
        try:
            report = self._store.get_record(export_id)
        except Exception:
            return ServiceResult.failure(unexpected_error("EXPORT", operation="get_export_record"))
        return ServiceResult.success(report) if report else ServiceResult.failure(app_error("EXPORT_NOT_FOUND", "导出记录不存在"))
