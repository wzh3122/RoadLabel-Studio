"""Serializable editor commands with bounded undo/redo."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, replace
from typing import Any

from .document import AnnotationBox, EditableAnnotationDocument


class EditorCommand(ABC):
    @abstractmethod
    def redo(self, document: EditableAnnotationDocument) -> None: ...

    @abstractmethod
    def undo(self, document: EditableAnnotationDocument) -> None: ...

    @abstractmethod
    def patches(self) -> dict[str, Any]: ...

    def merge_with(self, newer: EditorCommand) -> bool:
        return False


@dataclass(slots=True)
class CreateBoxCommand(EditorCommand):
    box: AnnotationBox
    index: int | None = None

    def redo(self, document: EditableAnnotationDocument) -> None:
        box = document.validated_box(self.box)
        if any(item.id == box.id for item in document.boxes):
            raise ValueError(f"duplicate annotation id: {box.id}")
        target = len(document.boxes) if self.index is None else self.index
        document.boxes.insert(target, box)
        self.box, self.index = box, target
        document.mark_changed()

    def undo(self, document: EditableAnnotationDocument) -> None:
        document.boxes.pop(document.index_of(self.box.id))
        document.mark_changed()

    def patches(self) -> dict[str, Any]:
        return {"forward": {"op": "add", "id": self.box.id, "value": _box_dict(self.box)}, "reverse": {"op": "remove", "id": self.box.id}}


@dataclass(slots=True)
class DeleteBoxCommand(EditorCommand):
    box_id: str
    deleted: AnnotationBox | None = None
    index: int | None = None

    def redo(self, document: EditableAnnotationDocument) -> None:
        index = document.index_of(self.box_id)
        box = document.boxes[index]
        if box.locked:
            raise ValueError("locked annotations cannot be deleted")
        self.deleted, self.index = box, index
        document.boxes.pop(index)
        document.mark_changed()

    def undo(self, document: EditableAnnotationDocument) -> None:
        if self.deleted is None or self.index is None:
            raise RuntimeError("command was not executed")
        document.boxes.insert(self.index, self.deleted)
        document.mark_changed()

    def patches(self) -> dict[str, Any]:
        return {"forward": {"op": "remove", "id": self.box_id}, "reverse": {"op": "add", "id": self.box_id, "value": _box_dict(self.deleted) if self.deleted else None}}


@dataclass(slots=True)
class MoveResizeBoxCommand(EditorCommand):
    box_id: str
    before: Any
    after: Any

    def redo(self, document: EditableAnnotationDocument) -> None:
        self._apply(document, self.after)

    def undo(self, document: EditableAnnotationDocument) -> None:
        self._apply(document, self.before)

    def _apply(self, document: EditableAnnotationDocument, bbox: Any) -> None:
        index = document.index_of(self.box_id)
        current = document.boxes[index]
        if current.locked:
            raise ValueError("locked annotations cannot be changed")
        document.boxes[index] = document.validated_box(replace(current, bbox=bbox))
        document.mark_changed()

    def merge_with(self, newer: EditorCommand) -> bool:
        if isinstance(newer, MoveResizeBoxCommand) and newer.box_id == self.box_id and newer.before == self.after:
            self.after = newer.after
            return True
        return False

    def patches(self) -> dict[str, Any]:
        return {"forward": {"op": "replace", "id": self.box_id, "field": "bbox", "value": list(self.after.as_tuple())}, "reverse": {"op": "replace", "id": self.box_id, "field": "bbox", "value": list(self.before.as_tuple())}}


@dataclass(slots=True)
class ChangeClassCommand(EditorCommand):
    box_id: str
    before: str | int
    after: str | int

    def redo(self, document: EditableAnnotationDocument) -> None: self._apply(document, self.after)
    def undo(self, document: EditableAnnotationDocument) -> None: self._apply(document, self.before)
    def _apply(self, document: EditableAnnotationDocument, value: str | int) -> None:
        index, box = document.index_of(self.box_id), document.get(self.box_id)
        if box.locked: raise ValueError("locked annotations cannot be changed")
        document.boxes[index] = replace(box, class_id=value, source="human")
        document.mark_changed()
    def patches(self) -> dict[str, Any]: return _replace_patch(self.box_id, "class_id", self.before, self.after)


@dataclass(slots=True)
class ChangeAttributesCommand(EditorCommand):
    box_id: str
    before: dict[str, Any]
    after: dict[str, Any]

    def redo(self, document: EditableAnnotationDocument) -> None: self._apply(document, self.after)
    def undo(self, document: EditableAnnotationDocument) -> None: self._apply(document, self.before)
    def _apply(self, document: EditableAnnotationDocument, value: dict[str, Any]) -> None:
        index, box = document.index_of(self.box_id), document.get(self.box_id)
        if box.locked: raise ValueError("locked annotations cannot be changed")
        document.boxes[index] = replace(box, attributes=dict(value), source="human")
        document.mark_changed()
    def patches(self) -> dict[str, Any]: return _replace_patch(self.box_id, "attributes", self.before, self.after)


@dataclass(slots=True)
class ChangeImageAttributesCommand(EditorCommand):
    before: dict[str, Any]
    after: dict[str, Any]
    def redo(self, document: EditableAnnotationDocument) -> None: document.image_attributes = dict(self.after); document.mark_changed()
    def undo(self, document: EditableAnnotationDocument) -> None: document.image_attributes = dict(self.before); document.mark_changed()
    def patches(self) -> dict[str, Any]: return _replace_patch("image", "attributes", self.before, self.after)


@dataclass(slots=True)
class BulkCommand(EditorCommand):
    commands: list[EditorCommand]
    def redo(self, document: EditableAnnotationDocument) -> None:
        completed: list[EditorCommand] = []
        try:
            for command in self.commands: command.redo(document); completed.append(command)
        except Exception:
            for command in reversed(completed): command.undo(document)
            raise
    def undo(self, document: EditableAnnotationDocument) -> None:
        for command in reversed(self.commands): command.undo(document)
    def patches(self) -> dict[str, Any]: return {"bulk": [command.patches() for command in self.commands]}


class CommandStack:
    def __init__(self, limit: int = 200) -> None:
        if not 100 <= limit <= 500: raise ValueError("limit must be between 100 and 500")
        self.limit = limit
        self._undo: list[EditorCommand] = []
        self._redo: list[EditorCommand] = []

    def push(self, command: EditorCommand, document: EditableAnnotationDocument, *, merge: bool = False) -> None:
        command.redo(document)
        if merge and self._undo and self._undo[-1].merge_with(command):
            self._redo.clear(); return
        self._undo.append(command); self._redo.clear()
        if len(self._undo) > self.limit: del self._undo[: len(self._undo) - self.limit]

    def undo(self, document: EditableAnnotationDocument) -> bool:
        if not self._undo: return False
        command = self._undo.pop(); command.undo(document); self._redo.append(command); return True

    def redo(self, document: EditableAnnotationDocument) -> bool:
        if not self._redo: return False
        command = self._redo.pop(); command.redo(document); self._undo.append(command); return True

    @property
    def undo_count(self) -> int: return len(self._undo)
    @property
    def redo_count(self) -> int: return len(self._redo)


def _box_dict(box: AnnotationBox | None) -> dict[str, Any] | None:
    if box is None: return None
    result = asdict(box); result["bbox"] = list(box.bbox.as_tuple()); return result

def _replace_patch(box_id: str, field: str, before: Any, after: Any) -> dict[str, Any]:
    return {"forward": {"op": "replace", "id": box_id, "field": field, "value": after}, "reverse": {"op": "replace", "id": box_id, "field": field, "value": before}}
