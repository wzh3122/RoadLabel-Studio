"""Service boundary consumed by the model-center presenter."""

from __future__ import annotations

from typing import Protocol

from .models import DiagnosticKind, DiagnosticResult, ModelConfigDraft


class ModelCenterService(Protocol):
    """Async adapter implemented by services or an isolated test mock."""

    async def load_profile(self) -> ModelConfigDraft | None: ...

    async def save_profile(self, profile: ModelConfigDraft) -> ModelConfigDraft: ...

    async def clear_saved_key(self) -> None: ...

    async def list_models(self, profile: ModelConfigDraft) -> list[str]: ...

    async def run_diagnostic(
        self, kind: DiagnosticKind, profile: ModelConfigDraft
    ) -> DiagnosticResult: ...

    async def cancel_diagnostics(self) -> None: ...

    async def confirm_coordinate_risk_override(self) -> None: ...

    async def save_diagnostic_report(self, report: str) -> str: ...

