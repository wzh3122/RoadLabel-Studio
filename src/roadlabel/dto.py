"""Pydantic DTOs shared at module boundaries.

These objects carry data only. Persistence, HTTP behavior, and UI behavior live
in their owning modules.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator


class ContractModel(BaseModel):
    """Strict base class preventing accidental contract expansion."""

    model_config = ConfigDict(extra="forbid", frozen=True)


ProjectStatus = Literal[
    "draft", "ready", "annotating", "reviewing", "exportable", "archived"
]
ImageStatus = Literal[
    "imported",
    "queued",
    "processing",
    "auto_completed",
    "review_required",
    "confirmed",
    "failed",
    "excluded",
]
TaskStatus = Literal[
    "created",
    "queued",
    "running",
    "paused",
    "completed",
    "cancelled",
    "completed_with_errors",
    "failed",
]
PolicyStatus = Literal["draft", "validated", "published", "locked", "superseded"]
RiskLevel = Literal["low", "medium", "high", "critical", "unknown"]
ReviewStatus = Literal["unreviewed", "review_required", "confirmed", "rejected"]
Source = Literal["model", "review_model", "human", "import", "system"]


class ProjectDTO(ContractModel):
    """Project metadata without persistence implementation details."""

    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    description: str = ""
    root_path: str = Field(min_length=1)
    status: ProjectStatus = "draft"
    active_policy_version_id: str | None = None
    active_model_profile_id: str | None = None
    settings: dict[str, object] = Field(default_factory=dict)
    last_opened_at: datetime | None = None
    version: int = Field(default=1, ge=1)


class ModelProfileDTO(ContractModel):
    """Persistable model profile; intentionally excludes plaintext secrets."""

    id: str = Field(min_length=1)
    base_url: HttpUrl
    model_name: str = Field(min_length=1)
    timeout_seconds: float = Field(default=60.0, gt=0)
    max_concurrency: int = Field(default=1, ge=1)
    max_retries: int = Field(default=2, ge=0)
    max_output_tokens: int = Field(default=4096, ge=1)
    image_max_side: int = Field(default=2048, ge=1)
    jpeg_quality: int = Field(default=90, ge=1, le=100)
    custom_headers_redacted: dict[str, str] = Field(default_factory=dict)
    credential_ref: str | None = None
    enabled: bool = False
    bbox_risk_override: bool = False
    diagnostics_summary: dict[str, object] = Field(default_factory=dict)
    version: int = Field(default=1, ge=1)


AttributeType = Literal["single_choice", "multi_choice", "boolean", "text"]


class AttributeDefinitionDTO(ContractModel):
    """Configurable image or object attribute definition."""

    name: str = Field(min_length=1)
    display_name: str = Field(min_length=1)
    type: AttributeType
    options: tuple[str, ...] = ()
    required: bool = False
    allow_unknown: bool = False
    criteria: dict[str, object] = Field(default_factory=dict)


class DetectionClassDTO(ContractModel):
    """One configurable detection class in a policy version."""

    id: str = Field(min_length=1)
    class_id: int = Field(ge=0)
    name: str = Field(min_length=1)
    display_name: str = Field(min_length=1)
    description: str = ""
    aliases: tuple[str, ...] = ()
    color: str = ""
    shortcut: str | None = None
    guidance: str = ""
    enabled: bool = True
    attributes: tuple[AttributeDefinitionDTO, ...] = ()


class AnnotationPolicyDTO(ContractModel):
    """A versioned annotation policy snapshot."""

    id: str = Field(min_length=1)
    version_number: int = Field(ge=1)
    status: PolicyStatus = "draft"
    domain: str = Field(min_length=1)
    image_fields: tuple[AttributeDefinitionDTO, ...] = ()
    detection_classes: tuple[DetectionClassDTO, ...] = ()
    review_policy: dict[str, object] = Field(default_factory=dict)
    prompt_options: dict[str, object] = Field(default_factory=dict)
    source_prompt: str = ""
    schema_version: str = Field(min_length=1)


class ImageAssetDTO(ContractModel):
    """Imported image metadata; image bytes are never embedded."""

    id: str = Field(min_length=1)
    project_id: str = Field(min_length=1)
    path: str = Field(min_length=1)
    file_name: str = Field(min_length=1)
    sha256: str = Field(min_length=1)
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    format: str = Field(min_length=1)
    file_size: int = Field(ge=0)
    status: ImageStatus = "imported"
    review_status: ReviewStatus = "unreviewed"
    version: int = Field(default=1, ge=1)


class AnnotationObjectDTO(ContractModel):
    """One axis-aligned object in original-image pixel coordinates."""

    id: str = Field(min_length=1)
    class_ref_id: str = Field(min_length=1)
    class_id_snapshot: int = Field(ge=0)
    class_name_snapshot: str = Field(min_length=1)
    bbox_xyxy: tuple[float, float, float, float]
    attributes: dict[str, object] = Field(default_factory=dict)
    model_confidence: float | None = Field(default=None, ge=0, le=1)
    risk_level: RiskLevel = "unknown"
    source: Source
    review_status: ReviewStatus = "unreviewed"
    locked: bool = False
    version: int = Field(default=1, ge=1)

    @field_validator("bbox_xyxy")
    @classmethod
    def validate_bbox(
        cls, value: tuple[float, float, float, float]
    ) -> tuple[float, float, float, float]:
        xmin, ymin, xmax, ymax = value
        if xmin < 0 or ymin < 0 or xmin >= xmax or ymin >= ymax:
            raise ValueError("bbox must have non-negative origin and positive area")
        return value


class ImageAnnotationDTO(ContractModel):
    """A complete annotation snapshot for one image."""

    image_id: str = Field(min_length=1)
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    policy_version_id: str = Field(min_length=1)
    image_attributes: dict[str, object] = Field(default_factory=dict)
    objects: tuple[AnnotationObjectDTO, ...] = ()
    source: Source
    risk_level: RiskLevel = "unknown"
    review_status: ReviewStatus = "unreviewed"
    version: int = Field(default=1, ge=1)

    @field_validator("objects")
    @classmethod
    def validate_object_bounds(
        cls, value: tuple[AnnotationObjectDTO, ...], info: object
    ) -> tuple[AnnotationObjectDTO, ...]:
        # Full image-bound checks belong to domain/image-processing services,
        # because field validators do not have a stable field-order dependency.
        return value


class TaskItemDTO(ContractModel):
    """One idempotent image work item within a task."""

    id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    image_id: str = Field(min_length=1)
    stage: str = Field(min_length=1)
    status: str = Field(min_length=1)
    attempt_count: int = Field(default=0, ge=0)
    idempotency_key: str = Field(min_length=1)
    error_code: str | None = None


class TaskDTO(ContractModel):
    """Background task progress and state."""

    id: str = Field(min_length=1)
    project_id: str = Field(min_length=1)
    task_type: str = Field(min_length=1)
    status: TaskStatus = "created"
    policy_version_id: str | None = None
    model_profile_id: str | None = None
    total_count: int = Field(default=0, ge=0)
    completed_count: int = Field(default=0, ge=0)
    failed_count: int = Field(default=0, ge=0)
    review_count: int = Field(default=0, ge=0)
    items: tuple[TaskItemDTO, ...] = ()


class ModelRequestDTO(ContractModel):
    """Trace metadata for a model request; excludes secrets and image bytes."""

    request_id: str = Field(min_length=1)
    request_type: str = Field(min_length=1)
    model_profile_id: str = Field(min_length=1)
    model_name: str = Field(min_length=1)
    input_image_count: int = Field(default=0, ge=0)


class ModelResponseDTO(ContractModel):
    """Validated model response metadata and structured payload."""

    request_id: str = Field(min_length=1)
    status: Literal["succeeded", "failed", "cancelled"]
    payload: dict[str, object] | None = None
    usage: dict[str, Any] = Field(default_factory=dict)
    latency_ms: int | None = Field(default=None, ge=0)
    error_code: str | None = None


class ReviewRecordDTO(ContractModel):
    """Immutable audit record for a review action."""

    id: str = Field(min_length=1)
    image_id: str = Field(min_length=1)
    annotation_id: str | None = None
    annotation_set_id: str = Field(min_length=1)
    action: str = Field(min_length=1)
    before: dict[str, object] | None = None
    after: dict[str, object] | None = None
    reason: str = ""
    actor_type: Literal["human", "system"]
    created_at: datetime


class ExportRequestDTO(ContractModel):
    """User-selected export options without active project data."""

    project_id: str = Field(min_length=1)
    target_path: str = Field(min_length=1)
    formats: tuple[Literal["yolo", "voc", "image_jsonl", "object_jsonl"], ...]
    create_zip: bool = False
    random_seed: int = 0


class ExportReportDTO(ContractModel):
    """Safe summary of an export operation."""

    export_id: str = Field(min_length=1)
    status: Literal["created", "running", "completed", "failed", "cancelled"]
    exported_images: int = Field(default=0, ge=0)
    skipped_images: int = Field(default=0, ge=0)
    warnings: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()
    report_path: str | None = None
