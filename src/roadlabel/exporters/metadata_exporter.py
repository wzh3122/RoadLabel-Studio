"""Portable JSONL and sanitized snapshot metadata writer."""

from __future__ import annotations

import json
from pathlib import Path, PurePosixPath
import re
from typing import Any, Mapping, Sequence
from urllib.parse import urlsplit, urlunsplit

from .class_mapper import ExportClassMapper
from .snapshot import ExportImage, ExportSnapshot
from .splitter import SplitAssignment
from .yolo_exporter import clipped_xyxy, normalized_xywh


SENSITIVE_PARTS = ("api_key", "apikey", "authorization", "password", "secret", "token", "raw_response")


class MetadataExporter:
    def export(
        self,
        root: Path,
        snapshot: ExportSnapshot,
        images: Sequence[ExportImage],
        splits: Mapping[str, SplitAssignment],
        names: Mapping[str, str],
        mapper: ExportClassMapper,
    ) -> None:
        metadata = root / "metadata"
        metadata.mkdir(parents=True, exist_ok=True)
        image_rows: list[dict[str, Any]] = []
        object_rows: list[dict[str, Any]] = []
        split_rows: dict[str, dict[str, str]] = {}
        for image in images:
            split = splits[image.id]
            export_path = f"images/{split.split}/{names[image.id]}"
            image_rows.append(
                {
                    "image_path": export_path,
                    "original_relative_path": _portable_relative(image.original_relative_path or image.export_name),
                    "width": image.width,
                    "height": image.height,
                    "split": split.split,
                    "attributes": _sanitize(image.attributes),
                    "review_status": image.review_status,
                    "policy_version": snapshot.policy_version,
                }
            )
            split_rows[image.image_id] = {"split": split.split, "reason": split.reason}
            for obj in image.objects:
                mapped = mapper.resolve(obj)
                object_rows.append(
                    {
                        "image_path": export_path,
                        "object_id": obj.id,
                        "export_class_id": mapped.export_class_id,
                        "base_class": mapped.base_name,
                        "bbox_pixel_xyxy": list(clipped_xyxy(image, obj.bbox_xyxy)),
                        "bbox_normalized_xywh": list(normalized_xywh(image, obj.bbox_xyxy)),
                        "attributes": _sanitize(obj.attributes),
                        "source": obj.source,
                        "risk_level": obj.risk_level,
                        "review_status": image.review_status,
                    }
                )
        _write_jsonl(metadata / "image_attributes.jsonl", image_rows)
        _write_jsonl(metadata / "object_attributes.jsonl", object_rows)
        _write_json(metadata / "policy.json", _sanitize(snapshot.policy))
        _write_json(metadata / "class_mapping.json", _sanitize(mapper.as_json()))
        _write_json(metadata / "splits.json", split_rows)


def _write_jsonl(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    path.write_text("".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows), encoding="utf-8")


def _write_json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")


def _sanitize(value: Any) -> Any:
    if isinstance(value, Mapping):
        result: dict[str, Any] = {}
        for key, item in value.items():
            lowered = str(key).lower()
            if any(part in lowered for part in SENSITIVE_PARTS):
                continue
            result[str(key)] = _sanitize(item)
        return result
    if isinstance(value, (list, tuple)):
        return [_sanitize(item) for item in value]
    if isinstance(value, str) and "://" in value:
        parsed = urlsplit(value)
        if parsed.scheme and parsed.netloc:
            value = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))
    if isinstance(value, str):
        value = re.sub(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{8,}", "[REDACTED]", value)
        value = re.sub(r"\bsk-[A-Za-z0-9_-]{8,}\b", "[REDACTED]", value)
    return value


def _portable_relative(value: str) -> str:
    path = Path(value)
    if path.is_absolute() or ".." in path.parts:
        return path.name
    return PurePosixPath(*path.parts).as_posix()
