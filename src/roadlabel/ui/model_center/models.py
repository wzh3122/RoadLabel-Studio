"""UI-local state models for model configuration and diagnostics."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Any
from urllib.parse import urlsplit, urlunsplit


class DiagnosticKind(StrEnum):
    CONNECTION = "connection"
    VISION = "vision"
    STRUCTURED_OUTPUT = "structured_output"
    COORDINATES = "coordinates"


DIAGNOSTIC_ORDER = tuple(DiagnosticKind)


class DiagnosticStatus(StrEnum):
    NOT_RUN = "not_run"
    RUNNING = "running"
    PASSED = "passed"
    WARNING = "warning"
    FAILED = "failed"
    STALE = "stale"


class PageStatus(StrEnum):
    LOADING = "loading"
    EMPTY = "empty"
    READY = "ready"
    DIRTY = "dirty"
    SAVING = "saving"
    SAVED = "saved"
    ERROR = "error"
    DISABLED = "disabled"


@dataclass(frozen=True, slots=True)
class HeaderEntry:
    """One custom request header kept in memory until submitted to the service."""

    name: str
    value: str = field(default="", repr=False)
    sensitive: bool = False
    value_saved: bool = False


@dataclass(frozen=True, slots=True)
class ModelConfigDraft:
    """Editable model profile state; secret values are never represented in repr."""

    api_base_url: str = ""
    api_key: str = field(default="", repr=False)
    key_saved: bool = False
    model_name: str = ""
    timeout_seconds: int = 60
    max_concurrency: int = 2
    max_retries: int = 2
    max_output_tokens: int = 2048
    image_long_edge: int = 1536
    jpeg_quality: int = 85
    headers: tuple[HeaderEntry, ...] = ()

    def normalized(self) -> "ModelConfigDraft":
        raw = self.api_base_url.strip()
        parts = urlsplit(raw)
        path = parts.path.rstrip("/") + "/"
        base_url = urlunsplit((parts.scheme.lower(), parts.netloc, path, "", ""))
        return replace(
            self,
            api_base_url=base_url,
            api_key=self.api_key.strip(),
            model_name=self.model_name.strip(),
            headers=tuple(
                HeaderEntry(item.name.strip(), item.value, item.sensitive, item.value_saved)
                for item in self.headers
            ),
        )

    def validate(self) -> tuple[dict[str, str], tuple[str, ...]]:
        errors: dict[str, str] = {}
        warnings: list[str] = []
        parts = urlsplit(self.api_base_url.strip())
        if not self.api_base_url.strip():
            errors["api_base_url"] = "API Base URL 为必填项"
        elif parts.scheme not in {"http", "https"} or not parts.netloc:
            errors["api_base_url"] = "请输入有效的 HTTP(S) 地址"
        elif parts.query or parts.fragment:
            errors["api_base_url"] = "Base URL 不能包含查询参数或片段"
        elif parts.scheme == "http":
            warnings.append("当前使用 HTTP，请仅在可信本地网络中使用")
        if not self.model_name.strip():
            errors["model_name"] = "Model Name 为必填项"
        if not self.key_saved and not self.api_key.strip():
            errors["api_key"] = "新建配置时 API Key 为必填项"
        ranges = {
            "timeout_seconds": (self.timeout_seconds, 10, 600, "请求超时"),
            "max_concurrency": (self.max_concurrency, 1, 16, "最大并发"),
            "max_retries": (self.max_retries, 0, 5, "最大重试"),
            "image_long_edge": (self.image_long_edge, 512, 4096, "图片长边"),
            "jpeg_quality": (self.jpeg_quality, 50, 100, "JPEG 质量"),
        }
        for field_name, (value, minimum, maximum, label) in ranges.items():
            if not minimum <= value <= maximum:
                errors[field_name] = f"{label}应在 {minimum}–{maximum} 之间"
        if self.max_output_tokens <= 0:
            errors["max_output_tokens"] = "最大输出 Tokens 必须为正整数"
        seen: set[str] = set()
        for index, header in enumerate(self.headers):
            name = header.name.strip().lower()
            field_name = f"headers.{index}"
            if not name:
                errors[field_name] = "请求头名称不能为空"
            elif name == "authorization":
                errors[field_name] = "自定义请求头不能覆盖 Authorization"
            elif name in seen:
                errors[field_name] = "请求头名称不能重复"
            seen.add(name)
        return errors, tuple(warnings)


@dataclass(frozen=True, slots=True)
class DiagnosticResult:
    kind: DiagnosticKind
    status: DiagnosticStatus
    summary: str
    started_at: str
    duration_ms: int
    details: dict[str, Any] = field(default_factory=dict)
    suggestion: str = ""


@dataclass(frozen=True, slots=True)
class DiagnosticCardState:
    kind: DiagnosticKind
    status: DiagnosticStatus = DiagnosticStatus.NOT_RUN
    summary: str = "尚未运行"
    started_at: str = ""
    duration_ms: int | None = None
    details: dict[str, Any] = field(default_factory=dict)
    suggestion: str = ""


def initial_diagnostics() -> dict[DiagnosticKind, DiagnosticCardState]:
    return {kind: DiagnosticCardState(kind=kind) for kind in DIAGNOSTIC_ORDER}


@dataclass(frozen=True, slots=True)
class ErrorView:
    code: str
    message: str
    detail: str = ""
    recoverable: bool = True
    suggested_action: str = ""
    context: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ModelCenterState:
    status: PageStatus = PageStatus.LOADING
    draft: ModelConfigDraft = field(default_factory=ModelConfigDraft)
    saved: ModelConfigDraft | None = None
    field_errors: dict[str, str] = field(default_factory=dict)
    warnings: tuple[str, ...] = ()
    diagnostics: dict[DiagnosticKind, DiagnosticCardState] = field(
        default_factory=initial_diagnostics
    )
    error: ErrorView | None = None
    models: tuple[str, ...] = ()
    diagnostics_running: bool = False
    coordinate_override: bool = False
    all_results_require_review: bool = False

    @property
    def can_save(self) -> bool:
        return not self.diagnostics_running and not self.field_errors

    @property
    def is_dirty(self) -> bool:
        return self.saved is None or self.draft != self.saved
