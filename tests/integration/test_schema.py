from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from roadlabel.infrastructure.persistence import create_sqlite_engine
from roadlabel.infrastructure.schema import SCHEMA_VERSION, assert_integrity, initialize_schema
from roadlabel.infrastructure.models import (
    Annotation,
    AnnotationSet,
    Base,
    Image,
    ModelProfile,
    Policy,
    PolicyVersion,
    Project,
    Review,
    SchemaMeta,
)


@pytest.fixture
def database(tmp_path: Path):
    path = tmp_path / "project.db"
    engine = create_sqlite_engine(path)
    initialize_schema(engine)
    yield engine, None, path
    engine.dispose()


def test_initialization_is_versioned_idempotent_and_configures_pragmas(database) -> None:
    engine, _, _ = database
    initialize_schema(engine)
    assert set(Base.metadata.tables).issubset(inspect(engine).get_table_names())
    with Session(engine) as session:
        version = session.scalar(select(SchemaMeta.value).where(SchemaMeta.key == "schema_version"))
        foreign_keys = session.scalar(text("PRAGMA foreign_keys"))
        journal_mode = session.scalar(text("PRAGMA journal_mode"))
        busy_timeout = session.scalar(text("PRAGMA busy_timeout"))
    assert version == str(SCHEMA_VERSION)
    assert foreign_keys == 1
    assert journal_mode.casefold() == "wal"
    assert busy_timeout == 5000


def test_common_image_filters_use_declared_indexes(database) -> None:
    engine = database[0]
    with engine.connect() as connection:
        status_plan = connection.execute(
            text("EXPLAIN QUERY PLAN SELECT * FROM images WHERE project_id=:p AND status=:s"),
            {"p": "project", "s": "queued"},
        ).all()
        hash_plan = connection.execute(
            text("EXPLAIN QUERY PLAN SELECT * FROM images WHERE project_id=:p AND sha256=:h"),
            {"p": "project", "h": "0" * 64},
        ).all()
        name_plan = connection.execute(
            text("EXPLAIN QUERY PLAN SELECT * FROM images WHERE file_name=:n"),
            {"n": "a.jpg"},
        ).all()
    assert "ix_images_project_status" in str(status_plan)
    assert "ix_images_project_sha256" in str(hash_plan)
    assert "ix_images_file_name" in str(name_plan)


def test_foreign_keys_and_bbox_check_are_enforced(database) -> None:
    engine, _, _ = database
    with Session(engine) as session, pytest.raises(IntegrityError):
        with session.begin():
            session.add(
                Image(
                    project_id="missing",
                    relative_or_external_path="image.jpg",
                    path_kind="relative",
                    file_name="image.jpg",
                    sha256="0" * 64,
                    width=10,
                    height=10,
                    format="jpeg",
                    file_size=1,
                )
            )

    project, _, version, image = seed_policy_image(engine)
    with Session(engine) as session, pytest.raises(IntegrityError, match="ck_annotation_bbox_order"):
        with session.begin():
            annotation_set = AnnotationSet(
                image_id=image.id,
                policy_version_id=version.id,
                source="model",
                is_active=True,
                risk_level="low",
                review_status="pending",
            )
            session.add(annotation_set)
            session.flush()
            session.add(
                Annotation(
                    annotation_set_id=annotation_set.id,
                    class_definition_id="00000000-0000-0000-0000-000000000001",
                    class_id_snapshot=0,
                    class_name_snapshot="crack",
                    xmin=5,
                    ymin=1,
                    xmax=2,
                    ymax=4,
                    risk_level="low",
                    source="model",
                    review_status="pending",
                )
            )


def test_partial_unique_indexes_enforce_single_active_records(database) -> None:
    engine, _, _ = database
    project, _, version, image = seed_policy_image(engine)
    with Session(engine) as session, pytest.raises(IntegrityError):
        with session.begin():
            session.add_all(
                [
                    ModelProfile(project_id=project.id, base_url="https://a.invalid", model_name="a", credential_ref="ref:a", enabled=True),
                    ModelProfile(project_id=project.id, base_url="https://b.invalid", model_name="b", credential_ref="ref:b", enabled=True),
                ]
            )

    with Session(engine) as session, pytest.raises(IntegrityError):
        with session.begin():
            session.add_all(
                [
                    AnnotationSet(image_id=image.id, policy_version_id=version.id, source="model", is_active=True, risk_level="low", review_status="pending"),
                    AnnotationSet(image_id=image.id, policy_version_id=version.id, source="human", is_active=True, risk_level="low", review_status="confirmed"),
                ]
            )


def test_published_policy_and_review_records_are_database_immutable(database) -> None:
    engine = database[0]
    _, _, version, image = seed_policy_image(engine, status="published")
    with Session(engine) as session, pytest.raises(IntegrityError, match="immutable"):
        with session.begin():
            session.execute(update_sql("policy_versions", "policy_json = '{}'", version.id))

    with Session(engine) as session, session.begin():
        annotation_set = AnnotationSet(image_id=image.id, policy_version_id=version.id, source="human", is_active=True, risk_level="low", review_status="confirmed")
        session.add(annotation_set)
        session.flush()
        review = Review(image_id=image.id, annotation_set_id=annotation_set.id, action="confirm", actor_type="human")
        session.add(review)
        session.flush()
        review_id = review.id
    with Session(engine) as session, pytest.raises(IntegrityError, match="immutable"):
        with session.begin():
            session.execute(update_sql("reviews", "action = 'changed'", review_id))


def test_wal_database_reopens_cleanly(tmp_path: Path) -> None:
    path = tmp_path / "recovery.db"
    engine = create_sqlite_engine(path)
    initialize_schema(engine)
    with Session(engine) as session, session.begin():
        session.add(Project(name="recover", root_path=str((tmp_path / "project").resolve())))
    engine.dispose()
    reopened = create_sqlite_engine(path)
    assert_integrity(reopened)
    with Session(reopened) as session:
        assert session.scalar(select(Project.name)) == "recover"
    reopened.dispose()


def update_sql(table: str, assignment: str, record_id: str):
    return text(f"UPDATE {table} SET {assignment} WHERE id = :id").bindparams(id=record_id)


def seed_policy_image(engine, *, status: str = "validated"):
    with Session(engine) as session, session.begin():
        project = Project(name="Project", root_path=str(Path("C:/RoadLabel/TestProject").resolve()))
        session.add(project)
        session.flush()
        policy = Policy(project_id=project.id, name="Road")
        session.add(policy)
        session.flush()
        version = PolicyVersion(
            policy_id=policy.id,
            version_number=1,
            status=status,
            source_prompt="",
            policy_json={"domain": "road"},
            schema_version="1",
            content_hash="a" * 64,
        )
        session.add(version)
        image = Image(
            project_id=project.id,
            relative_or_external_path="image.jpg",
            path_kind="relative",
            file_name="image.jpg",
            sha256="1" * 64,
            width=100,
            height=80,
            format="jpeg",
            file_size=100,
        )
        session.add(image)
        session.flush()
        ids = project.id, policy.id, version.id, image.id
    with Session(engine) as session:
        return tuple(session.get(model, ident) for model, ident in zip((Project, Policy, PolicyVersion, Image), ids))
