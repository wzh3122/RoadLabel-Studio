from __future__ import annotations

from pathlib import Path
import secrets

from roadlabel.domain.dto import ModelProfileDTO
from roadlabel.infrastructure.database import SqliteRepository, create_session_factory
from roadlabel.infrastructure.secrets import MemorySecretStore
from roadlabel.services.model_profile_service import ModelProfileService


def test_model_profile_persists_only_credential_reference(tmp_path: Path) -> None:
    repository = SqliteRepository(create_session_factory(tmp_path / "project.db"))
    vault = MemorySecretStore()
    service = ModelProfileService(repository, vault)
    test_secret = secrets.token_urlsafe(24)

    saved = service.save_profile(
        ModelProfileDTO(base_url="https://mock.invalid/v1", model_name="mock-vision"),
        test_secret,
    )

    assert vault.get(saved.credential_ref) == test_secret
    assert test_secret not in repository.database_text()
    assert test_secret not in (tmp_path / "project.db").read_bytes().decode("latin1")
