"""Full read-back validation for Pascal VOC XML files."""

from __future__ import annotations

from pathlib import Path
import xml.etree.ElementTree as ET

from .snapshot_validator import ValidationIssue


class VocDatasetValidator:
    def validate(self, root: Path) -> list[ValidationIssue]:
        issues: list[ValidationIssue] = []
        for path in (root / "Annotations").glob("**/*.xml") if (root / "Annotations").exists() else ():
            try:
                tree = ET.parse(path)
                root_node = tree.getroot()
                width = int(root_node.findtext("size/width", "0"))
                height = int(root_node.findtext("size/height", "0"))
                for box in root_node.findall("object/bndbox"):
                    xmin = int(box.findtext("xmin", "-1"))
                    ymin = int(box.findtext("ymin", "-1"))
                    xmax = int(box.findtext("xmax", "-1"))
                    ymax = int(box.findtext("ymax", "-1"))
                    if not (0 <= xmin < xmax <= width and 0 <= ymin < ymax <= height):
                        issues.append(self._issue("VOC_COORDINATE_RANGE", path))
            except (ET.ParseError, ValueError, OSError):
                issues.append(self._issue("VOC_PARSE_ERROR", path))
        return issues

    def _issue(self, code: str, path: Path) -> ValidationIssue:
        return ValidationIssue(code, "error", f"invalid VOC file {path.name}", suggested_action="Regenerate the dataset.")
