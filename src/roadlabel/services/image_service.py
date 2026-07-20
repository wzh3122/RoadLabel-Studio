"""Image import orchestration; decoding and thumbnail work are delegated."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from threading import RLock
from typing import Iterable, Protocol
from uuid import uuid4

from roadlabel.dto import ImageAssetDTO

from .common import OperationRef, Page, ServiceResult, app_error, unexpected_error
from .events import EventBus, ServiceEvent
from .ports import ImageInspector, Scheduler
from .states import ImageStatus, ReviewStatus


class ImageStore(Protocol):
    def add_many(self, images: list[ImageAssetDTO]) -> None: ...
    def find_by_hash(self, project_id: str, sha256: str) -> ImageAssetDTO | None: ...
    def query(self, project_id: str, filters: dict[str, object], offset: int, limit: int) -> tuple[list[ImageAssetDTO], int]: ...
    def get(self, image_id: str) -> ImageAssetDTO | None: ...
    def update_status(self, ids: list[str], status: str, reason: str | None = None) -> None: ...
    def remove_references(self, ids: list[str]) -> None: ...
    def relink(self, mapping: dict[str, str]) -> None: ...


@dataclass(frozen=True, slots=True)
class ImportCandidate:
    path: str
    supported: bool
    error_code: str | None = None


@dataclass(frozen=True, slots=True)
class ImportPreview:
    candidates: list[ImportCandidate]
    supported_count: int
    rejected_count: int


@dataclass(frozen=True, slots=True)
class ImportImagesCommand:
    project_id: str
    paths: list[str]
    thumbnail_directory: str
    duplicate_strategy: str = "skip"


class ImageService:
    SUPPORTED_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}

    def __init__(self, store: ImageStore, inspector: ImageInspector, scheduler: Scheduler, events: EventBus) -> None:
        self._store = store
        self._inspector = inspector
        self._scheduler = scheduler
        self._events = events
        self._operation_errors: dict[str, list[dict[str, str]]] = {}
        self._lock = RLock()

    def scan_import_sources(self, paths: Iterable[str], recursive: bool = False) -> ServiceResult[ImportPreview]:
        candidates: list[ImportCandidate] = []
        for raw in paths:
            path = Path(raw)
            entries = path.rglob("*") if path.is_dir() and recursive else (path.iterdir() if path.is_dir() else [path])
            try:
                for entry in entries:
                    if entry.is_file():
                        supported = entry.suffix.lower() in self.SUPPORTED_SUFFIXES
                        candidates.append(ImportCandidate(str(entry.resolve()), supported, None if supported else "IMAGE_FORMAT_UNSUPPORTED"))
            except OSError:
                candidates.append(ImportCandidate(str(path), False, "IMAGE_PATH_UNREADABLE"))
        supported = sum(item.supported for item in candidates)
        return ServiceResult.success(ImportPreview(candidates, supported, len(candidates) - supported))

    def import_images(self, command: ImportImagesCommand) -> ServiceResult[OperationRef]:
        if command.duplicate_strategy not in {"skip", "keep_reference", "link_existing"}:
            return ServiceResult.failure(app_error("IMAGE_DUPLICATE_STRATEGY_INVALID", "重复图片策略无效"))
        operation_id = uuid4().hex
        with self._lock:
            self._operation_errors[operation_id] = []
        self._scheduler.submit(lambda: self._run_import(operation_id, command))
        return ServiceResult.success(OperationRef(operation_id=operation_id))

    def _run_import(self, operation_id: str, command: ImportImagesCommand) -> None:
        created: list[ImageAssetDTO] = []
        errors: list[dict[str, str]] = []
        thumbnail_root = Path(command.thumbnail_directory)
        try:
            thumbnail_root.mkdir(parents=True, exist_ok=True)
            for raw in command.paths:
                path = Path(raw).resolve()
                try:
                    if path.suffix.lower() not in self.SUPPORTED_SUFFIXES:
                        raise ValueError("unsupported")
                    digest = _sha256(path)
                    existing = self._store.find_by_hash(command.project_id, digest)
                    if existing and command.duplicate_strategy in {"skip", "link_existing"}:
                        continue
                    width, height, format_name = self._inspector.inspect(path)
                    image_id = str(uuid4())
                    self._inspector.create_thumbnail(path, thumbnail_root / f"{image_id}.jpg")
                    created.append(
                        ImageAssetDTO(
                            id=image_id,
                            project_id=command.project_id,
                            path=str(path),
                            file_name=path.name,
                            sha256=digest,
                            width=width,
                            height=height,
                            format=format_name,
                            file_size=path.stat().st_size,
                            status=ImageStatus.IMPORTED,
                            review_status=ReviewStatus.PENDING,
                        )
                    )
                except Exception:
                    errors.append({"path": str(path), "code": "IMAGE_DECODE_FAILED"})
            if created:
                self._store.add_many(created)
        except Exception:
            errors.append({"path": "<batch>", "code": "IMAGE_IMPORT_FAILED"})
        with self._lock:
            self._operation_errors[operation_id] = errors
        self._events.publish(
            ServiceEvent("ImagesImported", operation_id=operation_id, payload={"imported": len(created), "failed": len(errors)})
        )

    def get_operation_errors(self, operation_id: str) -> ServiceResult[list[dict[str, str]]]:
        with self._lock:
            if operation_id not in self._operation_errors:
                return ServiceResult.failure(app_error("IMAGE_OPERATION_NOT_FOUND", "导入操作不存在"))
            return ServiceResult.success(list(self._operation_errors[operation_id]))

    def query_images(self, project_id: str, filters: dict[str, object], page: int, page_size: int) -> ServiceResult[Page[ImageAssetDTO]]:
        if page < 1 or page_size < 1:
            return ServiceResult.failure(app_error("IMAGE_PAGE_INVALID", "分页参数无效"))
        try:
            items, total = self._store.query(project_id, filters, (page - 1) * page_size, page_size)
            return ServiceResult.success(Page(items=tuple(items), total=total, page=page, page_size=page_size))
        except Exception:
            return ServiceResult.failure(unexpected_error("IMAGE", operation="query_images"))

    def get_image_detail(self, image_id: str) -> ServiceResult[ImageAssetDTO]:
        image = self._store.get(image_id)
        return ServiceResult.success(image) if image else ServiceResult.failure(app_error("IMAGE_NOT_FOUND", "图片不存在"))

    def exclude_images(self, ids: list[str], reason: str) -> ServiceResult[bool]:
        if not reason.strip():
            return ServiceResult.failure(app_error("IMAGE_EXCLUDE_REASON_REQUIRED", "剔除图片需要填写原因"))
        return self._update_status(ids, ImageStatus.EXCLUDED, reason)

    def restore_images(self, ids: list[str]) -> ServiceResult[bool]:
        return self._update_status(ids, ImageStatus.IMPORTED)

    def _update_status(self, ids: list[str], status: ImageStatus, reason: str | None = None) -> ServiceResult[bool]:
        try:
            self._store.update_status(ids, status.value, reason)
            return ServiceResult.success(True)
        except Exception:
            return ServiceResult.failure(unexpected_error("IMAGE", operation="update_status"))

    def remove_project_references(self, ids: list[str], *, confirmed: bool = False) -> ServiceResult[bool]:
        if not confirmed:
            return ServiceResult.failure(app_error("IMAGE_CONFIRMATION_REQUIRED", "移除图片引用需要二次确认", recoverable=True))
        try:
            self._store.remove_references(ids)
            return ServiceResult.success(True)
        except Exception:
            return ServiceResult.failure(unexpected_error("IMAGE", operation="remove_references"))

    def locate_missing_files(self, project_id: str) -> ServiceResult[list[ImageAssetDTO]]:
        result = self.query_images(project_id, {}, 1, 1_000_000)
        if not result.ok:
            return ServiceResult.failure(result.error)  # type: ignore[arg-type]
        return ServiceResult.success([item for item in result.value.items if not Path(item.path).is_file()])  # type: ignore[union-attr]

    def relink_files(self, mapping: dict[str, str]) -> ServiceResult[bool]:
        if any(not Path(path).is_file() for path in mapping.values()):
            return ServiceResult.failure(app_error("IMAGE_RELINK_TARGET_MISSING", "部分重链接文件不存在"))
        try:
            self._store.relink(mapping)
            return ServiceResult.success(True)
        except Exception:
            return ServiceResult.failure(unexpected_error("IMAGE", operation="relink_files"))


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
