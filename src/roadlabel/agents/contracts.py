"""Module-private agent contracts pending shared DTO integration."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from roadlabel.model_api.models import PreparedImage, RuntimeModelConfig


class PolicyClass(BaseModel):
    class_id: int = Field(ge=0)
    name: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    display_name: str
    enabled: bool = True
    attributes: dict[str, list[str]] = Field(default_factory=dict)


class PolicyDefinition(BaseModel):
    version: str
    classes: list[PolicyClass]
    image_attributes: dict[str, list[str]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def unique_classes(self) -> "PolicyDefinition":
        ids = [item.class_id for item in self.classes]
        names = [item.name for item in self.classes]
        if len(ids) != len(set(ids)) or len(names) != len(set(names)):
            raise ValueError("class ids and names must be unique")
        return self


class PolicyCompileRequest(BaseModel):
    config: RuntimeModelConfig
    request_id: str
    conversation: list[dict[str, str]] = Field(default_factory=list)
    current_policy: dict[str, Any]
    road_template: dict[str, Any]
    latest_message: str


class PolicyProposal(BaseModel):
    summary: str
    patch: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    clarifications: list[str] = Field(default_factory=list)
    proposed_policy: PolicyDefinition


class PreflightRequest(BaseModel):
    config: RuntimeModelConfig
    request_id: str
    project_summary: dict[str, Any]
    policy: PolicyDefinition
    image_statistics: dict[str, Any]
    diagnostics: dict[str, Any]
    task_parameters: dict[str, Any]


class PreflightResult(BaseModel):
    executable: bool
    blockers: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    recommended_mode: Literal["whole_image", "sliced"]
    recommended_sample_size: int = Field(ge=1)
    complexity_risks: list[str] = Field(default_factory=list)


class AnnotationObject(BaseModel):
    client_object_id: str
    class_id: int = Field(ge=0)
    class_name: str
    bbox: tuple[float, float, float, float]
    bbox_format: Literal["xyxy_normalized_1000"]
    attributes: dict[str, Any] = Field(default_factory=dict)
    confidence: float | None = Field(default=None, ge=0, le=1)
    reason: str = ""

    @model_validator(mode="after")
    def validate_bbox(self) -> "AnnotationObject":
        x1, y1, x2, y2 = self.bbox
        if not all(0 <= value <= 1000 for value in self.bbox) or x1 >= x2 or y1 >= y2:
            raise ValueError("bbox must be ordered xyxy coordinates within 0..1000")
        return self


class AnnotationCandidate(BaseModel):
    schema_version: Literal["1.0"]
    image_attributes: dict[str, Any] = Field(default_factory=dict)
    objects: list[AnnotationObject] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)


class AnnotationRequest(BaseModel):
    config: RuntimeModelConfig
    request_id: str
    policy: PolicyDefinition
    image: PreparedImage


class ReviewRequest(AnnotationRequest):
    original: AnnotationCandidate
    issues: list[str]


class ReviewCandidate(BaseModel):
    decision: Literal["accept", "modify", "uncertain"]
    issues: list[str] = Field(default_factory=list)
    corrected_candidate: AnnotationCandidate | None = None
    same_model_limitation: str = "同模型复核存在相关性偏差，不能视为独立真值"


class RiskSignals(BaseModel):
    parseable: bool = True
    vision_capable: bool = True
    policy_valid: bool = True
    classes_valid: bool = True
    coordinates_valid: bool = True
    severe_out_of_bounds: bool = False
    confidence: float | None = None
    review_consistent: bool | None = None
    coordinate_difference: float = 0.0
    image_quality_poor: bool = False
    override_risk: bool = False


class RiskResult(BaseModel):
    level: Literal["low", "medium", "high", "blocked"]
    reason_codes: list[str]
