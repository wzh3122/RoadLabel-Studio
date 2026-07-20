"""Project lifecycle use cases with atomic directory creation."""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Protocol
from uuid import uuid4

from roadlabel.dto import ProjectDTO

from .common import ServiceResult, app_error, unexpected_error
from .events import EventBus, ServiceEvent
from .states import ProjectStatus


class ProjectStore(Protocol):
    def add(self, project: ProjectDTO) -> ProjectDTO: ...
    def update(self, project: ProjectDTO) -> ProjectDTO: ...
    def get_by_root(self, root_path: str) -> ProjectDTO | None: ...
    def list_recent(self) -> list[ProjectDTO]: ...


@dataclass(frozen=True, slots=True)
class CreateProjectCommand:
    name: str
    parent_directory: str
    description: str = ""


@dataclass(frozen=True, slots=True)
class UpdateProjectCommand:
    name: str | None = None
    description: str | None = None
    settings: dict[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class ProjectHealth:
    root_exists: bool
    database_exists: bool
    manifest_exists: bool
    writable: bool
    issues: tuple[str, ...]


class ProjectService:
    """Coordinate filesystem and repository operations for one open project."""

    DIRECTORY_NAMES = ("images", "thumbnails", "model_responses", "recovery", "exports", "logs")

    def __init__(
        self,
        store: ProjectStore,
        events: EventBus,
        *,
        initialize_database: Callable[[Path], None],
        initialize_template: Callable[[str], None],
    ) -> None:
        self._store = store
        self._events = events
        self._initialize_database = initialize_database
        self._initialize_template = initialize_template
        self._active: ProjectDTO | None = None

    def create_project(self, command: CreateProjectCommand) -> ServiceResult[ProjectDTO]:
        name = command.name.strip()
        if not name or any(char in name for char in '<>:"/\\|?*'):
            return ServiceResult.failure(app_error("PROJECT_NAME_INVALID", "项目名称无效"))
        parent = Path(command.parent_directory).expanduser().resolve()
        final = parent / name
        if not parent.is_dir() or final.exists():
            return ServiceResult.failure(
                app_error("PROJECT_PATH_INVALID", "项目目录不可用", suggested_action="请选择存在且未被占用的目录")
            )
        temporary = parent / f".{name}.{uuid4().hex}.creating"
        project_id = str(uuid4())
        try:
            temporary.mkdir()
            for directory in self.DIRECTORY_NAMES:
                (temporary / directory).mkdir()
            self._initialize_database(temporary / "project.db")
            self._initialize_template(project_id)
            project = ProjectDTO(
                id=project_id,
                name=name,
                description=command.description,
                root_path=str(final),
                status=ProjectStatus.DRAFT,
                last_opened_at=datetime.now(timezone.utc),
            )
            (temporary / "project.json").write_text(
                json.dumps(project.model_dump(mode="json"), ensure_ascii=False, indent=2), encoding="utf-8"
            )
            os.replace(temporary, final)
            saved = self._store.add(project)
        except Exception:
            if temporary.exists():
                shutil.rmtree(temporary, ignore_errors=True)
            return ServiceResult.failure(unexpected_error("PROJECT", operation="create_project"))
        self._active = saved
        self._events.publish(ServiceEvent("ProjectChanged", str(saved.id), payload={"action": "created"}))
        return ServiceResult.success(saved)

    def open_project(self, path: str) -> ServiceResult[ProjectDTO]:
        root = Path(path).expanduser().resolve()
        if not (root / "project.json").is_file() or not (root / "project.db").is_file():
            return ServiceResult.failure(app_error("PROJECT_INVALID", "目录不是有效项目"))
        try:
            project = self._store.get_by_root(str(root))
        except Exception:
            return ServiceResult.failure(unexpected_error("PROJECT", operation="open_project"))
        if project is None:
            return ServiceResult.failure(app_error("PROJECT_NOT_REGISTERED", "项目未注册", recoverable=True))
        self._active = project.model_copy(update={"last_opened_at": datetime.now(timezone.utc)})
        self._events.publish(ServiceEvent("ProjectChanged", str(project.id), payload={"action": "opened"}))
        return ServiceResult.success(self._active)

    def close_project(self) -> ServiceResult[bool]:
        previous = self._active
        self._active = None
        if previous:
            self._events.publish(ServiceEvent("ProjectChanged", str(previous.id), payload={"action": "closed"}))
        return ServiceResult.success(True)

    def list_recent_projects(self) -> ServiceResult[list[ProjectDTO]]:
        try:
            return ServiceResult.success(self._store.list_recent())
        except Exception:
            return ServiceResult.failure(unexpected_error("PROJECT", operation="list_recent_projects"))

    def update_project(self, command: UpdateProjectCommand) -> ServiceResult[ProjectDTO]:
        if self._active is None:
            return ServiceResult.failure(app_error("PROJECT_NOT_OPEN", "当前没有打开的项目"))
        changes: dict[str, Any] = {"version": self._active.version + 1}
        if command.name is not None:
            if not command.name.strip():
                return ServiceResult.failure(app_error("PROJECT_NAME_INVALID", "项目名称无效"))
            changes["name"] = command.name.strip()
        if command.description is not None:
            changes["description"] = command.description
        if command.settings is not None:
            changes["settings"] = dict(command.settings)
        try:
            self._active = self._store.update(self._active.model_copy(update=changes))
        except Exception:
            return ServiceResult.failure(unexpected_error("PROJECT", operation="update_project"))
        self._events.publish(ServiceEvent("ProjectChanged", str(self._active.id), payload={"action": "updated"}))
        return ServiceResult.success(self._active)

    def get_project_health(self) -> ServiceResult[ProjectHealth]:
        if self._active is None:
            return ServiceResult.failure(app_error("PROJECT_NOT_OPEN", "当前没有打开的项目"))
        root = Path(self._active.root_path)
        issues: list[str] = []
        db_exists = (root / "project.db").is_file()
        manifest_exists = (root / "project.json").is_file()
        writable = root.is_dir() and os.access(root, os.W_OK)
        if not db_exists:
            issues.append("database_missing")
        if not manifest_exists:
            issues.append("manifest_missing")
        if not writable:
            issues.append("root_not_writable")
        return ServiceResult.success(ProjectHealth(root.is_dir(), db_exists, manifest_exists, writable, tuple(issues)))

    def create_backup(self, target: str) -> ServiceResult[str]:
        if self._active is None:
            return ServiceResult.failure(app_error("PROJECT_NOT_OPEN", "当前没有打开的项目"))
        source = Path(self._active.root_path)
        target_path = Path(target).resolve()
        if target_path.exists():
            return ServiceResult.failure(app_error("PROJECT_BACKUP_EXISTS", "备份目标已存在"))
        try:
            shutil.copytree(source, target_path)
        except Exception:
            return ServiceResult.failure(unexpected_error("PROJECT", operation="create_backup"))
        return ServiceResult.success(str(target_path))

    def restore_backup(self, source: str) -> ServiceResult[bool]:
        if self._active is None:
            return ServiceResult.failure(app_error("PROJECT_NOT_OPEN", "当前没有打开的项目"))
        backup = Path(source).resolve()
        if not (backup / "project.db").is_file() or not (backup / "project.json").is_file():
            return ServiceResult.failure(app_error("PROJECT_BACKUP_INVALID", "备份无效"))
        return ServiceResult.failure(
            app_error(
                "PROJECT_RESTORE_CONFIRMATION_REQUIRED",
                "恢复会覆盖当前项目",
                recoverable=True,
                suggested_action="请在界面二次确认后调用集成层恢复事务",
            )
        )

    def archive_project(self) -> ServiceResult[ProjectDTO]:
        if self._active is None:
            return ServiceResult.failure(app_error("PROJECT_NOT_OPEN", "当前没有打开的项目"))
        archived = self._active.model_copy(
            update={"status": ProjectStatus.ARCHIVED, "version": self._active.version + 1}
        )
        try:
            self._active = self._store.update(archived)
        except Exception:
            return ServiceResult.failure(unexpected_error("PROJECT", operation="archive_project"))
        self._events.publish(ServiceEvent("ProjectChanged", str(archived.id), payload={"action": "archived"}))
        return ServiceResult.success(self._active)
