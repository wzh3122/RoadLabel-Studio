"""Explicit mapping helpers; ORM objects never escape the service boundary."""

from __future__ import annotations

from typing import Any, TypeVar

from pydantic import BaseModel

DTO = TypeVar("DTO", bound=BaseModel)


def to_dto(dto_type: type[DTO], source: Any) -> DTO:
    """Validate a mapping or attribute-bearing persistence record as a DTO."""

    return dto_type.model_validate(source)


def detached_dict(value: BaseModel) -> dict[str, Any]:
    """Return a JSON-compatible detached copy for audit snapshots."""

    return value.model_dump(mode="json", round_trip=True)

