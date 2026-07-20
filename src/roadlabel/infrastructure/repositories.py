"""SQLAlchemy repository implementations and atomic project transactions."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from .persistence import transaction
from .models import (
    Annotation,
    AnnotationSet,
    ExportRecord,
    Image,
    ModelProfile,
    OperationHistory,
    Policy,
    PolicyVersion,
    Project,
    Review,
    TaskItem,
    utc_now,
)


class RepositoryError(RuntimeError):
    """Base error for persistence contract violations."""


class NotFoundError(RepositoryError):
    pass


class ConflictError(RepositoryError):
    pass


class ImmutableRecordError(RepositoryError):
    pass


class ProjectSqlRepository:
    def __init__(self, factory: sessionmaker[Session]) -> None:
        self.factory = factory

    def get(self, project_id: str) -> Project | None:
        with self.factory() as session:
            return session.get(Project, project_id)

    def add(self, project: Project) -> Project:
        root = Path(project.root_path).expanduser().resolve()
        if not root.is_absolute():
            raise RepositoryError("project root must be absolute")
        project.root_path = str(root)
        with transaction(self.factory) as session:
            session.add(project)
        return project


class ModelProfileSqlRepository:
    _SENSITIVE_HEADERS = {"authorization", "proxy-authorization", "x-api-key", "api-key"}

    def __init__(self, factory: sessionmaker[Session]) -> None:
        self.factory = factory

    def get(self, profile_id: str) -> ModelProfile | None:
        with self.factory() as session:
            return session.get(ModelProfile, profile_id)

    def add(self, profile: ModelProfile) -> ModelProfile:
        header_names = {
            name.casefold()
            for name in (profile.custom_headers_encrypted_or_redacted_json or {})
        }
        if header_names & self._SENSITIVE_HEADERS:
            raise RepositoryError("sensitive headers must be stored in keyring")
        with transaction(self.factory) as session:
            if profile.enabled:
                session.execute(
                    update(ModelProfile)
                    .where(ModelProfile.project_id == profile.project_id, ModelProfile.enabled.is_(True))
                    .values(enabled=False, version=ModelProfile.version + 1)
                )
            session.add(profile)
            session.flush()
            if profile.enabled:
                project = session.get(Project, profile.project_id)
                if project is None:
                    raise NotFoundError("project not found")
                project.active_model_profile_id = profile.id
                project.version += 1
        return profile

    def activate(self, project_id: str, profile_id: str) -> ModelProfile:
        with transaction(self.factory) as session:
            profile = session.get(ModelProfile, profile_id)
            project = session.get(Project, project_id)
            if profile is None or profile.project_id != project_id:
                raise NotFoundError("model profile not found in project")
            if project is None:
                raise NotFoundError("project not found")
            session.execute(
                update(ModelProfile)
                .where(ModelProfile.project_id == project_id, ModelProfile.enabled.is_(True))
                .values(enabled=False, version=ModelProfile.version + 1)
            )
            profile.enabled = True
            profile.version += 1
            project.active_model_profile_id = profile.id
            project.version += 1
        return profile


class PolicySqlRepository:
    def __init__(self, factory: sessionmaker[Session]) -> None:
        self.factory = factory

    def publish(self, project_id: str, version_id: str) -> PolicyVersion:
        with transaction(self.factory) as session:
            version = session.get(PolicyVersion, version_id)
            if version is None:
                raise NotFoundError("policy version not found")
            family = session.get(Policy, version.policy_id)
            project = session.get(Project, project_id)
            if family is None or family.project_id != project_id or project is None:
                raise NotFoundError("policy version not found in project")
            if version.status != "validated":
                raise ConflictError("only a validated policy version can be published")
            version.status = "published"
            version.published_at = utc_now()
            project.active_policy_version_id = version.id
            project.version += 1
        return version


class ImageSqlRepository:
    def __init__(self, factory: sessionmaker[Session]) -> None:
        self.factory = factory

    def get(self, image_id: str) -> Image | None:
        with self.factory() as session:
            return session.get(Image, image_id)

    def add(self, image: Image) -> Image:
        with transaction(self.factory) as session:
            session.add(image)
        return image


class AnnotationSqlRepository:
    _PATCHABLE = {"xmin", "ymin", "xmax", "ymax", "risk_level", "review_status", "locked"}

    def __init__(self, factory: sessionmaker[Session]) -> None:
        self.factory = factory

    def save_model_result(self, annotation_set: AnnotationSet, annotations: list[Annotation]) -> AnnotationSet:
        if annotation_set.source not in {"model", "review_model"}:
            raise RepositoryError("model result source must be model or review_model")
        with transaction(self.factory) as session:
            active = session.scalar(
                select(AnnotationSet).where(
                    AnnotationSet.image_id == annotation_set.image_id,
                    AnnotationSet.is_active.is_(True),
                )
            )
            protect_human = active is not None and active.source == "human"
            if active is not None and not protect_human:
                active.is_active = False
                active.version += 1
            annotation_set.is_active = not protect_human
            session.add(annotation_set)
            session.flush()
            for annotation in annotations:
                annotation.annotation_set_id = annotation_set.id
                session.add(annotation)
        return annotation_set

    def save_human_patch(
        self,
        annotation_id: str,
        expected_version: int,
        changes: dict[str, Any],
        *,
        reason: str | None = None,
    ) -> Annotation:
        unknown = set(changes) - self._PATCHABLE
        if unknown:
            raise RepositoryError(f"unsupported annotation fields: {sorted(unknown)}")
        with transaction(self.factory) as session:
            annotation = session.get(Annotation, annotation_id)
            if annotation is None:
                raise NotFoundError("annotation not found")
            if annotation.locked:
                raise ImmutableRecordError("locked annotation cannot be edited")
            annotation_set = session.get(AnnotationSet, annotation.annotation_set_id)
            image = session.get(Image, annotation_set.image_id) if annotation_set else None
            if annotation_set is None or image is None:
                raise RepositoryError("annotation history is incomplete")
            if not annotation_set.is_active:
                raise ImmutableRecordError("historical annotation cannot be edited")
            before = {field: getattr(annotation, field) for field in self._PATCHABLE}
            candidate = before | changes
            if not (0 <= candidate["xmin"] < candidate["xmax"] <= image.width):
                raise RepositoryError("horizontal bbox coordinates are outside the image")
            if not (0 <= candidate["ymin"] < candidate["ymax"] <= image.height):
                raise RepositoryError("vertical bbox coordinates are outside the image")
            result = session.execute(
                update(Annotation)
                .where(Annotation.id == annotation_id, Annotation.version == expected_version)
                .values(**changes, source="human", version=expected_version + 1, updated_at=utc_now())
            )
            if result.rowcount != 1:
                raise ConflictError("annotation was modified by another editor")
            after = before | changes | {"source": "human", "version": expected_version + 1}
            group_id = str(uuid4())
            session.add(
                OperationHistory(
                    image_id=image.id,
                    group_id=group_id,
                    operation_type="annotation_patch",
                    forward_patch_json=changes,
                    reverse_patch_json={key: before[key] for key in changes},
                    sequence=1,
                    applied=True,
                )
            )
            session.add(
                Review(
                    image_id=image.id,
                    annotation_id=annotation.id,
                    annotation_set_id=annotation_set.id,
                    action="edit",
                    before_json=before,
                    after_json=after,
                    reason=reason,
                    actor_type="human",
                )
            )
            session.expire(annotation)
            session.refresh(annotation)
        return annotation


class TaskSqlRepository:
    def __init__(self, factory: sessionmaker[Session]) -> None:
        self.factory = factory

    def claim_next(self, task_id: str) -> TaskItem | None:
        with transaction(self.factory) as session:
            candidate_id = session.scalar(
                select(TaskItem.id)
                .where(TaskItem.task_id == task_id, TaskItem.status == "queued")
                .order_by(TaskItem.created_at, TaskItem.id)
                .limit(1)
            )
            if candidate_id is None:
                return None
            now = utc_now()
            result = session.execute(
                update(TaskItem)
                .where(TaskItem.id == candidate_id, TaskItem.status == "queued")
                .values(status="processing", attempt_count=TaskItem.attempt_count + 1, started_at=now, updated_at=now)
            )
            if result.rowcount != 1:
                return None
            claimed = session.get(TaskItem, candidate_id)
        return claimed


class ReviewSqlRepository:
    def __init__(self, factory: sessionmaker[Session]) -> None:
        self.factory = factory

    def list_for_image(self, image_id: str) -> list[Review]:
        with self.factory() as session:
            return list(session.scalars(select(Review).where(Review.image_id == image_id).order_by(Review.created_at)))


class ExportSqlRepository:
    def __init__(self, factory: sessionmaker[Session]) -> None:
        self.factory = factory

    def create_snapshot(self, project_id: str, request: dict[str, Any], target_path: str) -> ExportRecord:
        with transaction(self.factory) as session:
            project = session.get(Project, project_id)
            if project is None:
                raise NotFoundError("project not found")
            rows = session.execute(
                select(Image.id, Image.version, AnnotationSet.id, AnnotationSet.version)
                .outerjoin(
                    AnnotationSet,
                    (AnnotationSet.image_id == Image.id) & AnnotationSet.is_active.is_(True),
                )
                .where(Image.project_id == project_id)
                .order_by(Image.id)
            ).all()
            snapshot = {
                "project_id": project.id,
                "project_version": project.version,
                "policy_version_id": project.active_policy_version_id,
                "images": [
                    {
                        "image_id": image_id,
                        "image_version": image_version,
                        "annotation_set_id": set_id,
                        "annotation_set_version": set_version,
                    }
                    for image_id, image_version, set_id, set_version in rows
                ],
            }
            record = ExportRecord(
                project_id=project_id,
                status="created",
                request_json=request,
                snapshot_json=snapshot,
                target_path=target_path,
            )
            session.add(record)
        return record
