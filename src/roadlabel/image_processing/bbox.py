"""Pure bounding-box geometry and model-coordinate conversion."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math
from typing import Iterable


class BBoxValidationStatus(str, Enum):
    VALID = "valid"
    REPAIRED = "repaired"
    REVIEW_REQUIRED = "review_required"
    INVALID = "invalid"


@dataclass(frozen=True, slots=True)
class BBoxValidation:
    status: BBoxValidationStatus
    bbox: BBox | None
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class BBox:
    """Axis-aligned ``xyxy`` box in floating-point image pixels."""
    xmin: float
    ymin: float
    xmax: float
    ymax: float

    def __post_init__(self) -> None:
        for field_name in ("xmin", "ymin", "xmax", "ymax"):
            object.__setattr__(self, field_name, float(getattr(self, field_name)))
        if not self.is_finite:
            raise ValueError("bbox coordinates must be finite")
        if self.xmin >= self.xmax or self.ymin >= self.ymax:
            raise ValueError("bbox must have positive area")

    @property
    def width(self) -> float: return self.xmax - self.xmin
    @property
    def height(self) -> float: return self.ymax - self.ymin
    @property
    def area(self) -> float: return max(0.0, self.width) * max(0.0, self.height)
    @property
    def center(self) -> tuple[float, float]: return ((self.xmin + self.xmax) / 2, (self.ymin + self.ymax) / 2)
    @property
    def is_finite(self) -> bool: return all(math.isfinite(value) for value in self.as_tuple())
    def as_tuple(self) -> tuple[float, float, float, float]: return self.xmin, self.ymin, self.xmax, self.ymax

    def intersection(self, other: BBox) -> BBox | None:
        xmin, ymin = max(self.xmin, other.xmin), max(self.ymin, other.ymin)
        xmax, ymax = min(self.xmax, other.xmax), min(self.ymax, other.ymax)
        return BBox(xmin, ymin, xmax, ymax) if xmin < xmax and ymin < ymax else None

    def iou(self, other: BBox) -> float:
        intersection = self.intersection(other)
        if not intersection: return 0.0
        union = self.area + other.area - intersection.area
        return intersection.area / union if union > 0 else 0.0

    def clip(self, image_size: tuple[int, int] | float, height: float | None = None) -> BBox | None:
        """Clip to an image. Two numeric arguments are accepted for compatibility."""
        size = (image_size, height) if isinstance(image_size, (int, float)) else image_size
        width, resolved_height = _positive_size(size)  # type: ignore[arg-type]
        xmin, ymin = max(0, min(self.xmin, width)), max(0, min(self.ymin, resolved_height))
        xmax, ymax = max(0, min(self.xmax, width)), max(0, min(self.ymax, resolved_height))
        return BBox(xmin, ymin, xmax, ymax) if xmin < xmax and ymin < ymax else None

    def translate(self, dx: float, dy: float) -> BBox:
        return BBox(self.xmin + dx, self.ymin + dy, self.xmax + dx, self.ymax + dy)

    def scale(self, sx: float, sy: float | None = None, *, origin: tuple[float, float] = (0, 0)) -> BBox:
        sy = sx if sy is None else sy
        if not math.isfinite(sx) or not math.isfinite(sy) or sx <= 0 or sy <= 0: raise ValueError("scale factors must be positive finite values")
        ox, oy = origin
        return BBox(ox + (self.xmin - ox) * sx, oy + (self.ymin - oy) * sy,
                    ox + (self.xmax - ox) * sx, oy + (self.ymax - oy) * sy)

    def normalized(self, image_size: tuple[int, int]) -> BBox:
        width, height = _positive_size(image_size)
        return BBox(self.xmin / width, self.ymin / height, self.xmax / width, self.ymax / height)

    @classmethod
    def from_normalized_1000(cls, values: tuple[float, float, float, float], width: int, height: int) -> BBox:
        return BBoxConverter.from_normalized_1000(values, (width, height))

    def to_yolo(self, width: int, height: int) -> tuple[float, float, float, float]:
        clipped = self.clip((width, height))
        if clipped is None: raise ValueError("bbox does not intersect image")
        return ((clipped.xmin + clipped.xmax) / 2 / width, (clipped.ymin + clipped.ymax) / 2 / height,
                clipped.width / width, clipped.height / height)

    def validate(self, image_size: tuple[int, int], *, repair_tolerance: float = 0.02,
                 min_size: float = 1.0, max_area_ratio: float = 0.98) -> BBoxValidation:
        width, height = _positive_size(image_size)
        if not self.is_finite: return BBoxValidation(BBoxValidationStatus.INVALID, None, ("non_finite",))
        if self.width <= 0 or self.height <= 0:
            reason = "coordinate_order" if self.width < 0 or self.height < 0 else "zero_area"
            return BBoxValidation(BBoxValidationStatus.REVIEW_REQUIRED if reason == "coordinate_order" else BBoxValidationStatus.INVALID, None, (reason,))
        clipped = self.clip(image_size)
        if clipped is None: return BBoxValidation(BBoxValidationStatus.INVALID, None, ("outside_image",))
        overflow = max(-self.xmin, -self.ymin, self.xmax - width, self.ymax - height, 0)
        reasons: list[str] = []
        if clipped.width < min_size or clipped.height < min_size: reasons.append("too_small")
        if clipped.area / (width * height) > max_area_ratio: reasons.append("too_large")
        if overflow:
            if max(overflow / width, overflow / height) <= repair_tolerance and not reasons:
                return BBoxValidation(BBoxValidationStatus.REPAIRED, clipped, ("clipped_to_image",))
            reasons.append("severe_out_of_bounds")
        return BBoxValidation(BBoxValidationStatus.REVIEW_REQUIRED, clipped, tuple(reasons)) if reasons else BBoxValidation(BBoxValidationStatus.VALID, self)

    @classmethod
    def validate_candidate(cls, values: Iterable[float], image_size: tuple[int, int], **kwargs: float) -> BBoxValidation:
        """Classify untrusted raw coordinates without weakening ``BBox`` invariants."""
        try:
            coordinates = tuple(float(value) for value in values)
        except (TypeError, ValueError, OverflowError):
            return BBoxValidation(BBoxValidationStatus.INVALID, None, ("non_numeric",))
        if len(coordinates) != 4 or not all(math.isfinite(value) for value in coordinates):
            return BBoxValidation(BBoxValidationStatus.INVALID, None, ("non_finite",))
        xmin, ymin, xmax, ymax = coordinates
        if xmin == xmax or ymin == ymax:
            return BBoxValidation(BBoxValidationStatus.INVALID, None, ("zero_area",))
        if xmin > xmax or ymin > ymax:
            return BBoxValidation(BBoxValidationStatus.REVIEW_REQUIRED, None, ("coordinate_order",))
        return cls(xmin, ymin, xmax, ymax).validate(image_size, **kwargs)


class BBoxConverter:
    MODEL_EXTENT = 1000.0

    @classmethod
    def from_normalized_1000(cls, box: BBox | Iterable[float], image_size: tuple[int, int]) -> BBox:
        width, height = _positive_size(image_size); source = box if isinstance(box, BBox) else BBox(*box)
        return BBox(source.xmin * width / cls.MODEL_EXTENT, source.ymin * height / cls.MODEL_EXTENT,
                    source.xmax * width / cls.MODEL_EXTENT, source.ymax * height / cls.MODEL_EXTENT)

    @classmethod
    def to_normalized_1000(cls, box: BBox, image_size: tuple[int, int]) -> BBox:
        width, height = _positive_size(image_size)
        return BBox(box.xmin * cls.MODEL_EXTENT / width, box.ymin * cls.MODEL_EXTENT / height,
                    box.xmax * cls.MODEL_EXTENT / width, box.ymax * cls.MODEL_EXTENT / height)


def _positive_size(image_size: tuple[float, float]) -> tuple[float, float]:
    width, height = image_size
    if width is None or height is None or width <= 0 or height <= 0: raise ValueError("image dimensions must be positive")
    return float(width), float(height)
