"""Minimal project database with WAL, constraints and repository operations."""

from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import Boolean, Integer, String, Text, UniqueConstraint, create_engine, event, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from roadlabel.domain.dto import ModelProfileDTO, TaskDTO, TaskItemDTO, TaskStatus


class Base(DeclarativeBase):
    pass


class SchemaMeta(Base):
    __tablename__ = "schema_meta"
    key: Mapped[str] = mapped_column(String, primary_key=True)
    value: Mapped[str] = mapped_column(String, nullable=False)


class ModelProfileRow(Base):
    __tablename__ = "model_profiles"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    base_url: Mapped[str] = mapped_column(String, nullable=False)
    model_name: Mapped[str] = mapped_column(String, nullable=False)
    credential_ref: Mapped[str | None] = mapped_column(String)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    bbox_risk_override: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    config_json: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class ModelDiagnosticRow(Base):
    __tablename__ = "model_diagnostics"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    profile_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    summary: Mapped[str] = mapped_column(String(500), nullable=False)
    stale: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class TaskRow(Base):
    __tablename__ = "tasks"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    task_type: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)


class TaskItemRow(Base):
    __tablename__ = "task_items"
    __table_args__ = (UniqueConstraint("idempotency_key"),)
    id: Mapped[str] = mapped_column(String, primary_key=True)
    task_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    image_id: Mapped[str] = mapped_column(String, nullable=False)
    slice_id: Mapped[str] = mapped_column(String, nullable=False)
    stage: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False)


def create_session_factory(path: str | Path) -> sessionmaker[Session]:
    """Initialize a project SQLite database using resilient pragmas."""

    db_path = Path(path).resolve()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{db_path.as_posix()}")

    @event.listens_for(engine, "connect")
    def set_sqlite_pragma(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()

    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    with factory.begin() as session:
        if session.get(SchemaMeta, "schema_version") is None:
            session.add(SchemaMeta(key="schema_version", value="1"))
    return factory


class SqliteRepository:
    """Small repository used by services without leaking ORM objects."""

    def __init__(self, factory: sessionmaker[Session]):
        self._factory = factory

    def save_model_profile(self, profile: ModelProfileDTO) -> ModelProfileDTO:
        payload = profile.model_dump(mode="json")
        with self._factory.begin() as session:
            if profile.enabled:
                for row in session.scalars(select(ModelProfileRow).where(ModelProfileRow.enabled.is_(True))):
                    row.enabled = False
            row = session.get(ModelProfileRow, profile.id)
            if row is None:
                row = ModelProfileRow(id=profile.id)
                session.add(row)
            row.base_url = str(profile.base_url)
            row.model_name = profile.model_name
            row.credential_ref = profile.credential_ref
            row.enabled = profile.enabled
            row.bbox_risk_override = profile.bbox_risk_override
            row.config_json = json.dumps(payload, ensure_ascii=False)
            row.version = profile.version
        return profile

    # ModelProfileService store contract. These aliases keep the UI/service
    # integration independent from the ORM representation.
    def save(self, profile):
        return self.save_model_profile(profile)

    def get(self, profile_id: str):
        from roadlabel.dto import ModelProfileDTO as SharedModelProfileDTO
        with self._factory() as session:
            row = session.get(ModelProfileRow, profile_id)
            return SharedModelProfileDTO.model_validate_json(row.config_json) if row else None

    def get_active(self):
        from roadlabel.dto import ModelProfileDTO as SharedModelProfileDTO
        with self._factory() as session:
            row = session.scalars(select(ModelProfileRow).where(ModelProfileRow.enabled.is_(True))).first()
            return SharedModelProfileDTO.model_validate_json(row.config_json) if row else None

    def activate_only(self, profile_id: str):
        profile = self.get(profile_id)
        if profile is None:
            raise KeyError(profile_id)
        return self.save_model_profile(profile.model_copy(update={"enabled": True, "version": profile.version + 1}))

    def list_diagnostics(self, profile_id: str):
        from roadlabel.services.model_profile_service import DiagnosticRecord
        with self._factory() as session:
            rows = session.scalars(
                select(ModelDiagnosticRow).where(ModelDiagnosticRow.profile_id == profile_id)
            ).all()
            return [DiagnosticRecord(r.id, r.profile_id, r.kind, r.status, r.summary, r.stale) for r in rows]

    def save_diagnostic(self, record) -> None:
        with self._factory.begin() as session:
            session.merge(ModelDiagnosticRow(
                id=record.id, profile_id=record.profile_id, kind=record.kind,
                status=record.status, summary=record.summary[:500], stale=record.stale,
            ))

    def mark_diagnostics_stale(self, profile_id: str) -> None:
        with self._factory.begin() as session:
            session.query(ModelDiagnosticRow).filter(
                ModelDiagnosticRow.profile_id == profile_id
            ).update({"stale": True})

    def database_text(self) -> str:
        """Return textual columns for security tests, excluding SQLite internals."""
        with self._factory() as session:
            rows = session.scalars(select(ModelProfileRow)).all()
            return "\n".join(
                f"{r.base_url} {r.model_name} {r.credential_ref} {r.config_json}" for r in rows
            )

    def create_task(self, task: TaskDTO) -> TaskDTO:
        with self._factory.begin() as session:
            session.add(TaskRow(id=task.id, project_id=task.project_id, task_type=task.task_type, status=task.status))
            session.add_all(
                TaskItemRow(
                    id=i.id,
                    task_id=i.task_id,
                    image_id=i.image_id,
                    slice_id=i.slice_id,
                    stage=i.stage,
                    status=i.status,
                    attempt_count=i.attempt_count,
                    idempotency_key=i.idempotency_key,
                )
                for i in task.items
            )
        return task

    def set_task_status(self, task_id: str, status: TaskStatus) -> None:
        with self._factory.begin() as session:
            row = session.get(TaskRow, task_id)
            if row is None:
                raise KeyError(task_id)
            row.status = status

    def claim_next_item(self, task_id: str) -> TaskItemDTO | None:
        """Atomically claim one queued/retry item; completed items never match."""
        with self._factory.begin() as session:
            row = session.scalars(
                select(TaskItemRow)
                .where(TaskItemRow.task_id == task_id, TaskItemRow.status.in_(["queued", "retry_pending"]))
                .order_by(TaskItemRow.id)
                .limit(1)
            ).first()
            if row is None:
                return None
            updated = session.query(TaskItemRow).filter(
                TaskItemRow.id == row.id,
                TaskItemRow.status.in_(["queued", "retry_pending"]),
            ).update({"status": "processing", "attempt_count": TaskItemRow.attempt_count + 1})
            if updated != 1:
                return None
            session.flush()
            return TaskItemDTO(
                id=row.id, task_id=row.task_id, image_id=row.image_id, slice_id=row.slice_id,
                stage=row.stage, status=row.status, attempt_count=row.attempt_count,
                idempotency_key=row.idempotency_key,
            )

    def complete_item(self, item_id: str) -> None:
        with self._factory.begin() as session:
            row = session.get(TaskItemRow, item_id)
            if row is None:
                raise KeyError(item_id)
            if row.status != "processing":
                raise ValueError("only processing items can complete")
            row.status = "completed"

    def recover_processing_items(self) -> int:
        with self._factory.begin() as session:
            return session.query(TaskItemRow).filter(TaskItemRow.status == "processing").update(
                {"status": "retry_pending"}
            )
