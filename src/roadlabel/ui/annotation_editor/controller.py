"""Editor orchestration, selection, and debounced patch submission."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from threading import Lock, Timer
from typing import Any, Protocol

from .commands import CommandStack, EditorCommand
from .document import EditableAnnotationDocument


class PatchSubmitter(Protocol):
    def __call__(self, snapshot: dict[str, Any], expected_revision: int) -> int: ...


class RevisionConflictError(RuntimeError):
    """Raised by a service adapter when optimistic locking fails."""


@dataclass(slots=True)
class SelectionModel:
    selected_ids: list[str] = field(default_factory=list)

    def select(self, box_id: str, *, additive: bool = False) -> None:
        if not additive:
            self.selected_ids.clear()
        if box_id not in self.selected_ids:
            self.selected_ids.append(box_id)

    def clear(self) -> None:
        self.selected_ids.clear()


class AutosaveCoordinator:
    """Debounce saves while retaining dirty state after any failure."""

    def __init__(self, document: EditableAnnotationDocument, submit: PatchSubmitter, delay_seconds: float = 0.5) -> None:
        self.document, self.submit, self.delay_seconds = document, submit, delay_seconds
        self.last_error: Exception | None = None
        self.conflicted = False
        self._timer: Timer | None = None
        self._lock = Lock()

    def schedule(self) -> None:
        with self._lock:
            if self.conflicted:
                return
            if self._timer:
                self._timer.cancel()
            self._timer = Timer(self.delay_seconds, self.flush)
            self._timer.daemon = True
            self._timer.start()

    def flush(self) -> bool:
        with self._lock:
            if self._timer:
                self._timer.cancel(); self._timer = None
            if not self.document.dirty or self.conflicted:
                return not self.conflicted
            snapshot, revision = self.document.serializable_snapshot(), self.document.revision
        try:
            new_revision = self.submit(snapshot, revision)
        except RevisionConflictError as exc:
            self.last_error, self.conflicted = exc, True
            self.document.dirty = True
            return False
        except Exception as exc:
            self.last_error = exc
            self.document.dirty = True
            return False
        self.document.revision, self.document.dirty, self.last_error = new_revision, False, None
        return True

    def cancel(self) -> None:
        with self._lock:
            if self._timer: self._timer.cancel(); self._timer = None


class EditorController:
    def __init__(self, document: EditableAnnotationDocument, submit: PatchSubmitter | None = None) -> None:
        self.document = document
        self.command_stack = CommandStack()
        self.selection = SelectionModel()
        self.autosave = AutosaveCoordinator(document, submit) if submit else None

    def execute(self, command: EditorCommand, *, merge: bool = False) -> None:
        self.command_stack.push(command, self.document, merge=merge)
        if self.autosave: self.autosave.schedule()

    def undo(self) -> bool:
        changed = self.command_stack.undo(self.document)
        if changed and self.autosave: self.autosave.schedule()
        return changed

    def redo(self) -> bool:
        changed = self.command_stack.redo(self.document)
        if changed and self.autosave: self.autosave.schedule()
        return changed

    def save_before_leave(self) -> bool:
        return self.autosave.flush() if self.autosave else True
