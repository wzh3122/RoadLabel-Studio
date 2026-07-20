"""Full read-back validation for YOLO Detect datasets."""

from __future__ import annotations

from pathlib import Path

from .snapshot_validator import ValidationIssue


class YoloDatasetValidator:
    def validate(self, root: Path, class_count: int) -> list[ValidationIssue]:
        issues: list[ValidationIssue] = []
        image_root = root / "images"
        label_root = root / "labels"
        discovered = {
            path.name for base in (image_root, label_root) if base.exists() for path in base.iterdir() if path.is_dir()
        }
        for split in sorted(discovered | {"train"}):
            image_dir = root / "images" / split
            label_dir = root / "labels" / split
            images = {path.stem for path in image_dir.glob("*") if path.is_file()} if image_dir.exists() else set()
            labels = {path.stem for path in label_dir.glob("*.txt")} if label_dir.exists() else set()
            if images != labels:
                issues.append(ValidationIssue("YOLO_IMAGE_LABEL_MISMATCH", "error", f"image/label mismatch in {split}", suggested_action="Regenerate the dataset."))
            for label_path in label_dir.glob("*.txt") if label_dir.exists() else ():
                for line_number, raw in enumerate(label_path.read_text(encoding="utf-8").splitlines(), 1):
                    parts = raw.split()
                    try:
                        class_id = int(parts[0])
                        values = [float(value) for value in parts[1:]]
                    except (ValueError, IndexError):
                        issues.append(self._issue(label_path, line_number, "YOLO_PARSE_ERROR"))
                        continue
                    if len(parts) != 5 or len(values) != 4:
                        issues.append(self._issue(label_path, line_number, "YOLO_COLUMN_COUNT"))
                    elif not 0 <= class_id < class_count:
                        issues.append(self._issue(label_path, line_number, "YOLO_CLASS_RANGE"))
                    elif any(value < 0 or value > 1 for value in values) or values[2] <= 0 or values[3] <= 0:
                        issues.append(self._issue(label_path, line_number, "YOLO_COORDINATE_RANGE"))
        return issues

    def _issue(self, path: Path, line: int, code: str) -> ValidationIssue:
        return ValidationIssue(code, "error", f"invalid YOLO label {path.name}:{line}", suggested_action="Regenerate the dataset.")
