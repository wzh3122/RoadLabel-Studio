from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from roadlabel.infrastructure.models import (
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
    Task,
    TaskItem,
)
from roadlabel.infrastructure.persistence import create_sqlite_engine, make_session_factory
from roadlabel.infrastructure.repositories import (
    AnnotationSqlRepository,
    ConflictError,
    ExportSqlRepository,
    ModelProfileSqlRepository,
    PolicySqlRepository,
    RepositoryError,
    ImmutableRecordError,
    TaskSqlRepository,
)
from roadlabel.infrastructure.schema import initialize_schema


@pytest.fixture
def repository_db(tmp_path: Path):
    path = tmp_path / "project.db"
    engine = create_sqlite_engine(path)
    initialize_schema(engine)
    factory = make_session_factory(engine)
    ids = seed_core(factory, tmp_path)
    yield engine, factory, path, ids
    engine.dispose()


def test_switch_model_profile_is_atomic_and_keeps_secret_out_of_database(repository_db) -> None:
    engine, factory, path, ids = repository_db
    repository = ModelProfileSqlRepository(factory)
    first = ModelProfile(
        project_id=ids["project"],
        base_url="https://one.invalid/v1",
        model_name="one",
        credential_ref="keyring:one",
        enabled=True,
    )
    second = ModelProfile(
        project_id=ids["project"],
        base_url="https://two.invalid/v1",
        model_name="two",
        credential_ref="keyring:two",
        enabled=False,
    )
    repository.add(first)
    repository.add(second)
    repository.activate(ids["project"], second.id)

    with Session(engine) as session:
        enabled = list(session.scalars(select(ModelProfile).where(ModelProfile.enabled.is_(True))))
        project = session.get(Project, ids["project"])
    assert [profile.id for profile in enabled] == [second.id]
    assert project.active_model_profile_id == second.id

    test_secret = "rls_test_secret_never_persist_4f8c"
    unsafe = ModelProfile(
        project_id=ids["project"],
        base_url="https://unsafe.invalid/v1",
        model_name="unsafe",
        credential_ref="keyring:unsafe",
        custom_headers_encrypted_or_redacted_json={"Authorization": test_secret},
    )
    with pytest.raises(RepositoryError, match="keyring"):
        repository.add(unsafe)
    engine.dispose()
    assert test_secret.encode() not in path.read_bytes()


def test_publish_policy_updates_active_pointer_and_payload_freezes(repository_db) -> None:
    engine, factory, _, ids = repository_db
    version = PolicySqlRepository(factory).publish(ids["project"], ids["policy_version"])
    assert version.status == "published"
    with Session(engine) as session:
        project = session.get(Project, ids["project"])
        persisted = session.get(PolicyVersion, ids["policy_version"])
    assert project.active_policy_version_id == ids["policy_version"]
    assert persisted.published_at is not None


def test_model_result_does_not_replace_active_human_annotation(repository_db) -> None:
    engine, factory, _, ids = repository_db
    with factory.begin() as session:
        human = AnnotationSet(
            image_id=ids["image"],
            policy_version_id=ids["policy_version"],
            source="human",
            is_active=True,
            risk_level="low",
            review_status="confirmed",
        )
        session.add(human)
    model_set = AnnotationSet(
        image_id=ids["image"],
        policy_version_id=ids["policy_version"],
        source="model",
        is_active=True,
        risk_level="medium",
        review_status="required",
    )
    AnnotationSqlRepository(factory).save_model_result(model_set, [new_annotation(model_set.id)])

    with Session(engine) as session:
        sets = list(session.scalars(select(AnnotationSet).where(AnnotationSet.image_id == ids["image"])))
    active = [item for item in sets if item.is_active]
    assert len(active) == 1
    assert active[0].source == "human"
    assert next(item for item in sets if item.id == model_set.id).is_active is False


def test_human_patch_checks_version_and_writes_history_and_review(repository_db) -> None:
    engine, factory, _, ids = repository_db
    annotation_id = seed_annotation(factory, ids)
    repository = AnnotationSqlRepository(factory)
    patched = repository.save_human_patch(annotation_id, 1, {"xmax": 25.0}, reason="edge corrected")
    assert patched.version == 2
    assert patched.source == "human"
    assert patched.xmax == 25.0

    with pytest.raises(ConflictError, match="another editor"):
        repository.save_human_patch(annotation_id, 1, {"xmax": 30.0})

    with Session(engine) as session:
        history_count = session.scalar(select(func.count()).select_from(OperationHistory))
        review = session.scalar(select(Review))
    assert history_count == 1
    assert review.before_json["xmax"] == 20.0
    assert review.after_json["xmax"] == 25.0
    assert review.reason == "edge corrected"


def test_invalid_human_patch_rolls_back_without_audit_rows(repository_db) -> None:
    engine, factory, _, ids = repository_db
    annotation_id = seed_annotation(factory, ids)
    with pytest.raises(RepositoryError, match="outside the image"):
        AnnotationSqlRepository(factory).save_human_patch(annotation_id, 1, {"xmax": 1000.0})
    with Session(engine) as session:
        annotation = session.get(Annotation, annotation_id)
        reviews = session.scalar(select(func.count()).select_from(Review))
        history = session.scalar(select(func.count()).select_from(OperationHistory))
    assert annotation.version == 1
    assert annotation.xmax == 20.0
    assert reviews == history == 0


