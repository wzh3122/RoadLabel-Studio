"""Stable project-class to export-class mapping."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any

from roadlabel.domain.dto import AnnotationObjectDTO

from .snapshot import ExportSnapshot


class ClassMappingError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class ExportClass:
    export_class_id: int
    project_class_id: int
    name: str
    base_name: str
    attribute_name: str | None = None
    attribute_value: str | None = None


class ExportClassMapper:
    """Create contiguous IDs for base or one-attribute-expanded classes."""

    def __init__(
        self,
        mode: str = "base",
        expanded_attribute_name: str | None = None,
        unknown_policy: str = "block",
    ) -> None:
        self.mode = mode
        self.expanded_attribute_name = expanded_attribute_name
        self.unknown_policy = unknown_policy
        self.classes: tuple[ExportClass, ...] = ()
        self._lookup: dict[tuple[int, str | None], ExportClass] = {}

    def build(self, snapshot: ExportSnapshot) -> tuple[ExportClass, ...]:
        definitions = {item.class_id: item for item in snapshot.classes if item.enabled}
        referenced = sorted({obj.class_id_snapshot for image in snapshot.images for obj in image.objects})
        missing = [class_id for class_id in referenced if class_id not in definitions]
        if missing:
            raise ClassMappingError(f"undefined class references: {missing}")
        keys: list[tuple[int, str | None]] = []
        if self.mode == "base":
            keys = [(class_id, None) for class_id in referenced]
        elif self.mode == "expanded_attribute":
            if not self.expanded_attribute_name:
                raise ClassMappingError("expanded_attribute_name is required")
            for definition in definitions.values():
                attributes = getattr(definition, "attributes", ())
                if attributes:
                    matches = [item for item in attributes if item.name == self.expanded_attribute_name]
                    if not matches or matches[0].type != "single_choice":
                        raise ClassMappingError("expanded attribute must be a declared single_choice field")
            for image in snapshot.images:
                for obj in image.objects:
                    value = obj.attributes.get(self.expanded_attribute_name)
                    if value in (None, "", "unknown"):
                        if self.unknown_policy == "block":
                            raise ClassMappingError(
                                f"object {obj.object_id} is missing expanded attribute {self.expanded_attribute_name}"
                            )
                        value = "unknown" if self.unknown_policy == "unknown" else None
                    keys.append((obj.class_id_snapshot, None if value is None else str(value)))
            keys = sorted(set(keys), key=lambda item: (item[0], item[1] or ""))
        else:
            raise ClassMappingError(f"unsupported class mode: {self.mode}")

        mapped: list[ExportClass] = []
        for export_id, (project_id, value) in enumerate(keys):
            base_name = definitions[project_id].name
            name = base_name if value is None else f"{_ascii_safe(base_name)}__{_ascii_safe(value)}"
            mapped.append(
                ExportClass(
                    export_class_id=export_id,
                    project_class_id=project_id,
                    name=name,
                    base_name=base_name,
                    attribute_name=self.expanded_attribute_name if value is not None else None,
                    attribute_value=value,
                )
            )
        self.classes = tuple(mapped)
        self._lookup = {(item.project_class_id, item.attribute_value): item for item in mapped}
        return self.classes

    def resolve(self, obj: AnnotationObjectDTO) -> ExportClass:
        value: str | None = None
        if self.mode == "expanded_attribute":
            raw: Any = obj.attributes.get(self.expanded_attribute_name or "")
            if raw in (None, "", "unknown"):
                if self.unknown_policy == "block":
                    raise ClassMappingError(f"object {obj.object_id} has no expanded attribute")
                raw = "unknown" if self.unknown_policy == "unknown" else None
            value = None if raw is None else str(raw)
        try:
            return self._lookup[(obj.class_id_snapshot, value)]
        except KeyError as exc:
            raise ClassMappingError(f"class mapping missing for object {obj.object_id}") from exc

    def as_json(self) -> dict[str, object]:
        return {
            "mode": self.mode,
            "expanded_attribute_name": self.expanded_attribute_name,
            "classes": [
                {
                    "project_class_id": item.project_class_id,
                    "export_class_id": item.export_class_id,
                    "name": item.name,
                    "base_name": item.base_name,
                    "attribute_name": item.attribute_name,
                    "attribute_value": item.attribute_value,
                }
                for item in self.classes
            ],
        }


def _ascii_safe(value: str) -> str:
    normalized = value.encode("ascii", "ignore").decode("ascii").lower()
    safe = re.sub(r"[^a-z0-9]+", "_", normalized).strip("_")
    if not safe:
        raise ClassMappingError(f"expanded class component is not ASCII-safe: {value!r}")
    return safe
