import asyncio

from roadlabel.ui.model_center.desktop_service import DesktopModelCenterService
from roadlabel.ui.model_center.models import ModelConfigDraft


def test_desktop_profile_never_writes_api_key_to_disk(tmp_path, monkeypatch):
    vault = {}
    monkeypatch.setattr("keyring.set_password", lambda service, user, value: vault.__setitem__((service, user), value))
    monkeypatch.setattr("keyring.get_password", lambda service, user: vault.get((service, user)))
    service = DesktopModelCenterService(tmp_path)

    saved = asyncio.run(service.save_profile(ModelConfigDraft(
        api_base_url="https://example.invalid/v1/", api_key="sensitive-test-token",
        model_name="vision-model",
    )))

    assert saved.api_key == ""
    assert "sensitive-test-token" not in service.profile_path.read_text(encoding="utf-8")
    assert vault[(service.SERVICE, service.KEY_USER)] == "sensitive-test-token"
