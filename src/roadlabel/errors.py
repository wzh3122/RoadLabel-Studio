"""Stable application error contract shared across layers."""

from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field, model_validator


class AppError(BaseModel):
    """A diagnostic, recoverable error safe to present to the UI."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    code: str = Field(min_length=1)
    message: str = Field(min_length=1)
    detail: str = ""
    recoverable: bool = False
    suggested_action: str = ""
    context: dict[str, Any] = Field(default_factory=dict)


T = TypeVar("T")


class ServiceResult(BaseModel, Generic[T]):
    """Mutually exclusive value/error service result."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    value: T | None = None
    error: AppError | None = None
    outcome: str | None = Field(default=None, exclude=True)

    @model_validator(mode="after")
    def require_exactly_one_outcome(self) -> ServiceResult[T]:
        if self.outcome == "success":
            if self.error is not None:
                raise ValueError("successful result cannot contain an error")
            return self
        if self.outcome == "failure":
            if self.error is None or self.value is not None:
                raise ValueError("failed result requires only an error")
            return self
        if (self.value is None) == (self.error is None):
            raise ValueError("exactly one of value or error is required")
        return self

    @property
    def is_success(self) -> bool:
        """Return True when the operation produced a value."""

        return self.error is None


class Page(BaseModel, Generic[T]):
    """A stable paginated result contract."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    items: tuple[T, ...] = ()
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)