def test_inactive_historical_annotation_cannot_be_rewritten(repository_db) -> None:
    engine, factory, _, ids = repository_db
    annotation_id = seed_annotation(factory, ids)
    with factory.begin() as session:
        annotation = session.get(Annotation, annotation_id)
        annotation_set = session.get(AnnotationSet, annotation.annotation_set_id)
        annotation_set.is_active = False
    with pytest.raises(ImmutableRecordError, match="historical"):
        AnnotationSqlRepository(factory).save_human_patch(annotation_id, 1, {"xmax": 25.0})
    with Session(engine) as session:
        persisted = session.get(Annotation, annotation_id)
    assert persisted.xmax == 20.0


def test_concurrent_claim_returns_each_task_item_once(repository_db) -> None:
    engine, factory, _, ids = repository_db
    task_id = seed_task(factory, ids, item_count=8)

    def claim() -> str | None:
        item = TaskSqlRepository(factory).claim_next(task_id)
        return item.id if item else None

    with ThreadPoolExecutor(max_workers=8) as pool:
        claims = list(pool.map(lambda _: claim(), range(16)))
    claimed_ids = [item_id for item_id in claims if item_id is not None]
    assert len(claimed_ids) == 8
    assert len(set(claimed_ids)) == 8
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(TaskItem).where(TaskItem.status == "queued")) == 0


def test_export_snapshot_freezes_project_image_and_annotation_versions(repository_db) -> None:
    engine, factory, _, ids = repository_db
    annotation_id = seed_annotation(factory, ids)
    record = ExportSqlRepository(factory).create_snapshot(
        ids["project"],
        {"formats": ["yolo"]},
        "exports/run-1",
    )
    with Session(engine) as session:
        persisted = session.get(ExportRecord, record.id)
    assert persisted.snapshot_json["project_id"] == ids["project"]
    assert persisted.snapshot_json["images"][0]["image_id"] == ids["image"]
    assert persisted.snapshot_json["images"][0]["annotation_set_id"] is not None
    assert annotation_id


def seed_core(factory, tmp_path: Path) -> dict[str, str]:
    with factory.begin() as session:
        project = Project(name="Road", root_path=str((tmp_path / "road-project").resolve()))
        session.add(project)
        session.flush()
        policy = Policy(project_id=project.id, name="Road policy")
        session.add(policy)
        session.flush()
        version = PolicyVersion(
            policy_id=policy.id,
            version_number=1,
            status="validated",
            source_prompt="road defects",
            policy_json={"domain": "road", "classes": []},
            schema_version="1",
            validation_json={"valid": True},
            content_hash="b" * 64,
        )
        image = Image(
            project_id=project.id,
            relative_or_external_path="images/a.jpg",
            path_kind="relative",
            file_name="a.jpg",
            sha256="c" * 64,
            width=100,
            height=80,
            format="jpeg",
            file_size=120,
        )
        session.add_all([version, image])
        session.flush()
        return {"project": project.id, "policy": policy.id, "policy_version": version.id, "image": image.id}


def new_annotation(annotation_set_id: str) -> Annotation:
    return Annotation(
        annotation_set_id=annotation_set_id,
        class_definition_id="00000000-0000-0000-0000-000000000001",
        class_id_snapshot=0,
        class_name_snapshot="crack",
        xmin=2,
        ymin=3,
        xmax=20,
        ymax=30,
        model_confidence=0.8,
        risk_level="medium",
        source="model",
        review_status="required",
    )


def seed_annotation(factory, ids: dict[str, str]) -> str:
    with factory.begin() as session:
        annotation_set = AnnotationSet(
            image_id=ids["image"],
            policy_version_id=ids["policy_version"],
            source="model",
            is_active=True,
            risk_level="medium",
            review_status="required",
        )
        session.add(annotation_set)
        session.flush()
        annotation = new_annotation(annotation_set.id)
        session.add(annotation)
        session.flush()
        return annotation.id


def seed_task(factory, ids: dict[str, str], *, item_count: int) -> str:
    with factory.begin() as session:
        profile = ModelProfile(
            project_id=ids["project"],
            base_url="https://task.invalid/v1",
            model_name="vision",
            credential_ref="keyring:task",
        )
        session.add(profile)
        session.flush()
        task = Task(
            project_id=ids["project"],
            task_type="annotation",
            status="queued",
            policy_version_id=ids["policy_version"],
            model_profile_id=profile.id,
            model_profile_snapshot_json={"model_name": "vision", "credential_ref": "keyring:task"},
            config_json={},
            total_count=item_count,
        )
        session.add(task)
        session.flush()
        session.add_all(
            TaskItem(
                task_id=task.id,
                image_id=ids["image"],
                stage="annotation",
                status="queued",
                attempt_count=0,
                idempotency_key=f"{task.id}:{index}",
                input_snapshot_json={"image_id": ids["image"]},
            )
            for index in range(item_count)
        )
        return task.id
