"""Immutable export input contract and stable snapshot hashing."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

from pydantic import BaseModel, ConfigDict

from roadlabel.domain.dto import AnnotationObjectDTO, DetectionClassDTO


class SnapshotObject(BaseModel):
    """Exporter-owned object view."""

    model_config = ConfigDict(frozen=True)
    object_id: str
    class_id: int
    bbox: tuple[float, float, float, float]
    attributes: dict[str, Any] = {}
    source: str = "model"
    risk_level: str = "unknown"

    def __init__(self, *args: Any, **data: Any) -> None:
        for name, value in zip(("object_id", "class_id", "bbox", "attributes"), args, strict=False):
            data.setdefault(name, value)
        super().__init__(**data)

    @property
    def class_id_snapshot(self) -> int:
        return self.class_id

    @property
    def bbox_xyxy(self) -> tuple[float, float, float, float]:
        return self.bbox

    @property
    def id(self) -> str:
        return self.object_id

    @property
    def id(self) -> str:
        return self.object_id

    @property
    def class_id_snapshot(self) -> int:
        return self.class_id

    @property
    def bbox_xyxy(self) -> tuple[float, float, float, float]:
        return self.bbox


class SnapshotClass(BaseModel):
    model_config = ConfigDict(frozen=True)
    project_class_id: int
    name: str
    display_name: str = ""
    enabled: bool = True

    def __init__(self, *args: Any, **data: Any) -> None:
        for name, value in zip(("project_class_id", "name"), args, strict=False):
            data.setdefault(name, value)
        super().__init__(**data)

    @property
    def class_id(self) -> int:
        return self.project_class_id

    @property
    def class_id(self) -> int:
        return self.project_class_id


class SnapshotImage(BaseModel):
    model_config = ConfigDict(frozen=True)
    image_id: str
    source_path: Path
    original_relative_path: str
    sha256: str
    width: int
    height: int
    attributes: dict[str, Any] = {}
    objects: tuple[SnapshotObject, ...] = ()
    review_status: str = "confirmed"
    source_folder: str | None = None
    custom_group: str | None = None
    risk_level: str = "low"

    def __init__(self, *args: Any, **data: Any) -> None:
        fields = ("image_id", "source_path", "original_relative_path", "sha256", "width", "height")
        for name, value in zip(fields, args, strict=False):
            data.setdefault(name, value)
        super().__init__(**data)

    @property
    def id(self) -> str:
        return self.image_id

    @property
    def export_name(self) -> str:
        return Path(self.original_relative_path).name

    @property
    def id(self) -> str:
        return self.image_id

    @property
    def export_name(self) -> str:
        return self.source_path.name


class ExportImage(BaseModel):
    model_config = ConfigDict(frozen=True)
    id: str
    source_path: str
    export_name: str
    width: int
    height: int
    sha256: str
    review_status: str
    original_relative_path: str = ""
    source_folder: str | None = None
    custom_group: str | None = None
    risk_level: str = "low"
    attributes: dict = {}
    objects: tuple[AnnotationObjectDTO, ...] = ()

    @property
    def image_id(self) -> str:
        return self.id


class ExportSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True)
    project_name: str
    policy_version: str
    classes: tuple[DetectionClassDTO | SnapshotClass, ...]
    images: tuple[ExportImage | SnapshotImage, ...]
    policy: dict[str, Any] = {}
    trace_summary: dict[str, Any] = {}
    request_parameters: dict[str, Any] = {}

    def __init__(self, *args: Any, **data: Any) -> None:
        for name, value in zip(("project_name", "policy_version", "classes", "images"), args, strict=False):
            data.setdefault(name, value)
        super().__init__(**data)


class ExportSnapshotReader:
    """Adapt a mapping or DTO-like value into the frozen exporter contract."""

    def read(self, value: ExportSnapshot | Mapping[str, Any] | Any) -> ExportSnapshot:
        if isinstance(value, ExportSnapshot):
            return value.model_copy(deep=True)
        if isinstance(value, Mapping):
            return ExportSnapshot.model_validate(value)
        if hasattr(value, "model_dump"):
            return ExportSnapshot.model_validate(value.model_dump(mode="python"))
        raise TypeError("snapshot must be ExportSnapshot, mapping, or Pydantic-like DTO")

    def snapshot_hash(self, snapshot: ExportSnapshot) -> str:
        payload = snapshot.model_dump(mode="json", exclude={"images": {"__all__": {"source_path"}}})
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()
