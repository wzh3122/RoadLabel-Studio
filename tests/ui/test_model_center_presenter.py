from __future__ import annotations

import asyncio
from dataclasses import replace

from roadlabel.ui.model_center.models import (
    DIAGNOSTIC_ORDER,
    DiagnosticKind,
    DiagnosticResult,
    DiagnosticStatus,
    HeaderEntry,
    ModelConfigDraft,
    PageStatus,
)
from roadlabel.ui.model_center.presenter import ModelCenterPresenter


class MockModelCenterService:
    def __init__(self, profile: ModelConfigDraft | None = None) -> None:
        self.profile = profile
        self.calls: list[DiagnosticKind] = []
        self.saved_profiles: list[ModelConfigDraft] = []
        self.cancelled = False
        self.override_confirmed = False
        self.saved_report = ""

    async def load_profile(self) -> ModelConfigDraft | None:
        return self.profile

    async def save_profile(self, profile: ModelConfigDraft) -> ModelConfigDraft:
        self.saved_profiles.append(profile)
        self.profile = replace(profile, api_key="", key_saved=True)
        return self.profile

    async def clear_saved_key(self) -> None:
        return None

    async def list_models(self, profile: ModelConfigDraft) -> list[str]:
        return ["vision-model", "vision-model", "backup-model"]

    async def run_diagnostic(
        self, kind: DiagnosticKind, profile: ModelConfigDraft
    ) -> DiagnosticResult:
        self.calls.append(kind)
        status = (
            DiagnosticStatus.FAILED
            if kind is DiagnosticKind.COORDINATES
            else DiagnosticStatus.PASSED
        )
        return DiagnosticResult(
            kind=kind,
            status=status,
            summary="坐标偏差过大" if status is DiagnosticStatus.FAILED else "测试通过",
            started_at="2026-07-20T12:00:00+08:00",
            duration_ms=12,
            details={
                "status_code": 200,
                "request_id": "request-test-id",
                "Authorization": "[test-only-redaction-input]",
                "echo": profile.headers[0].value if profile.headers else "",
            },
            suggestion="确认模型坐标语义" if status is DiagnosticStatus.FAILED else "",
        )

    async def cancel_diagnostics(self) -> None:
        self.cancelled = True

    async def confirm_coordinate_risk_override(self) -> None:
        self.override_confirmed = True

    async def save_diagnostic_report(self, report: str) -> str:
        self.saved_report = report
        return "diagnostic-report.json"


def configured_profile(**changes: object) -> ModelConfigDraft:
    values = {
        "api_base_url": "https://example.invalid/v1/",
        "key_saved": True,
        "model_name": "vision-model",
    }
    values.update(changes)
    return ModelConfigDraft(**values)


def test_load_and_edit_state_transitions() -> None:
    profile = configured_profile()
    presenter = ModelCenterPresenter(MockModelCenterService(profile))

    asyncio.run(presenter.load())
    presenter.update(model_name="changed-model")
    presenter.discard()

    assert presenter.state.status is PageStatus.READY
    assert presenter.state.draft == profile


def test_save_normalizes_and_never_keeps_a_returned_secret() -> None:
    service = MockModelCenterService()
    presenter = ModelCenterPresenter(service)
    presenter.state.draft = configured_profile(api_base_url="https://example.invalid/v1")

    result = asyncio.run(presenter.save())

    assert result is True
    assert service.saved_profiles[0].api_base_url.endswith("/")
    assert presenter.state.draft.api_key == ""
    assert presenter.state.draft.key_saved is True
    assert presenter.state.status is PageStatus.SAVED


def test_run_all_uses_fixed_order_and_retains_independent_results() -> None:
    service = MockModelCenterService(configured_profile())
    presenter = ModelCenterPresenter(service)
    asyncio.run(presenter.load())

    result = asyncio.run(presenter.run_all())

    assert result is False
    assert service.calls == list(DIAGNOSTIC_ORDER)
    assert presenter.state.diagnostics[DiagnosticKind.CONNECTION].status is DiagnosticStatus.PASSED
    assert presenter.state.diagnostics[DiagnosticKind.COORDINATES].status is DiagnosticStatus.FAILED
    assert presenter.state.diagnostics_running is False


def test_identity_change_marks_completed_diagnostics_stale() -> None:
    service = MockModelCenterService(configured_profile())
    presenter = ModelCenterPresenter(service)
    asyncio.run(presenter.load())
    asyncio.run(presenter.run_one(DiagnosticKind.CONNECTION))

    presenter.update(api_base_url="https://other.invalid/v1/")

    assert presenter.state.diagnostics[DiagnosticKind.CONNECTION].status is DiagnosticStatus.STALE


def test_coordinate_override_requires_failed_or_warning_state_and_confirmation() -> None:
    service = MockModelCenterService(configured_profile())
    presenter = ModelCenterPresenter(service)
    asyncio.run(presenter.load())

    assert asyncio.run(presenter.confirm_coordinate_override(True)) is False
    asyncio.run(presenter.run_one(DiagnosticKind.COORDINATES))
    assert asyncio.run(presenter.confirm_coordinate_override(False)) is False
    assert asyncio.run(presenter.confirm_coordinate_override(True)) is True

    assert service.override_confirmed is True
    assert presenter.state.coordinate_override is True
    assert presenter.state.all_results_require_review is True


def test_fetch_models_deduplicates_and_report_redacts_sensitive_fields() -> None:
    profile = configured_profile(headers=(HeaderEntry("X-Private", "header value", True),))
    service = MockModelCenterService(profile)
    presenter = ModelCenterPresenter(service)
    asyncio.run(presenter.load())

    asyncio.run(presenter.fetch_models())
    asyncio.run(presenter.run_one(DiagnosticKind.CONNECTION))
    report = presenter.diagnostic_report()

    assert presenter.state.models == ("vision-model", "backup-model")
    assert "test-only-redaction-input" not in report
    assert '"Authorization": "[REDACTED]"' in report
    assert "header value" not in report


def test_model_list_can_be_fetched_before_model_name_is_selected() -> None:
    profile = configured_profile(model_name="")
    service = MockModelCenterService(profile)
    presenter = ModelCenterPresenter(service)
    asyncio.run(presenter.load())

    assert asyncio.run(presenter.fetch_models()) is True
    assert presenter.state.models == ("vision-model", "backup-model")


def test_save_scrubs_sensitive_header_values_from_ui_state() -> None:
    service = MockModelCenterService()
    presenter = ModelCenterPresenter(service)
    presenter.state.draft = configured_profile(
        headers=(HeaderEntry("X-Private", "header value", True),)
    )

    assert asyncio.run(presenter.save()) is True
    assert service.saved_profiles[0].headers[0].value == "header value"
    assert presenter.state.draft.headers[0].value == ""
    assert presenter.state.draft.headers[0].value_saved is True


def test_save_failure_is_recoverable_and_preserves_input() -> None:
    class FailingService(MockModelCenterService):
        async def save_profile(self, profile: ModelConfigDraft) -> ModelConfigDraft:
            raise RuntimeError("backend unavailable")

    profile = configured_profile(model_name="unsaved-model")
    presenter = ModelCenterPresenter(FailingService())
    presenter.state.draft = profile

    result = asyncio.run(presenter.save())

    assert result is False
    assert presenter.state.status is PageStatus.ERROR
    assert presenter.state.error is not None
    assert presenter.state.error.recoverable is True
    assert presenter.state.draft.model_name == "unsaved-model"
