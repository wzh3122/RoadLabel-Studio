"""SQLAlchemy 2.x schema for one RoadLabel Studio project database."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import JSON, Boolean, CheckConstraint, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint, event, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.schema import DDL
from sqlalchemy.types import TypeDecorator


def new_id() -> str:
    return str(uuid4())


def utc_now() -> datetime:
    return datetime.now(UTC)


class UTCDateTime(TypeDecorator[datetime]):
    """Persist timezone-aware datetimes as canonical UTC ISO-8601 text."""

    impl = String(32)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Any) -> str | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("datetime must be timezone-aware")
        return value.astimezone(UTC).isoformat().replace("+00:00", "Z")

    def process_result_value(self, value: str | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        return datetime.fromisoformat(value.replace("Z", "+00:00"))


class Base(DeclarativeBase):
    pass


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, onupdate=utc_now, nullable=False)


class VersionMixin:
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class SchemaMeta(Base):
    __tablename__ = "schema_meta"
    key: Mapped[str] = mapped_column(String, primary_key=True)
    value: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, onupdate=utc_now, nullable=False)


class Project(TimestampMixin, VersionMixin, Base):
    __tablename__ = "projects"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String, nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    root_path: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String, default="draft", nullable=False)
    active_policy_version_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("policy_versions.id", ondelete="RESTRICT"))
    active_model_profile_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("model_profiles.id", ondelete="RESTRICT"))
    settings_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    last_opened_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class ModelProfile(TimestampMixin, VersionMixin, Base):
    __tablename__ = "model_profiles"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    base_url: Mapped[str] = mapped_column(Text, nullable=False)
    model_name: Mapped[str] = mapped_column(String, nullable=False)
    timeout_seconds: Mapped[float] = mapped_column(Float, default=60, nullable=False)
    max_concurrency: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    max_retries: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    max_output_tokens: Mapped[int] = mapped_column(Integer, default=4096, nullable=False)
    image_max_side: Mapped[int] = mapped_column(Integer, default=2048, nullable=False)
    jpeg_quality: Mapped[int] = mapped_column(Integer, default=90, nullable=False)
    custom_headers_encrypted_or_redacted_json: Mapped[dict[str, str]] = mapped_column(JSON, default=dict, nullable=False)
    credential_ref: Mapped[str] = mapped_column(String, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    bbox_risk_override: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    __table_args__ = (
        CheckConstraint("timeout_seconds > 0", name="ck_profile_timeout"),
        CheckConstraint("max_concurrency >= 1", name="ck_profile_concurrency"),
        CheckConstraint("jpeg_quality BETWEEN 1 AND 100", name="ck_profile_jpeg_quality"),
        Index("uq_model_profile_one_enabled", "project_id", unique=True, sqlite_where=text("enabled = 1")),
    )


class ModelDiagnostic(TimestampMixin, Base):
    __tablename__ = "model_diagnostics"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    model_profile_id: Mapped[str] = mapped_column(String(36), ForeignKey("model_profiles.id", ondelete="CASCADE"), nullable=False)
    profile_version: Mapped[int] = mapped_column(Integer, nullable=False)
    test_type: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    metrics_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    summary: Mapped[str | None] = mapped_column(Text)
    error_code: Mapped[str | None] = mapped_column(String)
    detail_redacted: Mapped[str | None] = mapped_column(Text)
    response_excerpt_redacted: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    is_stale: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    __table_args__ = (Index("ix_diagnostics_profile_type_started", "model_profile_id", "test_type", "started_at"),)


class Policy(TimestampMixin, Base):
    __tablename__ = "policies"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String, nullable=False)


class PolicyVersion(TimestampMixin, Base):
    __tablename__ = "policy_versions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    policy_id: Mapped[str] = mapped_column(String(36), ForeignKey("policies.id", ondelete="CASCADE"), nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String, default="draft", nullable=False)
    source_prompt: Mapped[str] = mapped_column(Text, default="", nullable=False)
    policy_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    schema_version: Mapped[str] = mapped_column(String, nullable=False)
    validation_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    locked_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    __table_args__ = (UniqueConstraint("policy_id", "version_number", name="uq_policy_version"),)


class Image(TimestampMixin, VersionMixin, Base):
    __tablename__ = "images"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    relative_or_external_path: Mapped[str] = mapped_column(Text, nullable=False)
    path_kind: Mapped[str] = mapped_column(String, nullable=False)
    file_name: Mapped[str] = mapped_column(String, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    perceptual_hash: Mapped[str | None] = mapped_column(String)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    format: Mapped[str] = mapped_column(String, nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    exif_orientation: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    status: Mapped[str] = mapped_column(String, default="imported", nullable=False)
    review_status: Mapped[str] = mapped_column(String, default="pending", nullable=False)
    duplicate_of_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("images.id", ondelete="SET NULL"))
    error_code: Mapped[str | None] = mapped_column(String)
    error_message: Mapped[str | None] = mapped_column(Text)
    imported_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)
    __table_args__ = (
        CheckConstraint("width > 0 AND height > 0 AND file_size >= 0", name="ck_image_dimensions"),
        Index("ix_images_project_status", "project_id", "status"),
        Index("ix_images_project_sha256", "project_id", "sha256"),
        Index("ix_images_file_name", "file_name"),
    )


class ImageAttributeValue(TimestampMixin, VersionMixin, Base):
    __tablename__ = "image_attribute_values"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    image_id: Mapped[str] = mapped_column(String(36), ForeignKey("images.id", ondelete="CASCADE"), nullable=False)
    policy_version_id: Mapped[str] = mapped_column(String(36), ForeignKey("policy_versions.id", ondelete="RESTRICT"), nullable=False)
    field_name: Mapped[str] = mapped_column(String, nullable=False)
    value_json: Mapped[Any] = mapped_column(JSON, nullable=False)
    source: Mapped[str] = mapped_column(String, nullable=False)
    risk_level: Mapped[str] = mapped_column(String, nullable=False)
    review_status: Mapped[str] = mapped_column(String, nullable=False)
    __table_args__ = (UniqueConstraint("image_id", "policy_version_id", "field_name", name="uq_image_attribute"),)


class AnnotationSet(TimestampMixin, VersionMixin, Base):
    __tablename__ = "annotation_sets"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    image_id: Mapped[str] = mapped_column(String(36), ForeignKey("images.id", ondelete="CASCADE"), nullable=False)
    policy_version_id: Mapped[str] = mapped_column(String(36), ForeignKey("policy_versions.id", ondelete="RESTRICT"), nullable=False)
    source: Mapped[str] = mapped_column(String, nullable=False)
    parent_set_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("annotation_sets.id", ondelete="SET NULL"))
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    risk_level: Mapped[str] = mapped_column(String, nullable=False)
    review_status: Mapped[str] = mapped_column(String, nullable=False)
    model_request_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("model_requests.id", ondelete="SET NULL"))
    __table_args__ = (
        CheckConstraint("source IN ('model','review_model','human','import')", name="ck_annotation_set_source"),
        Index("uq_annotation_set_one_active", "image_id", unique=True, sqlite_where=text("is_active = 1")),
    )


class Annotation(TimestampMixin, VersionMixin, Base):
    __tablename__ = "annotations"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    annotation_set_id: Mapped[str] = mapped_column(String(36), ForeignKey("annotation_sets.id", ondelete="CASCADE"), nullable=False)
    class_definition_id: Mapped[str] = mapped_column(String(36), nullable=False)
    class_id_snapshot: Mapped[int] = mapped_column(Integer, nullable=False)
    class_name_snapshot: Mapped[str] = mapped_column(String, nullable=False)
    xmin: Mapped[float] = mapped_column(Float, nullable=False)
    ymin: Mapped[float] = mapped_column(Float, nullable=False)
    xmax: Mapped[float] = mapped_column(Float, nullable=False)
    ymax: Mapped[float] = mapped_column(Float, nullable=False)
    model_confidence: Mapped[float | None] = mapped_column(Float)
    risk_level: Mapped[str] = mapped_column(String, nullable=False)
    source: Mapped[str] = mapped_column(String, nullable=False)
    review_status: Mapped[str] = mapped_column(String, nullable=False)
    locked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    client_object_id: Mapped[str | None] = mapped_column(String)
    __table_args__ = (
        CheckConstraint("xmin < xmax AND ymin < ymax", name="ck_annotation_bbox_order"),
        CheckConstraint("model_confidence IS NULL OR (model_confidence >= 0 AND model_confidence <= 1)", name="ck_annotation_confidence"),
        Index("ix_annotations_set", "annotation_set_id"),
        Index("ix_annotations_class", "class_definition_id"),
        Index("ix_annotations_risk", "risk_level"),
    )


class AnnotationAttributeValue(TimestampMixin, VersionMixin, Base):
    __tablename__ = "annotation_attribute_values"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    annotation_id: Mapped[str] = mapped_column(String(36), ForeignKey("annotations.id", ondelete="CASCADE"), nullable=False)
    field_name: Mapped[str] = mapped_column(String, nullable=False)
    value_json: Mapped[Any] = mapped_column(JSON, nullable=False)
    source: Mapped[str] = mapped_column(String, nullable=False)
    __table_args__ = (UniqueConstraint("annotation_id", "field_name", name="uq_annotation_attribute"),)


class Task(TimestampMixin, Base):
    __tablename__ = "tasks"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    task_type: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    policy_version_id: Mapped[str] = mapped_column(String(36), ForeignKey("policy_versions.id", ondelete="RESTRICT"), nullable=False)
    model_profile_id: Mapped[str] = mapped_column(String(36), ForeignKey("model_profiles.id", ondelete="RESTRICT"), nullable=False)
    model_profile_snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    config_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    total_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completed_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    review_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    cancelled_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    error_code: Mapped[str | None] = mapped_column(String)
    error_message: Mapped[str | None] = mapped_column(Text)


class TaskItem(TimestampMixin, Base):
    __tablename__ = "task_items"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    task_id: Mapped[str] = mapped_column(String(36), ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False)
    image_id: Mapped[str] = mapped_column(String(36), ForeignKey("images.id", ondelete="RESTRICT"), nullable=False)
    slice_id: Mapped[str | None] = mapped_column(String(36))
    stage: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    input_snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    result_annotation_set_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("annotation_sets.id", ondelete="SET NULL"))
    error_code: Mapped[str | None] = mapped_column(String)
    error_message: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    __table_args__ = (Index("ix_task_items_claim", "task_id", "status", "created_at"),)


class ModelRequest(TimestampMixin, Base):
    __tablename__ = "model_requests"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    task_item_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("task_items.id", ondelete="SET NULL"))
    request_type: Mapped[str] = mapped_column(String, nullable=False)
    request_id: Mapped[str] = mapped_column(String, nullable=False)
    model_profile_id: Mapped[str] = mapped_column(String(36), ForeignKey("model_profiles.id", ondelete="RESTRICT"), nullable=False)
    model_name_snapshot: Mapped[str] = mapped_column(String, nullable=False)
    endpoint_host: Mapped[str] = mapped_column(String, nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    http_status: Mapped[int | None] = mapped_column(Integer)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    input_image_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    token_usage_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    raw_response_path: Mapped[str | None] = mapped_column(Text)
    response_excerpt_redacted: Mapped[str | None] = mapped_column(Text)
    error_code: Mapped[str | None] = mapped_column(String)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class Review(TimestampMixin, Base):
    __tablename__ = "reviews"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    image_id: Mapped[str] = mapped_column(String(36), ForeignKey("images.id", ondelete="RESTRICT"), nullable=False)
    annotation_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("annotations.id", ondelete="RESTRICT"))
    annotation_set_id: Mapped[str] = mapped_column(String(36), ForeignKey("annotation_sets.id", ondelete="RESTRICT"), nullable=False)
    action: Mapped[str] = mapped_column(String, nullable=False)
    before_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    after_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    reason: Mapped[str | None] = mapped_column(Text)
    actor_type: Mapped[str] = mapped_column(String, nullable=False)
    __table_args__ = (CheckConstraint("actor_type IN ('human','system')", name="ck_review_actor"),)


class OperationHistory(TimestampMixin, Base):
    __tablename__ = "operation_history"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    image_id: Mapped[str] = mapped_column(String(36), ForeignKey("images.id", ondelete="CASCADE"), nullable=False)
    group_id: Mapped[str] = mapped_column(String(36), nullable=False)
    operation_type: Mapped[str] = mapped_column(String, nullable=False)
    forward_patch_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    reverse_patch_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    applied: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    __table_args__ = (UniqueConstraint("image_id", "group_id", "sequence", name="uq_history_sequence"),)


class ExportRecord(TimestampMixin, Base):
    __tablename__ = "export_records"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    request_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    target_path: Mapped[str] = mapped_column(Text, nullable=False)
    report_path: Mapped[str | None] = mapped_column(Text)
    validation_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    error_code: Mapped[str | None] = mapped_column(String)
    error_message: Mapped[str | None] = mapped_column(Text)


event.listen(
    PolicyVersion.__table__,
    "after_create",
    DDL("""
    CREATE TRIGGER policy_versions_frozen_payload
    BEFORE UPDATE OF policy_json, source_prompt, schema_version ON policy_versions
    WHEN OLD.status IN ('published', 'locked', 'superseded')
      OR NEW.status IN ('published', 'locked', 'superseded')
    BEGIN SELECT RAISE(ABORT, 'published policy version is immutable'); END
    """),
)
event.listen(
    Annotation.__table__,
    "after_create",
    DDL("""
    CREATE TRIGGER annotations_protect_history
    BEFORE UPDATE ON annotations
    WHEN OLD.locked = 1
      OR EXISTS (
          SELECT 1 FROM annotation_sets
          WHERE annotation_sets.id = OLD.annotation_set_id
            AND annotation_sets.is_active = 0
      )
    BEGIN SELECT RAISE(ABORT, 'historical or locked annotation is immutable'); END
    """),
)
event.listen(
    Task.__table__,
    "after_create",
    DDL("""
    CREATE TRIGGER tasks_snapshot_immutable
    BEFORE UPDATE OF policy_version_id, model_profile_id,
                     model_profile_snapshot_json, config_json ON tasks
    BEGIN SELECT RAISE(ABORT, 'task snapshot is immutable'); END
    """),
)
event.listen(
    Review.__table__,
    "after_create",
    DDL("""
    CREATE TRIGGER reviews_no_update
    BEFORE UPDATE ON reviews
    BEGIN SELECT RAISE(ABORT, 'review records are immutable'); END
    """),
)
event.listen(
    Review.__table__,
    "after_create",
    DDL("""
    CREATE TRIGGER reviews_no_delete
    BEFORE DELETE ON reviews
    BEGIN SELECT RAISE(ABORT, 'review records are immutable'); END
    """),
)
