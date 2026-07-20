"""Framework-neutral in-memory annotation document."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Literal

from roadlabel.image_processing.bbox import BBox, BBoxValidationStatus

Source = Literal["model", "review_model", "human", "import"]


@dataclass(frozen=True, slots=True)
class AnnotationBox:
    id: str
    bbox: BBox
    class_id: str | int
    attributes: dict[str, Any] = field(default_factory=dict)
    source: Source = "human"
    risk: bool = False
    locked: bool = False


@dataclass(slots=True)
class EditableAnnotationDocument:
    image_size: tuple[int, int]
    boxes: list[AnnotationBox] = field(default_factory=list)
    image_attributes: dict[str, Any] = field(default_factory=dict)
    revision: int = 0
    dirty: bool = False
    human_modified: bool = False

    def __post_init__(self) -> None:
        if self.image_size[0] <= 0 or self.image_size[1] <= 0:
            raise ValueError("image_size must be positive")
        if len({box.id for box in self.boxes}) != len(self.boxes):
            raise ValueError("annotation box ids must be unique")

    def index_of(self, box_id: str) -> int:
        for index, box in enumerate(self.boxes):
            if box.id == box_id:
                return index
        raise KeyError(box_id)

    def get(self, box_id: str) -> AnnotationBox:
        return self.boxes[self.index_of(box_id)]

    def validated_box(self, box: AnnotationBox) -> AnnotationBox:
        result = box.bbox.validate(self.image_size, min_size=1.0)
        if result.status in {BBoxValidationStatus.INVALID, BBoxValidationStatus.REVIEW_REQUIRED} or result.bbox is None:
            raise ValueError(f"invalid editor bbox: {','.join(result.reasons)}")
        return replace(box, bbox=result.bbox, source="human")

    def mark_changed(self) -> None:
        self.dirty = True
        self.human_modified = True

    def serializable_snapshot(self) -> dict[str, Any]:
        return {
            "revision": self.revision,
            "image_size": list(self.image_size),
            "image_attributes": dict(self.image_attributes),
            "boxes": [
                {
                    "id": box.id, "bbox": list(box.bbox.as_tuple()), "class_id": box.class_id,
                    "attributes": dict(box.attributes), "source": box.source,
                    "risk": box.risk, "locked": box.locked,
                }
                for box in self.boxes
            ],
        }
