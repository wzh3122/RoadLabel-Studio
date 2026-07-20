"""Module-local diagnostic errors.

The shared ``AppError`` DTO is intentionally not redefined here. Integration code
can map this stable, dependency-free exception to the shared error contract.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(eq=False)
class ImageProcessingError(Exception):
    """A safe, diagnosable image-processing failure."""

    code: str
    message: str
    detail: str = ""
    recoverable: bool = True
    suggested_action: str = ""
    context: dict[str, Any] = field(default_factory=dict)

    def __str__(self) -> str:
        return f"{self.code}: {self.message}"

    def as_dict(self) -> dict[str, Any]:
        """Return fields compatible with the shared AppError shape."""
        return {
            "code": self.code,
            "message": self.message,
            "detail": self.detail,
            "recoverable": self.recoverable,
            "suggested_action": self.suggested_action,
            "context": dict(self.context),
        }
