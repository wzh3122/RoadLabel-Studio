"""Pydantic boundary objects. Secrets are intentionally absent."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator, model_validator


def new_id() -> str:
    return str(uuid4())


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class ProjectStatus(StrEnum):
    DRAFT = "draft"
    READY = "ready"
    ANNOTATING = "annotating"
    REVIEWING = "reviewing"
    EXPORTABLE = "exportable"
    ARCHIVED = "archived"


class TaskStatus(StrEnum):
    CREATED = "created"
    QUEUED = "queued"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    COMPLETED_WITH_ERRORS = "completed_with_errors"
    FAILED = "failed"


class ReviewStatus(StrEnum):
    PENDING = "pending"
    REVIEW_REQUIRED = "review_required"
    CONFIRMED = "confirmed"


class RiskLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    BLOCKED = "blocked"


class ProjectDTO(BaseModel):
    id: str = Field(default_factory=new_id)
    name: str = Field(min_length=1, max_length=120)
    root_path: str
    status: ProjectStatus = ProjectStatus.DRAFT
    version: int = 1

    @field_validator("root_path")
    @classmethod
    def absolute_root(cls, value: str) -> str:
        path = Path(value).resolve()
        if not path.is_absolute():
            raise ValueError("project root must be absolute")
        return str(path)


class ModelProfileDTO(BaseModel):
    """Persistable model configuration; deliberately has no api_key field."""

    model_config = ConfigDict(extra="forbid")
    id: str = Field(default_factory=new_id)
    base_url: HttpUrl
    model_name: str = Field(min_length=1)
    timeout_seconds: int = Field(default=60, ge=10, le=600)
    max_concurrency: int = Field(default=2, ge=1, le=16)
    max_retries: int = Field(default=2, ge=0, le=5)
    max_output_tokens: int = Field(default=2048, gt=0)
    image_max_side: int = Field(default=1536, ge=512, le=4096)
    jpeg_quality: int = Field(default=85, ge=50, le=100)
    custom_headers_redacted: dict[str, str] = {}
    credential_ref: str | None = None
    enabled: bool = True
    bbox_risk_override: bool = False
    diagnostics_summary: dict[str, str] = {}
    version: int = 1


class AttributeDefinitionDTO(BaseModel):
    name: str
    display_name: str
    type: str
    options: list[str] = []
    required: bool = False
    allow_unknown: bool = True
    criteria: str = ""


class DetectionClassDTO(BaseModel):
    id: str = Field(default_factory=new_id)
    class_id: int = Field(ge=0)
    name: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    display_name: str
    enabled: bool = True
    attributes: list[AttributeDefinitionDTO] = []


class AnnotationPolicyDTO(BaseModel):
    id: str = Field(default_factory=new_id)
    version_number: int = Field(default=1, ge=1)
    status: str = "draft"
    domain: str = "road"
    image_fields: list[AttributeDefinitionDTO] = []
    detection_classes: list[DetectionClassDTO]
    review_policy: dict[str, Any] = {}
    prompt_options: dict[str, Any] = {}
    source_prompt: str = ""
    schema_version: str = "1.0"

    @model_validator(mode="after")
    def unique_classes(self) -> "AnnotationPolicyDTO":
        ids = [item.class_id for item in self.detection_classes]
        names = [item.name for item in self.detection_classes]
        if len(ids) != len(set(ids)) or len(names) != len(set(names)):
            raise ValueError("class_id and class name must be unique")
        return self


class ImageAssetDTO(BaseModel):
    id: str = Field(default_factory=new_id)
    path: str
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    sha256: str
    status: str = "imported"
    review_status: ReviewStatus = ReviewStatus.PENDING


class AnnotationObjectDTO(BaseModel):
    id: str = Field(default_factory=new_id)
    class_ref_id: str
    class_id_snapshot: int = Field(ge=0)
    class_name_snapshot: str
    bbox_xyxy: tuple[float, float, float, float]
    attributes: dict[str, Any] = {}
    model_confidence: float | None = Field(default=None, ge=0, le=1)
    risk_level: RiskLevel = RiskLevel.MEDIUM
    source: str = "model"
    review_status: ReviewStatus = ReviewStatus.PENDING
    locked: bool = False
    version: int = 1

    @field_validator("bbox_xyxy")
    @classmethod
    def valid_bbox(cls, value: tuple[float, float, float, float]):
        x1, y1, x2, y2 = value
        if x1 >= x2 or y1 >= y2:
            raise ValueError("bbox must have positive area")
        return value


class ImageAnnotationDTO(BaseModel):
    image_id: str
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    policy_version_id: str
    image_attributes: dict[str, Any] = {}
    objects: list[AnnotationObjectDTO] = []
    source: str = "model"
    risk_level: RiskLevel = RiskLevel.MEDIUM
    review_status: ReviewStatus = ReviewStatus.PENDING
    version: int = 1


class TaskItemDTO(BaseModel):
    id: str = Field(default_factory=new_id)
    task_id: str
    image_id: str
    slice_id: str = "full"
    stage: str = "annotation"
    status: str = "queued"
    attempt_count: int = 0
    idempotency_key: str


class TaskDTO(BaseModel):
    id: str = Field(default_factory=new_id)
    project_id: str
    task_type: str
    status: TaskStatus = TaskStatus.CREATED
    items: list[TaskItemDTO] = []
    created_at: datetime = Field(default_factory=utc_now)


class ModelRequestDTO(BaseModel):
    request_id: str = Field(default_factory=new_id)
    request_type: str
    model_name: str
    image_count: int = 0


class ModelResponseDTO(BaseModel):
    request_id: str
    text: str
    status_code: int
    usage: dict[str, Any] | None = None


class ReviewRecordDTO(BaseModel):
    id: str = Field(default_factory=new_id)
    image_id: str
    action: str
    before: dict[str, Any] = {}
    after: dict[str, Any] = {}
    reason: str = ""
    created_at: datetime = Field(default_factory=utc_now)


class ExportRequestDTO(BaseModel):
    target_dir: str
    formats: set[str] = {"yolo", "voc", "jsonl"}
    split_ratios: tuple[float, float, float] = (0.8, 0.1, 0.1)
    seed: int = 42
    include_statuses: set[ReviewStatus] = {ReviewStatus.CONFIRMED}

    @model_validator(mode="after")
    def valid_export(self) -> "ExportRequestDTO":
        if not self.formats <= {"yolo", "voc", "jsonl"}:
            raise ValueError("unsupported export format")
        if abs(sum(self.split_ratios) - 1.0) > 1e-9 or self.split_ratios[0] <= 0:
            raise ValueError("split ratios must sum to 1 and train must be positive")
        return self


class ExportReportDTO(BaseModel):
    target_dir: str
    image_count: int
    object_count: int
    warnings: list[str] = []
    snapshot_hash: str


DEFAULT_CLASSES = [
    DetectionClassDTO(class_id=0, name="crack", display_name="裂缝"),
    DetectionClassDTO(class_id=1, name="pothole", display_name="坑槽"),
    DetectionClassDTO(class_id=2, name="traffic_sign", display_name="交通标志牌"),
    DetectionClassDTO(class_id=3, name="manhole_cover", display_name="井盖"),
    DetectionClassDTO(class_id=4, name="road_marking", display_name="道路标线"),
    DetectionClassDTO(class_id=5, name="guardrail", display_name="护栏"),
]
