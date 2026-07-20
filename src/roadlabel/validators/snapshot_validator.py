"""Blocking checks performed before any export write."""

from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path
from typing import Iterable

from PIL import Image, UnidentifiedImageError

from roadlabel.exporters.snapshot import ExportSnapshot
from roadlabel.image_processing.bbox import BBox


def validate_snapshot(snapshot: ExportSnapshot) -> list[str]:
    errors: list[str] = []
    class_ids = {item.class_id for item in snapshot.classes if item.enabled}
    if not class_ids:
        errors.append("EXPORT_NO_CLASSES")
    names: set[str] = set()
    for image in snapshot.images:
        if image.export_name in names:
            errors.append(f"EXPORT_DUPLICATE_NAME:{image.export_name}")
        names.add(image.export_name)
        if not Path(image.source_path).is_file():
            errors.append(f"EXPORT_IMAGE_MISSING:{image.id}")
        for obj in image.objects:
            if obj.class_id_snapshot not in class_ids:
                errors.append(f"EXPORT_UNKNOWN_CLASS:{image.id}:{obj.id}")
            try:
                box = BBox(*obj.bbox_xyxy)
                box.clip(image.width, image.height)
            except ValueError:
                errors.append(f"EXPORT_INVALID_BBOX:{image.id}:{obj.id}")
    return errors


@dataclass(frozen=True, slots=True)
class ValidationIssue:
    code: str
    severity: str
    message: str
    image_id: str | None = None
    object_id: str | None = None
    suggested_action: str = ""

    def as_dict(self) -> dict[str, str | None]:
        return {
            "code": self.code,
            "severity": self.severity,
            "message": self.message,
            "image_id": self.image_id,
            "object_id": self.object_id,
            "suggested_action": self.suggested_action,
        }


def has_errors(issues: Iterable[ValidationIssue]) -> bool:
    return any(issue.severity == "error" for issue in issues)


class SnapshotValidator:
    """Structured validation used by the atomic coordinator."""

    def validate(self, snapshot: ExportSnapshot, include_statuses: Iterable[str]) -> list[ValidationIssue]:
        issues: list[ValidationIssue] = []
        included = {str(getattr(value, "value", value)) for value in include_statuses}
        class_ids: dict[int, str] = {}
        class_names: dict[str, int] = {}
        for item in snapshot.classes:
            if item.class_id in class_ids and class_ids[item.class_id] != item.name:
                issues.append(self._issue("CLASS_ID_CONFLICT", "class_id maps to multiple names"))
            if item.name in class_names and class_names[item.name] != item.class_id:
                issues.append(self._issue("CLASS_NAME_CONFLICT", "class name maps to multiple IDs"))
            if item.enabled:
                class_ids[item.class_id] = item.name
                class_names[item.name] = item.class_id
        selected = [image for image in snapshot.images if str(getattr(image.review_status, "value", image.review_status)) in included]
        if not selected:
            issues.append(self._issue("NO_INCLUDED_IMAGES", "no images match include_statuses"))
        for image in selected:
            path = Path(image.source_path)
            if not path.is_file():
                issues.append(self._issue("IMAGE_MISSING", "source image does not exist", image_id=image.id))
            else:
                try:
                    with Image.open(path) as decoded:
                        decoded.load()
                        if decoded.size != (image.width, image.height):
                            issues.append(self._issue("IMAGE_SIZE_MISMATCH", "snapshot dimensions do not match decoded image", image_id=image.id))
                except (OSError, UnidentifiedImageError):
                    issues.append(self._issue("IMAGE_DECODE_FAILED", "source image cannot be decoded", image_id=image.id))
            if str(getattr(image.review_status, "value", image.review_status)) != "confirmed" or str(getattr(image.risk_level, "value", image.risk_level)) not in {"low", "none"}:
                issues.append(self._issue("NON_CONFIRMED_OR_HIGH_RISK", "an unconfirmed or elevated-risk image is included", "warning", image.id))
            for obj in image.objects:
                if obj.class_id_snapshot not in class_ids:
                    issues.append(self._issue("UNDEFINED_CLASS_REFERENCE", f"undefined class {obj.class_id_snapshot}", image_id=image.id, object_id=obj.id))
                bbox = obj.bbox_xyxy
                if len(bbox) != 4 or any(not math.isfinite(value) for value in bbox):
                    issues.append(self._issue("BBOX_NON_FINITE", "bbox must contain four finite values", image_id=image.id, object_id=obj.id))
                    continue
                x1, y1, x2, y2 = bbox
                if x2 <= x1 or y2 <= y1:
                    issues.append(self._issue("BBOX_NO_AREA", "bbox has no positive area", image_id=image.id, object_id=obj.id))
                elif x2 <= 0 or y2 <= 0 or x1 >= image.width or y1 >= image.height:
                    issues.append(self._issue("BBOX_OUTSIDE_IMAGE", "bbox is completely outside the image", image_id=image.id, object_id=obj.id))
                elif x1 < 0 or y1 < 0 or x2 > image.width or y2 > image.height:
                    issues.append(self._issue("BBOX_CLIPPED", "bbox will be clipped", "warning", image.id, obj.id))
        return issues

    def _issue(
        self,
        code: str,
        message: str,
        severity: str = "error",
        image_id: str | None = None,
        object_id: str | None = None,
    ) -> ValidationIssue:
        return ValidationIssue(code, severity, message, image_id, object_id, "Fix the snapshot or settings and retry.")
