"""Machine-readable and human-readable export reports."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Mapping, Sequence

from roadlabel.validators.snapshot_validator import ValidationIssue

from .class_mapper import ExportClassMapper
from .snapshot import ExportImage, ExportSnapshot
from .splitter import SplitAssignment


class ExportReportWriter:
    def write(
        self,
        root: Path,
        snapshot: ExportSnapshot,
        snapshot_hash: str,
        images: Sequence[ExportImage],
        splits: Mapping[str, SplitAssignment],
        mapper: ExportClassMapper,
        formats: Sequence[str],
        seed: int,
        ratios: Mapping[str, float],
        issues: Sequence[ValidationIssue],
        warnings: Sequence[str],
        validation_summary: Mapping[str, str],
        app_version: str = "unknown",
    ) -> dict[str, object]:
        split_counts = Counter(splits[image.id].split for image in images)
        class_counts: Counter[int] = Counter()
        for image in images:
            class_counts.update(mapper.resolve(obj).export_class_id for obj in image.objects)
        report: dict[str, object] = {
            "created_at": datetime.now(timezone.utc).isoformat(),
            "app_version": app_version,
            "policy_version": snapshot.policy_version,
            "snapshot_hash": snapshot_hash,
            "formats": sorted(formats),
            "split_ratios": dict(ratios),
            "seed": seed,
            "class_mapping": mapper.as_json(),
            "image_count": len(images),
            "object_count": sum(len(image.objects) for image in images),
            "split_counts": dict(sorted(split_counts.items())),
            "class_counts": {str(key): value for key, value in sorted(class_counts.items())},
            "clipped_objects": [
                {"image_id": image.id, "object_id": obj.id}
                for image in images
                for obj in image.objects
                if obj.bbox_xyxy[0] < 0 or obj.bbox_xyxy[1] < 0 or obj.bbox_xyxy[2] > image.width or obj.bbox_xyxy[3] > image.height
            ],
            "issues": [issue.as_dict() for issue in issues],
            "warnings": list(warnings),
            "validation": dict(validation_summary),
            "review_note": "Model-produced annotations may be correlated or uncalibrated; exported review statuses remain authoritative.",
        }
        (root / "export_report.json").write_text(
            json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8"
        )
        readme = [
            f"# {snapshot.project_name} dataset export",
            "",
            f"Snapshot: `{snapshot_hash}`",
            f"Policy version: `{snapshot.policy_version}`",
            f"Formats: {', '.join(sorted(formats))}",
            f"Images: {len(images)}; objects: {sum(len(image.objects) for image in images)}",
            "",
            "Bounding boxes use 0-based pixel edges. VOC xmin/ymin use floor, xmax/ymax use ceil, then all values are clamped to image bounds.",
            "YOLO coordinates are normalized xywh values derived after pixel-space clipping and written with six decimal places.",
            "Model confidence is a risk signal and is not a calibrated probability; review status is preserved in metadata.",
        ]
        (root / "README.md").write_text("\n".join(readme) + "\n", encoding="utf-8")
        return report
