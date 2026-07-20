"""Framework-neutral image/scene/viewport affine transform."""

from __future__ import annotations

from dataclasses import dataclass
import math

from .bbox import BBox


@dataclass(frozen=True, slots=True)
class ImageTransform:
    """Uniform zoom and viewport translation; data boxes remain unchanged."""

    scale: float = 1.0
    offset_x: float = 0.0
    offset_y: float = 0.0

    def __post_init__(self) -> None:
        if not math.isfinite(self.scale) or self.scale <= 0:
            raise ValueError("scale must be a positive finite value")

    def image_to_view(self, point: tuple[float, float]) -> tuple[float, float]:
        x, y = point
        return x * self.scale + self.offset_x, y * self.scale + self.offset_y

    def view_to_image(self, point: tuple[float, float]) -> tuple[float, float]:
        x, y = point
        return (x - self.offset_x) / self.scale, (y - self.offset_y) / self.scale

    def bbox_image_to_view(self, bbox: BBox) -> BBox:
        left, top = self.image_to_view((bbox.xmin, bbox.ymin))
        right, bottom = self.image_to_view((bbox.xmax, bbox.ymax))
        return BBox(left, top, right, bottom)

    def zoom_about(self, view_point: tuple[float, float], factor: float, *, minimum: float = 0.05, maximum: float = 32.0) -> ImageTransform:
        image_point = self.view_to_image(view_point)
        new_scale = min(max(self.scale * factor, minimum), maximum)
        return ImageTransform(
            new_scale,
            view_point[0] - image_point[0] * new_scale,
            view_point[1] - image_point[1] * new_scale,
        )
