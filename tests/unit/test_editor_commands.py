from __future__ import annotations

from roadlabel.image_processing.bbox import BBox
from roadlabel.ui.annotation_editor.commands import (
    ChangeAttributesCommand, CommandStack, CreateBoxCommand, DeleteBoxCommand, MoveResizeBoxCommand,
)
from roadlabel.ui.annotation_editor.controller import AutosaveCoordinator, RevisionConflictError
from roadlabel.ui.annotation_editor.document import AnnotationBox, EditableAnnotationDocument


def test_create_move_merge_undo_redo_and_delete() -> None:
    document = EditableAnnotationDocument((100, 100))
    stack = CommandStack(100)
    stack.push(CreateBoxCommand(AnnotationBox("1", BBox(1, 1, 10, 10), "crack", source="model")), document)
    assert document.get("1").source == "human"
    stack.push(MoveResizeBoxCommand("1", BBox(1, 1, 10, 10), BBox(2, 2, 11, 11)), document, merge=True)
    stack.push(MoveResizeBoxCommand("1", BBox(2, 2, 11, 11), BBox(3, 3, 12, 12)), document, merge=True)
    assert stack.undo_count == 2
    assert stack.undo(document) and document.get("1").bbox == BBox(1, 1, 10, 10)
    assert stack.redo(document) and document.get("1").bbox == BBox(3, 3, 12, 12)
    stack.push(DeleteBoxCommand("1"), document)
    assert document.boxes == []
    assert stack.undo(document) and document.get("1").bbox == BBox(3, 3, 12, 12)


def test_command_patch_is_serializable_shape() -> None:
    command = ChangeAttributesCommand("x", {"severity": "low"}, {"severity": "high"})
    patch = command.patches()
    assert patch["forward"] == {"op": "replace", "id": "x", "field": "attributes", "value": {"severity": "high"}}
    assert patch["reverse"]["value"] == {"severity": "low"}


def test_autosave_failure_keeps_dirty_and_conflict_stops_future_saves() -> None:
    document = EditableAnnotationDocument((100, 100), dirty=True, revision=4)
    calls = 0
    def conflict(snapshot: dict[str, object], revision: int) -> int:
        nonlocal calls; calls += 1
        raise RevisionConflictError("updated")
    autosave = AutosaveCoordinator(document, conflict)
    assert not autosave.flush()
    assert document.dirty and autosave.conflicted and calls == 1
    assert not autosave.flush() and calls == 1


def test_autosave_success_updates_revision_and_clears_dirty() -> None:
    document = EditableAnnotationDocument((100, 100), dirty=True, revision=2)
    autosave = AutosaveCoordinator(document, lambda snapshot, revision: revision + 1)
    assert autosave.flush()
    assert document.revision == 3 and not document.dirty
