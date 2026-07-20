"""Immutable policy draft, validation and publishing workflows."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
import json
from typing import Any, Callable, Protocol, Sequence
from uuid import uuid4

from roadlabel.dto import AnnotationPolicyDTO

from .common import ServiceResult, app_error, unexpected_error
from .events import EventBus, ServiceEvent
from .ports import PolicyCompiler
from .states import PolicyStatus


class PolicyStore(Protocol):
    def get(self, policy_id: str) -> AnnotationPolicyDTO | None: ...
    def save(self, policy: AnnotationPolicyDTO) -> AnnotationPolicyDTO: ...
    def is_bound(self, policy_id: str) -> bool: ...
    def next_version(self, policy_id: str) -> int: ...


@dataclass(frozen=True, slots=True)
class PolicyDiff:
    draft_id: str
    patch: dict[str, Any]


class PolicyService:
    def __init__(
        self,
        store: PolicyStore,
        compiler: PolicyCompiler,
        validator: Callable[[AnnotationPolicyDTO], list[str]],
        template_loader: Callable[[str], AnnotationPolicyDTO],
        events: EventBus,
    ) -> None:
        self._store = store
        self._compiler = compiler
        self._validator = validator
        self._template_loader = template_loader
        self._events = events

    def create_draft(self, template_id: str) -> ServiceResult[AnnotationPolicyDTO]:
        try:
            draft = self._template_loader(template_id).model_copy(update={"status": PolicyStatus.DRAFT})
            return ServiceResult.success(self._store.save(draft))
        except Exception:
            return ServiceResult.failure(app_error("POLICY_TEMPLATE_INVALID", "策略模板不可用"))

    def compile_from_chat(
        self, draft_id: str, message: str, history: Sequence[dict[str, Any]]
    ) -> ServiceResult[PolicyDiff]:
        draft = self._store.get(draft_id)
        if draft is None:
            return ServiceResult.failure(app_error("POLICY_NOT_FOUND", "策略草稿不存在"))
        try:
            patch = self._compiler.compile_patch(draft, message, history)
            return ServiceResult.success(PolicyDiff(draft_id, deepcopy(patch)))
        except Exception:
            return ServiceResult.failure(unexpected_error("POLICY", operation="compile_from_chat"))

    def apply_patch_to_draft(self, draft_id: str, patch: dict[str, Any]) -> ServiceResult[AnnotationPolicyDTO]:
        draft = self._store.get(draft_id)
        if draft is None:
            return ServiceResult.failure(app_error("POLICY_NOT_FOUND", "策略草稿不存在"))
        if draft.status != PolicyStatus.DRAFT or self._store.is_bound(draft_id):
            return ServiceResult.failure(app_error("POLICY_IMMUTABLE", "该策略版本不可原地修改"))
        forbidden = {"id", "version_number", "status", "schema_version"} & patch.keys()
        if forbidden:
            return ServiceResult.failure(app_error("POLICY_PATCH_FORBIDDEN", "补丁包含不可修改字段"))
        try:
            updated = AnnotationPolicyDTO.model_validate({**draft.model_dump(), **deepcopy(patch)})
            return ServiceResult.success(self._store.save(updated))
        except Exception:
            return ServiceResult.failure(app_error("POLICY_SCHEMA_INVALID", "策略补丁未通过 Schema 校验"))

    def update_draft(self, policy: AnnotationPolicyDTO) -> ServiceResult[AnnotationPolicyDTO]:
        current = self._store.get(policy.id)
        if current is None:
            return ServiceResult.failure(app_error("POLICY_NOT_FOUND", "策略草稿不存在"))
        if current.status != PolicyStatus.DRAFT or self._store.is_bound(policy.id):
            return ServiceResult.failure(app_error("POLICY_IMMUTABLE", "该策略版本不可原地修改"))
        return ServiceResult.success(self._store.save(policy))

    def validate_policy(self, draft_id: str) -> ServiceResult[AnnotationPolicyDTO]:
        draft = self._store.get(draft_id)
        if draft is None:
            return ServiceResult.failure(app_error("POLICY_NOT_FOUND", "策略草稿不存在"))
        issues = self._validator(draft)
        if issues:
            return ServiceResult.failure(
                app_error("POLICY_VALIDATION_FAILED", "策略校验失败", context={"issues": list(issues)})
            )
        validated = draft.model_copy(update={"status": PolicyStatus.VALIDATED})
        return ServiceResult.success(self._store.save(validated))

    def publish_policy(self, draft_id: str) -> ServiceResult[AnnotationPolicyDTO]:
        policy = self._store.get(draft_id)
        if policy is None or policy.status != PolicyStatus.VALIDATED:
            return ServiceResult.failure(app_error("POLICY_NOT_VALIDATED", "策略需先通过校验"))
        published = policy.model_copy(update={"status": PolicyStatus.PUBLISHED})
        try:
            saved = self._store.save(published)
        except Exception:
            return ServiceResult.failure(unexpected_error("POLICY", operation="publish_policy"))
        self._events.publish(ServiceEvent("PolicyPublished", str(saved.id)))
        return ServiceResult.success(saved)

    def lock_policy(self, version_id: str) -> ServiceResult[AnnotationPolicyDTO]:
        policy = self._store.get(version_id)
        if policy is None or policy.status != PolicyStatus.PUBLISHED:
            return ServiceResult.failure(app_error("POLICY_NOT_PUBLISHED", "仅已发布策略可锁定"))
        return ServiceResult.success(self._store.save(policy.model_copy(update={"status": PolicyStatus.LOCKED})))

    def clone_version(self, version_id: str) -> ServiceResult[AnnotationPolicyDTO]:
        policy = self._store.get(version_id)
        if policy is None:
            return ServiceResult.failure(app_error("POLICY_NOT_FOUND", "策略版本不存在"))
        data = policy.model_dump()
        data.update(id=str(uuid4()), version_number=self._store.next_version(version_id), status=PolicyStatus.DRAFT)
        return ServiceResult.success(self._store.save(AnnotationPolicyDTO.model_validate(data)))

    def diff_versions(self, left: str, right: str) -> ServiceResult[dict[str, tuple[Any, Any]]]:
        left_policy, right_policy = self._store.get(left), self._store.get(right)
        if left_policy is None or right_policy is None:
            return ServiceResult.failure(app_error("POLICY_NOT_FOUND", "策略版本不存在"))
        left_data, right_data = left_policy.model_dump(mode="json"), right_policy.model_dump(mode="json")
        keys = set(left_data) | set(right_data)
        return ServiceResult.success({key: (left_data.get(key), right_data.get(key)) for key in keys if left_data.get(key) != right_data.get(key)})

    def import_policy(self, path: str) -> ServiceResult[AnnotationPolicyDTO]:
        try:
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
            payload["status"] = PolicyStatus.DRAFT
            policy = AnnotationPolicyDTO.model_validate(payload)
            return ServiceResult.success(self._store.save(policy))
        except Exception:
            return ServiceResult.failure(app_error("POLICY_IMPORT_INVALID", "策略文件无效"))

    def export_policy(self, version_id: str, path: str) -> ServiceResult[str]:
        policy = self._store.get(version_id)
        if policy is None:
            return ServiceResult.failure(app_error("POLICY_NOT_FOUND", "策略版本不存在"))
        target = Path(path)
        temporary = target.with_name(f".{target.name}.tmp")
        try:
            temporary.write_text(policy.model_dump_json(indent=2), encoding="utf-8")
            temporary.replace(target)
            return ServiceResult.success(str(target))
        except Exception:
            temporary.unlink(missing_ok=True)
            return ServiceResult.failure(unexpected_error("POLICY", operation="export_policy"))
