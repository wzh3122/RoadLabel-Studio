"""Presenter coordinating model configuration and asynchronous diagnostics."""

from __future__ import annotations

import asyncio
import copy
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from typing import Any

from .contracts import ModelCenterService
from .models import (
    DIAGNOSTIC_ORDER,
    DiagnosticCardState,
    DiagnosticKind,
    DiagnosticStatus,
    ErrorView,
    ModelCenterState,
    ModelConfigDraft,
    PageStatus,
)
from .redaction import diagnostics_json


StateListener = Callable[[ModelCenterState], None]


class ModelCenterPresenter:
    """Keep service calls and page-state transitions outside Qt click handlers."""

    def __init__(self, service: ModelCenterService, on_change: StateListener | None = None):
        self.service = service
        self.state = ModelCenterState()
        self._on_change = on_change
        self._cancel_requested = False
        self.validate()

    def set_listener(self, listener: StateListener | None) -> None:
        self._on_change = listener

    def _notify(self) -> None:
        if self._on_change:
            self._on_change(copy.deepcopy(self.state))

    def _set_error(self, exc: Exception, action: str) -> None:
        error = getattr(exc, "app_error", None)
        self.state.error = ErrorView(
            code=str(getattr(error, "code", "UI_SERVICE_ERROR")),
            message=str(getattr(error, "message", "操作失败")),
            detail=str(getattr(error, "detail", str(exc))),
            recoverable=bool(getattr(error, "recoverable", True)),
            suggested_action=str(getattr(error, "suggested_action", action)),
            context=dict(getattr(error, "context", {}) or {}),
        )
        self.state.status = PageStatus.ERROR

    async def load(self) -> None:
        self.state.status = PageStatus.LOADING
        self._notify()
        try:
            profile = await self.service.load_profile()
        except Exception as exc:
            self._set_error(exc, "请重试加载配置")
        else:
            self.state.saved = profile
            self.state.draft = profile or ModelConfigDraft()
            self.state.status = PageStatus.READY if profile else PageStatus.EMPTY
            self.state.error = None
            self.validate()
        self._notify()

    def update(self, **changes: Any) -> None:
        old_identity = (self.state.draft.api_base_url, self.state.draft.model_name)
        self.state.draft = replace(self.state.draft, **changes)
        new_identity = (self.state.draft.api_base_url, self.state.draft.model_name)
        if old_identity != new_identity:
            self._mark_diagnostics_stale()
        self.state.status = PageStatus.DIRTY
        self.state.error = None
        self.validate()
        self._notify()

    def validate(self) -> bool:
        errors, warnings = self.state.draft.validate()
        self.state.field_errors = errors
        self.state.warnings = warnings
        return not errors

    def discard(self) -> None:
        self.state.draft = self.state.saved or ModelConfigDraft()
        self.state.error = None
        self.validate()
        self.state.status = PageStatus.READY if self.state.saved else PageStatus.EMPTY
        self._notify()

    def restore_request_defaults(self) -> None:
        defaults = ModelConfigDraft()
        self.update(
            timeout_seconds=defaults.timeout_seconds,
            max_concurrency=defaults.max_concurrency,
            max_retries=defaults.max_retries,
            max_output_tokens=defaults.max_output_tokens,
            image_long_edge=defaults.image_long_edge,
            jpeg_quality=defaults.jpeg_quality,
        )

    async def save(self) -> bool:
        if self.state.diagnostics_running or not self.validate():
            self.state.status = PageStatus.DIRTY
            self._notify()
            return False
        self.state.status = PageStatus.SAVING
        self._notify()
        try:
            submitted = self.state.draft.normalized()
            saved = await self.service.save_profile(submitted)
        except Exception as exc:
            self._set_error(exc, "请检查输入后重试保存")
            self._notify()
            return False
        # The service must return an empty API key; enforce that boundary defensively.
        saved = replace(
            saved,
            api_key="",
            key_saved=True,
            headers=tuple(
                replace(item, value="", value_saved=True) if item.sensitive else item
                for item in saved.headers
            ),
        )
        self.state.saved = saved
        self.state.draft = saved
        self.state.error = None
        self.state.status = PageStatus.SAVED
        self.validate()
        self._notify()
        return True

    async def clear_saved_key(self) -> bool:
        try:
            await self.service.clear_saved_key()
        except Exception as exc:
            self._set_error(exc, "请重试清除密钥")
            self._notify()
            return False
        self.state.draft = replace(self.state.draft, api_key="", key_saved=False)
        self.state.saved = (
            replace(self.state.saved, api_key="", key_saved=False)
            if self.state.saved
            else None
        )
        self._mark_diagnostics_stale()
        self.state.status = PageStatus.DIRTY
        self.validate()
        self._notify()
        return True

    async def fetch_models(self) -> bool:
        errors, warnings = self.state.draft.validate()
        errors.pop("model_name", None)
        self.state.field_errors = errors
        self.state.warnings = warnings
        if errors:
            self._notify()
            return False
        try:
            models = await self.service.list_models(self.state.draft.normalized())
        except Exception as exc:
            self._set_error(exc, "请检查地址和密钥后重试")
            self._notify()
            return False
        self.state.models = tuple(dict.fromkeys(models))
        self.state.error = None
        self.state.status = PageStatus.DIRTY if self.state.is_dirty else PageStatus.READY
        self._notify()
        return True

    def _mark_diagnostics_stale(self) -> None:
        for kind, card in tuple(self.state.diagnostics.items()):
            if card.status not in {DiagnosticStatus.NOT_RUN, DiagnosticStatus.RUNNING}:
                self.state.diagnostics[kind] = replace(
                    card, status=DiagnosticStatus.STALE, summary="配置已变化，请重新测试"
                )
        self.state.coordinate_override = False
        self.state.all_results_require_review = False

    async def run_one(self, kind: DiagnosticKind) -> bool:
        if self.state.diagnostics_running or not self.validate():
            self._notify()
            return False
        self.state.diagnostics_running = True
        self._cancel_requested = False
        self.state.diagnostics[kind] = DiagnosticCardState(
            kind=kind,
            status=DiagnosticStatus.RUNNING,
            summary="正在运行",
            started_at=datetime.now().astimezone().isoformat(timespec="seconds"),
        )
        self._notify()
        ok = await self._execute_diagnostic(kind)
        self.state.diagnostics_running = False
        self._notify()
        return ok

    async def run_all(self) -> bool:
        if self.state.diagnostics_running or not self.validate():
            self._notify()
            return False
        self.state.diagnostics_running = True
        self._cancel_requested = False
        self._notify()
        success = True
        for kind in DIAGNOSTIC_ORDER:
            if self._cancel_requested:
                success = False
                break
            self.state.diagnostics[kind] = DiagnosticCardState(
                kind=kind,
                status=DiagnosticStatus.RUNNING,
                summary="正在运行",
                started_at=datetime.now().astimezone().isoformat(timespec="seconds"),
            )
            self._notify()
            if not await self._execute_diagnostic(kind):
                success = False
        self.state.diagnostics_running = False
        self._notify()
        return success

    async def _execute_diagnostic(self, kind: DiagnosticKind) -> bool:
        try:
            result = await self.service.run_diagnostic(kind, self.state.draft.normalized())
        except asyncio.CancelledError:
            self.state.diagnostics[kind] = DiagnosticCardState(
                kind=kind, status=DiagnosticStatus.NOT_RUN, summary="已取消"
            )
            return False
        except Exception as exc:
            self._set_error(exc, "请按建议修复后重试此项")
            self.state.diagnostics[kind] = DiagnosticCardState(
                kind=kind,
                status=DiagnosticStatus.FAILED,
                summary=self.state.error.message if self.state.error else "测试失败",
                suggestion=self.state.error.suggested_action if self.state.error else "",
            )
            return False
        self.state.diagnostics[kind] = DiagnosticCardState(
            kind=kind,
            status=result.status,
            summary=result.summary,
            started_at=result.started_at,
            duration_ms=result.duration_ms,
            details=result.details,
            suggestion=result.suggestion,
        )
        self.state.error = None
        if kind is DiagnosticKind.COORDINATES and result.status is not DiagnosticStatus.PASSED:
            self.state.coordinate_override = False
            self.state.all_results_require_review = False
        return result.status in {DiagnosticStatus.PASSED, DiagnosticStatus.WARNING}

    async def cancel(self) -> None:
        if not self.state.diagnostics_running:
            return
        self._cancel_requested = True
        await self.service.cancel_diagnostics()

    async def confirm_coordinate_override(self, confirmed: bool) -> bool:
        card = self.state.diagnostics[DiagnosticKind.COORDINATES]
        if not confirmed or card.status not in {
            DiagnosticStatus.FAILED,
            DiagnosticStatus.WARNING,
        }:
            return False
        try:
            await self.service.confirm_coordinate_risk_override()
        except Exception as exc:
            self._set_error(exc, "请重试风险确认")
            self._notify()
            return False
        self.state.coordinate_override = True
        self.state.all_results_require_review = True
        self._notify()
        return True

    def diagnostic_report(self) -> str:
        sensitive = {item.name for item in self.state.draft.headers if item.sensitive}
        secret_values = {self.state.draft.api_key}
        secret_values.update(
            item.value for item in self.state.draft.headers if item.sensitive
        )
        payload = {
            "model_name": self.state.draft.model_name,
            "request_url": self.state.draft.api_base_url,
            "diagnostics": {
                kind.value: {
                    "status": card.status.value,
                    "summary": card.summary,
                    "started_at": card.started_at,
                    "duration_ms": card.duration_ms,
                    "details": card.details,
                    "suggestion": card.suggestion,
                }
                for kind, card in self.state.diagnostics.items()
            },
        }
        return diagnostics_json(payload, sensitive, secret_values)

    async def save_report(self) -> str | None:
        try:
            return await self.service.save_diagnostic_report(self.diagnostic_report())
        except Exception as exc:
            self._set_error(exc, "请重试保存诊断报告")
            self._notify()
            return None
