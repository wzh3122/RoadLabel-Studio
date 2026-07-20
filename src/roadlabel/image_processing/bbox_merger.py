"""Conservative duplicate detection and high-IoU box fusion."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from .bbox import BBox


class MergeAction(str, Enum):
    MERGED = "merged"
    REVIEW = "review"


@dataclass(frozen=True, slots=True)
class BBoxMergeConfig:
    iou_threshold: float = 0.5
    use_weighted_fusion: bool = False
    boundary_suggestions: bool = True
    boundary_distance: float = 12.0

    def __post_init__(self) -> None:
        if not 0 <= self.iou_threshold <= 1 or self.boundary_distance < 0:
            raise ValueError("invalid merge configuration")


@dataclass(frozen=True, slots=True)
class BoxCandidate:
    bbox: BBox
    class_id: str | int
    confidence: float | None = None
    risk: float = 0.0
    attributes: dict[str, Any] = field(default_factory=dict)
    slice_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class MergeResult:
    action: MergeAction
    candidate: BoxCandidate | None
    source_indices: tuple[int, int]
    reasons: tuple[str, ...]


class BBoxMerger:
    def __init__(self, config: BBoxMergeConfig | None = None) -> None:
        self.config = config or BBoxMergeConfig()

    def evaluate(self, left: BoxCandidate, right: BoxCandidate, *, source_indices: tuple[int, int] = (0, 1)) -> MergeResult | None:
        if left.class_id != right.class_id:
            return None
        iou = left.bbox.iou(right.bbox)
        conflicts = tuple(
            key for key in left.attributes.keys() & right.attributes.keys() if left.attributes[key] != right.attributes[key]
        )
        if iou >= self.config.iou_threshold:
            if conflicts:
                return MergeResult(MergeAction.REVIEW, None, source_indices, ("attribute_conflict", *conflicts))
            return MergeResult(MergeAction.MERGED, self._merge(left, right), source_indices, ("high_iou",))
        if self.config.boundary_suggestions and _near_boundary(left.bbox, right.bbox, self.config.boundary_distance):
            return MergeResult(MergeAction.REVIEW, None, source_indices, ("possible_cross_tile_duplicate",))
        return None

    def find(self, candidates: list[BoxCandidate]) -> tuple[MergeResult, ...]:
        results: list[MergeResult] = []
        for i, left in enumerate(candidates):
            for j in range(i + 1, len(candidates)):
                result = self.evaluate(left, candidates[j], source_indices=(i, j))
                if result:
                    results.append(result)
        return tuple(results)

    def _merge(self, left: BoxCandidate, right: BoxCandidate) -> BoxCandidate:
        if self.config.use_weighted_fusion:
            lw = max(left.confidence or 0.0, 1e-6)
            rw = max(right.confidence or 0.0, 1e-6)
            total = lw + rw
            bbox = BBox(*[(a * lw + b * rw) / total for a, b in zip(left.bbox.as_tuple(), right.bbox.as_tuple())])
            chosen = left if lw >= rw else right
        else:
            chosen = min((left, right), key=lambda item: (item.risk, -(item.confidence or 0.0)))
            bbox = chosen.bbox
        return BoxCandidate(
            bbox=bbox,
            class_id=chosen.class_id,
            confidence=max(v for v in (left.confidence, right.confidence) if v is not None) if any(v is not None for v in (left.confidence, right.confidence)) else None,
            risk=max(left.risk, right.risk),
            attributes=dict(chosen.attributes),
            slice_ids=tuple(dict.fromkeys((*left.slice_ids, *right.slice_ids))),
        )


def _near_boundary(left: BBox, right: BBox, distance: float) -> bool:
    horizontal_gap = max(left.xmin - right.xmax, right.xmin - left.xmax, 0.0)
    vertical_gap = max(left.ymin - right.ymax, right.ymin - left.ymax, 0.0)
    vertical_overlap = min(left.ymax, right.ymax) - max(left.ymin, right.ymin)
    horizontal_overlap = min(left.xmax, right.xmax) - max(left.xmin, right.xmin)
    return (horizontal_gap <= distance and vertical_overlap > 0) or (vertical_gap <= distance and horizontal_overlap > 0)
