"""Strict model JSON extraction and policy cross-validation."""

from __future__ import annotations

import json
import re
from typing import Any, TypeVar

from pydantic import BaseModel, Field, field_validator

from roadlabel.domain.dto import AnnotationPolicyDTO
from .models import ModelAPIError
from .redaction import redact_text

T = TypeVar("T", bound=BaseModel)


class ParsedObject(BaseModel):
    client_object_id: str
    class_id: int
    class_name: str
    bbox: tuple[float, float, float, float]
    bbox_format: str
    attributes: dict[str, Any] = {}
    confidence: float | None = Field(default=None, ge=0, le=1)
    reason: str = ""

    @field_validator("bbox")
    @classmethod
    def bbox_range(cls, value):
        if any(v < 0 or v > 1000 for v in value) or value[0] >= value[2] or value[1] >= value[3]:
            raise ValueError("invalid normalized bbox")
        return value

    @field_validator("bbox_format")
    @classmethod
    def fixed_format(cls, value):
        if value != "xyxy_normalized_1000":
            raise ValueError("unsupported bbox format")
        return value


class ParsedAnnotation(BaseModel):
    schema_version: str
    image_attributes: dict[str, Any]
    objects: list[ParsedObject]
    uncertainties: list[Any] = []


def extract_unique_json(text: str) -> dict[str, Any]:
    """Parse direct JSON or exactly one fenced JSON object."""
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        blocks = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.I | re.S)
        if len(blocks) != 1:
            raise ValueError("response must contain exactly one JSON object")
        value = json.loads(blocks[0])
    if not isinstance(value, dict):
        raise ValueError("model response must be a JSON object")
    return value


def extract_json_object(text: str) -> dict[str, Any]:
    """Parse direct JSON, one fenced object, or one balanced embedded object."""

    try:
        value = json.loads(text)
        if isinstance(value, dict):
            return value
    except json.JSONDecodeError:
        pass
    fenced = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.I | re.S)
    balanced = _balanced_objects(text)
    candidates = list(dict.fromkeys(fenced + balanced))
    if len(candidates) != 1:
        raise ModelAPIError("MODEL_JSON_AMBIGUOUS" if candidates else "MODEL_JSON_INVALID", "模型 JSON 无法可靠解析", detail=f"candidate_count={len(candidates)}", recoverable=True, suggested_action="请重试或人工检查原始响应")
    try:
        value = json.loads(candidates[0])
    except json.JSONDecodeError as exc:
        raise ModelAPIError("MODEL_JSON_INVALID", "模型 JSON 已截断或格式错误", detail=f"line={exc.lineno}, column={exc.colno}", recoverable=True, suggested_action="允许执行一次结构修复调用") from exc
    if not isinstance(value, dict):
        raise ModelAPIError("MODEL_JSON_INVALID", "模型响应必须是 JSON 对象")
    return value


def parse_model(text: str, model: type[T]) -> tuple[T, str]:
    """Validate extracted JSON and return a redacted raw copy."""

    from pydantic import ValidationError
    try:
        return model.model_validate(extract_json_object(text)), redact_text(text)[:100_000]
    except ValidationError as exc:
        raise ModelAPIError("MODEL_SCHEMA_INVALID", "模型输出未通过 Schema 校验", detail=str(exc)[:2000], recoverable=True, suggested_action="请修正策略或执行一次结构修复") from exc


def _balanced_objects(text: str) -> list[str]:
    found: list[str] = []
    depth = 0
    start: int | None = None
    in_string = False
    escaped = False
    for index, char in enumerate(text):
        if in_string:
            if escaped: escaped = False
            elif char == "\\": escaped = True
            elif char == '"': in_string = False
            continue
        if char == '"': in_string = True
        elif char == "{":
            if depth == 0: start = index
            depth += 1
        elif char == "}" and depth:
            depth -= 1
            if depth == 0 and start is not None:
                found.append(text[start:index + 1])
                start = None
    return found


def parse_annotation(text: str, policy: AnnotationPolicyDTO) -> ParsedAnnotation:
    parsed = ParsedAnnotation.model_validate(extract_unique_json(text))
    allowed = {item.class_id: item.name for item in policy.detection_classes if item.enabled}
    for obj in parsed.objects:
        if allowed.get(obj.class_id) != obj.class_name:
            raise ValueError(f"unknown or mismatched class: {obj.class_id}/{obj.class_name}")
    return parsed
