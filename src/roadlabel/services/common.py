"""Service-layer result types and exception sanitisation."""

from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict
from pydantic import model_validator

from roadlabel.errors import AppError, Page as SharedPage, ServiceResult as SharedServiceResult

T = TypeVar("T")


class ServiceResult(SharedServiceResult[T], Generic[T]):
    """Shared result contract with service-convenience constructors."""

    @property
    def ok(self) -> bool:
        return self.error is None

    @model_validator(mode="after")
    def require_exactly_one_outcome(self) -> "ServiceResult[T]":
        """Allow an empty successful value for void and optional-return use cases."""

        if self.value is not None and self.error is not None:
            raise ValueError("value and error are mutually exclusive")
        return self

    @classmethod
    def success(cls, value: T) -> "ServiceResult[T]":
        return cls(value=value, outcome="success")

    @classmethod
    def failure(cls, error: AppError) -> "ServiceResult[T]":
        return cls(error=error, outcome="failure")


class Page(SharedPage[T], Generic[T]):
    """Shared immutable pagination contract."""


class OperationRef(BaseModel):
    """Identifier returned immediately for a scheduled operation."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    operation_id: str


def app_error(
    code: str,
    message: str,
    *,
    detail: str | None = None,
    recoverable: bool = False,
    suggested_action: str | None = None,
    context: dict[str, Any] | None = None,
) -> AppError:
    """Build an error without copying exception text or credentials."""

    return AppError(
        code=code,
        message=message,
        detail=detail or "",
        recoverable=recoverable,
        suggested_action=suggested_action or "",
        context=context or {},
    )


def unexpected_error(prefix: str, *, operation: str) -> AppError:
    """Map infrastructure failures without leaking their raw messages."""

    return app_error(
        f"{prefix}_INTERNAL",
        "操作失败",
        detail=f"{operation} failed in an underlying adapter",
        recoverable=True,
        suggested_action="请重试；若问题持续，请复制诊断信息",
    )
