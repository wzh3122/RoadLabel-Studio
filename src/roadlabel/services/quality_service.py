"""Deterministic quality metrics and recommendations."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from .common import ServiceResult, unexpected_error


class QualityDataSource(Protocol):
    def aggregate(self, project_id: str) -> dict[str, object]: ...


@dataclass(frozen=True, slots=True)
class QualityReport:
    metrics: dict[str, object]
    recommendations: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class QualityThresholds:
    minimum_class_samples: int = 20
    maximum_manual_edit_rate: float = 0.35
    maximum_api_failure_rate: float = 0.10
    maximum_json_failure_rate: float = 0.05


class QualityService:
    def __init__(self, source: QualityDataSource, defaults: QualityThresholds | None = None) -> None:
        self._source = source
        self._defaults = defaults or QualityThresholds()

    def get_quality_report(
        self, project_id: str, overrides: dict[str, float | int] | None = None
    ) -> ServiceResult[QualityReport]:
        values = self._defaults.__dict__ if hasattr(self._defaults, "__dict__") else {
            name: getattr(self._defaults, name) for name in self._defaults.__slots__
        }
        thresholds = {**values, **(overrides or {})}
        try:
            metrics = self._source.aggregate(project_id)
        except Exception:
            return ServiceResult.failure(unexpected_error("PROJECT", operation="quality_aggregate"))
        recommendations: list[str] = []
        for class_name, count in dict(metrics.get("class_counts", {})).items():
            if int(count) < int(thresholds["minimum_class_samples"]):
                recommendations.append(f"类别 {class_name} 样本过少")
        if float(metrics.get("manual_edit_rate", 0)) > float(thresholds["maximum_manual_edit_rate"]):
            recommendations.append("人工修改率偏高，请检查策略或模型能力")
        if float(metrics.get("api_failure_rate", 0)) > float(thresholds["maximum_api_failure_rate"]):
            recommendations.append("API 失败率偏高，请检查网络、限流和重试配置")
        if float(metrics.get("json_failure_rate", 0)) > float(thresholds["maximum_json_failure_rate"]):
            recommendations.append("JSON 解析失败率偏高，请收紧结构化输出约束")
        return ServiceResult.success(QualityReport(dict(metrics), tuple(recommendations)))

