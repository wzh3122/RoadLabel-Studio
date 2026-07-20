"""Exporter-local normalization and validation of shared request DTOs."""

from __future__ import annotations

from dataclasses import dataclass
import math
import os
from pathlib import Path
import shutil
from typing import Any, Mapping

from .snapshot_validator import ValidationIssue


@dataclass(frozen=True, slots=True)
class ValidatedExportRequest:
    target_dir: Path
    formats: frozenset[str]
    split_ratios: Mapping[str, float]
    seed: int
    stratify_by: str
    group_key: str
    class_mode: str
    expanded_attribute_name: str | None
    unknown_attribute_policy: str
    include_statuses: frozenset[str]
    empty_image_policy: str
    copy_mode: str
    create_zip: bool
    conflict_policy: str


class ExportRequestValidator:
    ALLOWED_FORMATS = {"yolo", "voc", "jsonl", "preview"}

    def normalize(self, value: Mapping[str, Any] | Any) -> ValidatedExportRequest:
        get = value.get if isinstance(value, Mapping) else lambda key, default=None: getattr(value, key, default)
        ratios = get("split_ratios", {"train": 0.8, "val": 0.1, "test": 0.1})
        if isinstance(ratios, (tuple, list)):
            ratios = dict(zip(("train", "val", "test"), ratios, strict=False))
        format_aliases = {"image_jsonl": "jsonl", "object_jsonl": "jsonl"}
        formats = frozenset(format_aliases.get(_enum_text(item), _enum_text(item)) for item in get("formats", ()))
        target = get("target_dir", None) or get("target_path", None)
        if target is None:
            raise ValueError("target_dir or target_path is required")
        seed = get("seed", None)
        if seed is None:
            seed = get("random_seed", 0)
        return ValidatedExportRequest(
            target_dir=Path(target),
            formats=formats,
            split_ratios={name: float(ratios.get(name, 0.0)) for name in ("train", "val", "test")},
            seed=int(seed),
            stratify_by=str(get("stratify_by", "class")),
            group_key=str(get("group_key", "none")),
            class_mode=str(get("class_mode", "base")),
            expanded_attribute_name=get("expanded_attribute_name", None),
            unknown_attribute_policy=str(get("unknown_attribute_policy", "block")),
            include_statuses=frozenset(_enum_text(item) for item in get("include_statuses", ("confirmed",))),
            empty_image_policy=str(get("empty_image_policy", "include")),
            copy_mode=str(get("copy_mode", "copy")),
            create_zip=bool(get("create_zip", False)),
            conflict_policy=str(get("conflict_policy", "error")),
        )

    def validate(self, request: ValidatedExportRequest, estimated_bytes: int = 0) -> list[ValidationIssue]:
        issues: list[ValidationIssue] = []
        if not request.formats or not request.formats <= self.ALLOWED_FORMATS:
            issues.append(self._issue("INVALID_FORMATS", "formats must be a non-empty supported set"))
        ratios = request.split_ratios
        if any(not math.isfinite(value) or value < 0 for value in ratios.values()) or abs(sum(ratios.values()) - 1.0) > 1e-9:
            issues.append(self._issue("INVALID_SPLIT_RATIOS", "split ratios must be finite, non-negative, and sum to 1"))
        if ratios.get("train", 0) <= 0:
            issues.append(self._issue("EMPTY_TRAIN_RATIO", "training split ratio must be positive"))
        if request.stratify_by not in {"class", "image_grade", "object_grade"}:
            issues.append(self._issue("INVALID_STRATIFY_BY", "unsupported stratification field"))
        if request.group_key not in {"none", "source_folder", "custom_group"}:
            issues.append(self._issue("INVALID_GROUP_KEY", "unsupported group key"))
        if request.class_mode not in {"base", "expanded_attribute"}:
            issues.append(self._issue("INVALID_CLASS_MODE", "unsupported class mode"))
        if request.class_mode == "expanded_attribute" and not request.expanded_attribute_name:
            issues.append(self._issue("MISSING_EXPANDED_ATTRIBUTE", "expanded attribute name is required"))
        if request.unknown_attribute_policy not in {"block", "unknown", "base"}:
            issues.append(self._issue("INVALID_UNKNOWN_POLICY", "unsupported unknown-attribute policy"))
        if request.empty_image_policy not in {"include", "exclude", "separate"}:
            issues.append(self._issue("INVALID_EMPTY_POLICY", "unsupported empty-image policy"))
        if request.copy_mode not in {"copy", "hardlink_when_safe"}:
            issues.append(self._issue("INVALID_COPY_MODE", "unsupported copy mode"))
        if request.conflict_policy not in {"error", "overwrite"}:
            issues.append(self._issue("INVALID_CONFLICT_POLICY", "conflict policy must be error or overwrite"))
        if request.target_dir.exists() and request.conflict_policy == "error":
            issues.append(self._issue("TARGET_EXISTS", "target directory already exists"))
        parent = request.target_dir.parent
        probe_parent = parent if parent.exists() else self._nearest_existing_parent(parent)
        if probe_parent is None or not os.access(probe_parent, os.W_OK):
            issues.append(self._issue("TARGET_NOT_WRITABLE", "target directory parent is not writable"))
        elif estimated_bytes:
            free = shutil.disk_usage(probe_parent).free
            if free < estimated_bytes * 1.1:
                issues.append(self._issue("INSUFFICIENT_DISK_SPACE", "available disk space is clearly insufficient"))
        return issues

    def _nearest_existing_parent(self, path: Path) -> Path | None:
        current = path
        while not current.exists() and current != current.parent:
            current = current.parent
        return current if current.exists() else None

    def _issue(self, code: str, message: str) -> ValidationIssue:
        return ValidationIssue(code, "error", message, suggested_action="Adjust export settings and retry.")


def _enum_text(value: Any) -> str:
    return str(getattr(value, "value", value)).lower()
