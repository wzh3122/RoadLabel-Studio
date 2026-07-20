"""Service-local state constants mirroring the frozen string contracts."""

from enum import StrEnum


class ProjectStatus(StrEnum):
    DRAFT = "draft"
    ARCHIVED = "archived"


class ImageStatus(StrEnum):
    IMPORTED = "imported"
    EXCLUDED = "excluded"


class ReviewStatus(StrEnum):
    PENDING = "unreviewed"


class PolicyStatus(StrEnum):
    DRAFT = "draft"
    VALIDATED = "validated"
    PUBLISHED = "published"
    LOCKED = "locked"


class TaskStatus(StrEnum):
    CREATED = "created"
    QUEUED = "queued"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    COMPLETED_WITH_ERRORS = "completed_with_errors"
    FAILED = "failed"


class TaskItemStatus(StrEnum):
    QUEUED = "queued"

