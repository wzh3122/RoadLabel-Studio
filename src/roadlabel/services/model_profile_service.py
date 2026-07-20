"""Model profile and secret lifecycle orchestration."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from threading import RLock
from typing import Any, Protocol
from uuid import uuid4

from roadlabel.dto import ModelProfileDTO

from .common import OperationRef, ServiceResult, app_error, unexpected_error
from .events import EventBus, ServiceEvent
from .ports import CapabilityTester, Scheduler, SecretVault


class SecretUpdate(StrEnum):
    KEEP = "keep"
    REPLACE = "replace"
    CLEAR = "clear"


@dataclass(frozen=True, slots=True)
class SaveProfileCommand:
    base_url: str
    model_name: str
    profile_id: str | None = None
    timeout_seconds: float = 60
    max_concurrency: int = 2
    max_retries: int = 2
    max_output_tokens: int = 4096
    image_max_side: int = 2048
    jpeg_quality: int = 90
    custom_headers_redacted: dict[str, str] | None = None
    secret_update: SecretUpdate = SecretUpdate.KEEP
    secret: str | None = None


@dataclass(frozen=True, slots=True)
class DiagnosticRecord:
    id: str
    profile_id: str
    kind: str
    status: str
    summary: str
    stale: bool = False


class ModelProfileStore(Protocol):
    def get_active(self) -> ModelProfileDTO | None: ...
    def get(self, profile_id: str) -> ModelProfileDTO | None: ...
    def save(self, profile: ModelProfileDTO) -> ModelProfileDTO: ...
    def activate_only(self, profile_id: str) -> ModelProfileDTO: ...
    def list_diagnostics(self, profile_id: str) -> list[DiagnosticRecord]: ...
    def save_diagnostic(self, record: DiagnosticRecord) -> None: ...
    def mark_diagnostics_stale(self, profile_id: str) -> None: ...


class ModelProfileService:
    """Keep secrets out of DTOs while persisting redacted diagnostics."""

    TEST_KINDS = {"connection", "vision", "structured_output", "bbox"}

    def __init__(
        self,
        store: ModelProfileStore,
        vault: SecretVault,
        tester: CapabilityTester | None = None,
        scheduler: Scheduler | None = None,
        events: EventBus | None = None,
    ) -> None:
        self._store = store
        self._vault = vault
        self._tester = tester
        self._scheduler = scheduler
        self._events = events or EventBus()
        self._cancelled: set[str] = set()
        self._lock = RLock()
        self._active_cache: ModelProfileDTO | None = None

    def get_active_profile(self) -> ServiceResult[ModelProfileDTO | None]:
        try:
            getter = getattr(self._store, "get_active", None)
            return ServiceResult.success(getter() if getter else self._active_cache)
        except Exception:
            return ServiceResult.failure(unexpected_error("MODEL", operation="get_active_profile"))

    def save_profile(self, command: SaveProfileCommand | Any, secret: str | None = None) -> ServiceResult[ModelProfileDTO] | Any:
        """Save a P0 command, or adapt the initial domain DTO integration API."""

        if not isinstance(command, SaveProfileCommand):
            return self._save_legacy_profile(command, secret)
        getter = getattr(self._store, "get", None)
        current = getter(command.profile_id) if command.profile_id and getter else None
        if command.secret_update == SecretUpdate.REPLACE and not command.secret:
            return ServiceResult.failure(app_error("MODEL_SECRET_REQUIRED", "请输入 API Key"))
        if command.secret_update != SecretUpdate.REPLACE and command.secret is not None:
            return ServiceResult.failure(app_error("MODEL_SECRET_MODE_INVALID", "密钥更新方式与输入不一致"))
        profile_id = command.profile_id or str(uuid4())
        credential_ref = current.credential_ref if current else f"roadlabel:model:{profile_id}"
        identifying_changed = bool(
            current and (str(current.base_url).rstrip("/") != command.base_url.rstrip("/") or current.model_name != command.model_name)
        )
        try:
            profile = ModelProfileDTO(
                id=profile_id,
                base_url=command.base_url,
                model_name=command.model_name,
                timeout_seconds=command.timeout_seconds,
                max_concurrency=command.max_concurrency,
                max_retries=command.max_retries,
                max_output_tokens=command.max_output_tokens,
                image_max_side=command.image_max_side,
                jpeg_quality=command.jpeg_quality,
                custom_headers_redacted=command.custom_headers_redacted or {},
                credential_ref=credential_ref,
                enabled=current.enabled if current else False,
                bbox_risk_override=current.bbox_risk_override if current else False,
                diagnostics_summary={} if identifying_changed else (current.diagnostics_summary if current else {}),
                version=(current.version + 1) if current else 1,
            )
            if command.secret_update == SecretUpdate.REPLACE:
                self._vault.set(credential_ref, command.secret or "")
            elif command.secret_update == SecretUpdate.CLEAR:
                self._vault.delete(credential_ref)
            save = getattr(self._store, "save", None) or getattr(self._store, "save_model_profile", None)
            if save is None:
                raise TypeError("profile store has no save method")
            saved = save(profile)
            if identifying_changed and hasattr(self._store, "mark_diagnostics_stale"):
                self._store.mark_diagnostics_stale(profile_id)
        except Exception:
            return ServiceResult.failure(unexpected_error("MODEL", operation="save_profile"))
        self._events.publish(ServiceEvent("ModelProfileChanged", str(saved.id), payload={"action": "saved"}))
        if saved.enabled:
            self._active_cache = saved
        return ServiceResult.success(saved)

    def _save_legacy_profile(self, profile: Any, secret: str | None) -> Any:
        if secret is None:
            raise ValueError("secret is required for initial profile creation")
        reference = profile.credential_ref or f"roadlabel:model:{profile.id}"
        persisted = profile.model_copy(update={"credential_ref": reference})
        self._vault.set(reference, secret)
        try:
            return self._store.save_model_profile(persisted)
        except Exception:
            self._vault.delete(reference)
            raise

    def clear_secret(self, profile_id: str) -> ServiceResult[bool]:
        profile = self._store.get(profile_id)
        if profile is None:
            return ServiceResult.failure(app_error("MODEL_PROFILE_NOT_FOUND", "模型配置不存在"))
        try:
            self._vault.delete(profile.credential_ref)
            return ServiceResult.success(True)
        except Exception:
            return ServiceResult.failure(unexpected_error("MODEL", operation="clear_secret"))

    def fetch_models(self, profile: ModelProfileDTO) -> ServiceResult[OperationRef]:
        return self._start_test("models", profile)

    def run_connection_test(self, profile: ModelProfileDTO) -> ServiceResult[OperationRef]:
        return self._start_test("connection", profile)

    def run_vision_test(self, profile: ModelProfileDTO) -> ServiceResult[OperationRef]:
        return self._start_test("vision", profile)

    def run_structured_output_test(self, profile: ModelProfileDTO) -> ServiceResult[OperationRef]:
        return self._start_test("structured_output", profile)

    def run_bbox_test(self, profile: ModelProfileDTO) -> ServiceResult[OperationRef]:
        return self._start_test("bbox", profile)

    def _start_test(self, kind: str, profile: ModelProfileDTO) -> ServiceResult[OperationRef]:
        if not self._vault.exists(profile.credential_ref):
            return ServiceResult.failure(app_error("MODEL_SECRET_MISSING", "尚未保存 API Key"))
        test_id = uuid4().hex
        if self._scheduler is None or self._tester is None:
            return ServiceResult.failure(app_error("MODEL_TEST_ADAPTER_MISSING", "模型能力测试模块尚未连接"))
        self._scheduler.submit(lambda: self._run_test(test_id, kind, profile))
        return ServiceResult.success(OperationRef(operation_id=test_id))

    def _run_test(self, test_id: str, kind: str, profile: ModelProfileDTO) -> None:
        try:
            result = self._tester.run(kind, profile, cancelled=lambda: self._is_cancelled(test_id))
            status = "cancelled" if self._is_cancelled(test_id) else str(result.get("status", "failed"))
            summary = str(result.get("summary", status))[:500]
        except Exception:
            status, summary = "failed", "capability adapter failed"
        record = DiagnosticRecord(test_id, profile.id, kind, status, summary)
        try:
            self._store.save_diagnostic(record)
        finally:
            self._events.publish(
                ServiceEvent("ModelProfileChanged", str(profile.id), test_id, {"test": kind, "status": status})
            )

    def cancel_test(self, test_id: str) -> ServiceResult[bool]:
        with self._lock:
            self._cancelled.add(test_id)
        return ServiceResult.success(True)

    def _is_cancelled(self, test_id: str) -> bool:
        with self._lock:
            return test_id in self._cancelled

    def get_test_history(self, profile_id: str) -> ServiceResult[list[DiagnosticRecord]]:
        try:
            return ServiceResult.success(self._store.list_diagnostics(profile_id))
        except Exception:
            return ServiceResult.failure(unexpected_error("MODEL", operation="get_test_history"))

    def allow_bbox_risk_override(self, profile_id: str, acknowledged: bool) -> ServiceResult[ModelProfileDTO]:
        profile = self._store.get(profile_id)
        if profile is None:
            return ServiceResult.failure(app_error("MODEL_PROFILE_NOT_FOUND", "模型配置不存在"))
        updated = profile.model_copy(
            update={"bbox_risk_override": acknowledged, "version": profile.version + 1}
        )
        try:
            return ServiceResult.success(self._store.save(updated))
        except Exception:
            return ServiceResult.failure(unexpected_error("MODEL", operation="allow_bbox_risk_override"))

    def activate_profile(self, profile_id: str) -> ServiceResult[ModelProfileDTO]:
        """Activate one profile only after required diagnostics have passed."""

        profile = self._store.get(profile_id)
        if profile is None or not self._vault.exists(profile.credential_ref):
            return ServiceResult.failure(app_error("MODEL_PROFILE_NOT_READY", "模型配置尚未就绪"))
        current = {item.kind: item for item in self._store.list_diagnostics(profile_id) if not item.stale}
        required = {"connection", "vision", "structured_output", "bbox"}
        passed = {kind for kind, item in current.items() if item.status in {"passed", "warning"}}
        bbox_ok = current.get("bbox") and current["bbox"].status == "passed"
        if not {"connection", "vision", "structured_output"}.issubset(passed) or not (bbox_ok or profile.bbox_risk_override):
            return ServiceResult.failure(app_error("MODEL_CAPABILITY_INCOMPLETE", "模型能力诊断未满足任务要求"))
        try:
            active = self._store.activate_only(profile_id)
            return ServiceResult.success(active)
        except Exception:
            return ServiceResult.failure(unexpected_error("MODEL", operation="activate_profile"))
