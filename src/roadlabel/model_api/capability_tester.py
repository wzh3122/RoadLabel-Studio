"""Deterministic capability metrics and remote diagnostic probes."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from .models import CapabilityStatus, ModelAPIError, TextModelRequest, VisionModelRequest
from .redaction import redact_text
from .response_parser import extract_json_object

IOU_PASS = 0.75
IOU_WARNING = 0.50


class CapabilityResult(BaseModel):
    status: CapabilityStatus
    metrics: dict[str, float | bool | None] = Field(default_factory=dict)
    summary: str
    error: dict[str, Any] | None = None
    raw_response_redacted: str | None = None


def bbox_metrics(actual: list[float], expected: list[float]) -> dict[str, float]:
    ax1, ay1, ax2, ay2 = actual
    ex1, ey1, ex2, ey2 = expected
    intersection = max(0.0, min(ax2, ex2) - max(ax1, ex1)) * max(0.0, min(ay2, ey2) - max(ay1, ey1))
    area_a = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    area_e = max(0.0, ex2 - ex1) * max(0.0, ey2 - ey1)
    union = area_a + area_e - intersection
    iou = intersection / union if union else 0.0
    center_offset = (((ax1 + ax2 - ex1 - ex2) / 2) ** 2 + ((ay1 + ay2 - ey1 - ey2) / 2) ** 2) ** 0.5
    boundary_error = sum(abs(a - e) for a, e in zip(actual, expected, strict=True)) / 4
    return {"iou": iou, "center_offset": center_offset, "boundary_error": boundary_error}


def coordinate_status(iou: float) -> CapabilityStatus:
    return "pass" if iou >= IOU_PASS else "warning" if iou >= IOU_WARNING else "failed"


class CapabilityTester:
    def __init__(self, client: Any) -> None:
        self._client = client

    async def test_connection(self, request: TextModelRequest) -> CapabilityResult:
        try:
            response = await self._client.complete_text(request)
            return CapabilityResult(status="pass", metrics={"http_success": True}, summary="连接与最小文本请求成功", raw_response_redacted=self._safe_raw(response.text, request))
        except ModelAPIError as exc:
            return CapabilityResult(status="failed", metrics={"http_success": False}, summary=exc.message, error=exc.as_dict())

    async def test_structured_output(self, request: TextModelRequest) -> CapabilityResult:
        try:
            response = await self._client.complete_text(request)
            extract_json_object(response.text)
            return CapabilityResult(status="pass", metrics={"http_success": True, "json_parseable": True, "schema_supported": response.structured_output_supported}, summary="结构化输出可解析", raw_response_redacted=self._safe_raw(response.text, request))
        except ModelAPIError as exc:
            return CapabilityResult(status="failed", metrics={"json_parseable": False}, summary=exc.message, error=exc.as_dict())

    async def test_vision(self, request: VisionModelRequest, *, expected_color: str, expected_shape: str) -> CapabilityResult:
        """Check semantic recognition using an application-generated fixture image."""

        try:
            response = await self._client.analyze_images(request)
            value = extract_json_object(response.text)
            color_ok = str(value.get("color", "")).casefold() == expected_color.casefold()
            shape_ok = str(value.get("shape", "")).casefold() == expected_shape.casefold()
            passed = color_ok and shape_ok
            return CapabilityResult(status="pass" if passed else "failed", metrics={"color_recognized": color_ok, "shape_recognized": shape_ok}, summary="视觉识别通过" if passed else "视觉识别未达到要求", raw_response_redacted=self._safe_raw(response.text, request))
        except ModelAPIError as exc:
            return CapabilityResult(status="failed", summary=exc.message, error=exc.as_dict())

    async def test_coordinates(self, request: VisionModelRequest, expected_bbox: list[float]) -> CapabilityResult:
        """Calculate bbox diagnostics in normalized-1000 coordinates."""

        try:
            response = await self._client.analyze_images(request)
            value = extract_json_object(response.text)
            actual = [float(item) for item in value["bbox"]]
            if len(actual) != 4 or not all(0 <= item <= 1000 for item in actual):
                raise ValueError("bbox must contain four normalized coordinates")
            metrics = bbox_metrics(actual, expected_bbox)
            status = coordinate_status(metrics["iou"])
            return CapabilityResult(status=status, metrics=metrics, summary={"pass": "坐标能力通过", "warning": "坐标能力存在偏差", "failed": "坐标能力未通过"}[status], raw_response_redacted=self._safe_raw(response.text, request))
        except (KeyError, TypeError, ValueError) as exc:
            error = ModelAPIError("MODEL_COORDINATE_INVALID", "坐标测试响应无效", detail=type(exc).__name__)
            return CapabilityResult(status="failed", summary=error.message, error=error.as_dict())
        except ModelAPIError as exc:
            return CapabilityResult(status="failed", summary=exc.message, error=exc.as_dict())

    @staticmethod
    def _safe_raw(text: str, request: TextModelRequest) -> str:
        secrets = (request.config.api_key.get_secret_value(), *request.config.custom_headers.values())
        return redact_text(text, secrets)[:1000]
