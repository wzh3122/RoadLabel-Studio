"""Non-destructive startup recovery assessment."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from .common import ServiceResult, unexpected_error


class RecoveryProbe(Protocol):
    def unclean_shutdown(self) -> bool: ...
    def running_task_ids(self) -> list[str]: ...
    def uncommitted_draft_ids(self) -> list[str]: ...
    def temporary_export_paths(self) -> list[str]: ...
    def database_integrity(self) -> tuple[bool, str]: ...
    def missing_image_ids(self) -> list[str]: ...


@dataclass(frozen=True, slots=True)
class RecoveryOption:
    code: str
    summary: str
    destructive: bool = False
    context: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class RecoveryAssessment:
    needs_attention: bool
    options: tuple[RecoveryOption, ...]


class RecoveryService:
    def __init__(self, probe: RecoveryProbe) -> None:
        self._probe = probe

    def assess_startup(self) -> ServiceResult[RecoveryAssessment]:
        """Return choices only; no cleanup or task restart is performed."""

        try:
            options: list[RecoveryOption] = []
            running = self._probe.running_task_ids()
            drafts = self._probe.uncommitted_draft_ids()
            exports = self._probe.temporary_export_paths()
            missing = self._probe.missing_image_ids()
            database_ok, database_detail = self._probe.database_integrity()
            if self._probe.unclean_shutdown():
                options.append(RecoveryOption("RECOVERY_UNCLEAN_SHUTDOWN", "检测到未正常关闭"))
            if running:
                options.append(RecoveryOption("RECOVERY_TASKS", "存在中断任务", context=tuple(running)))
            if drafts:
                options.append(RecoveryOption("RECOVERY_DRAFTS", "存在未提交编辑草稿", context=tuple(drafts)))
            if exports:
                options.append(RecoveryOption("RECOVERY_EXPORTS", "存在临时导出目录", True, tuple(exports)))
            if not database_ok:
                options.append(RecoveryOption("RECOVERY_DATABASE", "数据库完整性异常", context=(database_detail,)))
            if missing:
                options.append(RecoveryOption("RECOVERY_MISSING_IMAGES", "存在缺失图片", context=tuple(missing)))
            return ServiceResult.success(RecoveryAssessment(bool(options), tuple(options)))
        except Exception:
            return ServiceResult.failure(unexpected_error("PROJECT", operation="assess_recovery"))
