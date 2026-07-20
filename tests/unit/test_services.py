from pathlib import Path

from roadlabel.domain.dto import ModelProfileDTO, TaskDTO, TaskItemDTO, TaskStatus
from roadlabel.infrastructure.database import SqliteRepository, create_session_factory
from roadlabel.infrastructure.secrets import MemorySecretStore


def repository(tmp_path: Path) -> SqliteRepository:
    return SqliteRepository(create_session_factory(tmp_path / "project.db"))


def test_model_secret_never_enters_database(tmp_path):
    repo = repository(tmp_path)
    secrets = MemorySecretStore()
    secrets.set("model-profile:test", "synthetic-test-secret")
    profile = ModelProfileDTO(
        base_url="https://example.test/v1", model_name="vision", credential_ref="model-profile:test"
    )
    saved = repo.save_model_profile(profile)
    assert secrets.get(saved.credential_ref) == "synthetic-test-secret"
    assert "synthetic-test-secret" not in repo.database_text()
    assert "synthetic-test-secret" not in (tmp_path / "project.db").read_bytes().decode("latin1")


def test_task_pause_and_completed_item_are_idempotent(tmp_path):
    repo = repository(tmp_path)
    task = TaskDTO(project_id="p1", task_type="batch_annotation")
    task.items = [
        TaskItemDTO(task_id=task.id, image_id="i1", idempotency_key="one"),
        TaskItemDTO(task_id=task.id, image_id="i2", idempotency_key="two"),
    ]
    repo.create_task(task)
    repo.set_task_status(task.id, TaskStatus.RUNNING)
    first = repo.claim_next_item(task.id)
    assert first and first.attempt_count == 1
    repo.complete_item(first.id)
    second = repo.claim_next_item(task.id)
    assert second and second.id != first.id
    assert repo.claim_next_item(task.id) is None


def test_recovery_only_requeues_processing_items(tmp_path):
    repo = repository(tmp_path)
    task = TaskDTO(project_id="p1", task_type="batch_annotation")
    task.items = [TaskItemDTO(task_id=task.id, image_id="i1", idempotency_key="recover")]
    repo.create_task(task)
    claimed = repo.claim_next_item(task.id)
    assert claimed
    assert repo.recover_processing_items() == 1
    retried = repo.claim_next_item(task.id)
    assert retried and retried.id == claimed.id and retried.attempt_count == 2
