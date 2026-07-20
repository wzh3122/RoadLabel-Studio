from __future__ import annotations

import secrets

from roadlabel.dto import AnnotationPolicyDTO, ImageAnnotationDTO, ModelProfileDTO
from roadlabel.services.annotation_service import AnnotationService, AnnotationVersionConflict
from roadlabel.services.events import EventBus
from roadlabel.services.model_profile_service import ModelProfileService, SaveProfileCommand, SecretUpdate
from roadlabel.services.policy_service import PolicyService


class ImmediateScheduler:
    def submit(self, callback):
        callback()


class Vault:
    def __init__(self):
        self.values = {}

    def set(self, reference, secret):
        self.values[reference] = secret

    def delete(self, reference):
        self.values.pop(reference, None)

    def exists(self, reference):
        return reference in self.values


class ProfileStore:
    def __init__(self):
        self.profiles = {}
        self.diagnostics = {}
        self.active = None

    def get_active(self): return self.active
    def get(self, profile_id): return self.profiles.get(profile_id)
    def save(self, profile): self.profiles[profile.id] = profile; return profile
    def activate_only(self, profile_id):
        self.active = self.profiles[profile_id].model_copy(update={"enabled": True})
        self.profiles[profile_id] = self.active
        return self.active
    def list_diagnostics(self, profile_id): return list(self.diagnostics.get(profile_id, []))
    def save_diagnostic(self, record): self.diagnostics.setdefault(record.profile_id, []).append(record)
    def mark_diagnostics_stale(self, profile_id):
        self.diagnostics[profile_id] = [type(item)(item.id, item.profile_id, item.kind, item.status, item.summary, True) for item in self.diagnostics.get(profile_id, [])]


class Tester:
    def run(self, test_kind, profile, *, cancelled):
        return {"status": "passed", "summary": f"{test_kind} passed"}


def test_profile_secret_is_vault_only_and_diagnostics_become_stale() -> None:
    store, vault = ProfileStore(), Vault()
    service = ModelProfileService(store, vault, Tester(), ImmediateScheduler(), EventBus())
    test_secret = secrets.token_urlsafe(24)
    created = service.save_profile(
        SaveProfileCommand("https://example.test/v1", "vision", secret_update=SecretUpdate.REPLACE, secret=test_secret)
    ).value

    assert created is not None
    assert test_secret not in created.model_dump_json()
    assert vault.values[created.credential_ref] == test_secret
    service.run_connection_test(created)
    updated = service.save_profile(
        SaveProfileCommand("https://example.test/v1", "vision-2", profile_id=created.id, secret_update=SecretUpdate.KEEP)
    )
    assert updated.ok
    assert store.diagnostics[created.id][0].stale


class PolicyStore:
    def __init__(self): self.items = {}; self.bound = set()
    def get(self, policy_id): return self.items.get(policy_id)
    def save(self, policy): self.items[policy.id] = policy; return policy
    def is_bound(self, policy_id): return policy_id in self.bound
    def next_version(self, policy_id): return max((item.version_number for item in self.items.values()), default=0) + 1


class Compiler:
    def compile_patch(self, draft, message, history): return {"source_prompt": message}


def policy() -> AnnotationPolicyDTO:
    return AnnotationPolicyDTO(
        id="policy-1", version_number=1, status="draft", domain="road", schema_version="1", detection_classes=()
    )


def test_agent_policy_change_requires_explicit_patch_application() -> None:
    store = PolicyStore()
    service = PolicyService(store, Compiler(), lambda _: [], lambda _: policy(), EventBus())
    draft = service.create_draft("road").value
    diff = service.compile_from_chat(draft.id, "new prompt", []).value
    assert store.get(draft.id).source_prompt == ""
    applied = service.apply_patch_to_draft(draft.id, diff.patch)
    assert applied.value.source_prompt == "new prompt"


def test_bound_policy_cannot_be_modified() -> None:
    store = PolicyStore(); store.save(policy()); store.bound.add("policy-1")
    service = PolicyService(store, Compiler(), lambda _: [], lambda _: policy(), EventBus())
    result = service.apply_patch_to_draft("policy-1", {"source_prompt": "x"})
    assert result.error.code == "POLICY_IMMUTABLE"


class AnnotationStore:
    def current(self, image_id): return None
    def history(self, image_id): return []
    def apply_patch(self, image_id, expected_version, patch, reason): raise AnnotationVersionConflict
    def undo(self, image_id, expected_version): raise AnnotationVersionConflict
    def redo(self, image_id, expected_version): raise AnnotationVersionConflict
    def confirm(self, image_id, expected_version): raise AnnotationVersionConflict


def test_annotation_conflict_is_recoverable_and_does_not_overwrite() -> None:
    result = AnnotationService(AnnotationStore(), EventBus()).save_human_patch("image", 1, {"objects": []}, reason="fix")
    assert result.error.code == "ANNOTATION_VERSION_CONFLICT"
    assert result.error.recoverable
    assert "刷新" in result.error.suggested_action
