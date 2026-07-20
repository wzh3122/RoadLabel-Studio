from __future__ import annotations

import json

from roadlabel.model_api.models import ModelAPIError, TextModelRequest
from roadlabel.model_api.response_parser import parse_model

from .contracts import PolicyCompileRequest, PolicyProposal
from .prompts.policy import SYSTEM_PROMPT


class PolicyAgent:
    def __init__(self, client: object) -> None:
        self._client = client

    async def compile(self, req: PolicyCompileRequest) -> PolicyProposal:
        prompt = json.dumps({"conversation": req.conversation, "current_policy": req.current_policy, "road_template": req.road_template, "latest_message": req.latest_message}, ensure_ascii=False)
        model_req = TextModelRequest(config=req.config, request_id=req.request_id, system_prompt=SYSTEM_PROMPT, user_prompt=prompt, response_schema=PolicyProposal.model_json_schema())
        raw = await self._client.complete_text(model_req)
        try:
            proposal, _ = parse_model(raw.text, PolicyProposal)
            _validate_transition(req, proposal)
            _append_observability_warning(req, proposal)
            return proposal
        except ModelAPIError as first_error:
            repair = TextModelRequest(config=req.config, request_id=req.request_id, system_prompt=SYSTEM_PROMPT, user_prompt=prompt + "\n上次输出校验失败，仅修复结构：" + first_error.detail, response_schema=PolicyProposal.model_json_schema())
            repaired = await self._client.complete_text(repair)
            proposal = parse_model(repaired.text, PolicyProposal)[0]
            _validate_transition(req, proposal)
            _append_observability_warning(req, proposal)
            return proposal


def _validate_transition(req: PolicyCompileRequest, proposal: PolicyProposal) -> None:
    """Enforce stable class mappings independently of the model."""

    current_items = req.current_policy.get("classes", req.current_policy.get("detection_classes", []))
    current = {str(item["name"]): int(item["class_id"]) for item in current_items if "name" in item and "class_id" in item}
    proposed = {item.name: item.class_id for item in proposal.proposed_policy.classes}
    changed = [name for name, class_id in current.items() if name in proposed and proposed[name] != class_id]
    if changed:
        raise ModelAPIError("POLICY_CLASS_MAPPING_CHANGED", "策略候选改变了已有类别映射", detail=",".join(sorted(changed)), recoverable=True, suggested_action="保留已有 class_id")
    occupied = set(current.values())
    for item in proposal.proposed_policy.classes:
        if item.name in current:
            continue
        expected = 0
        while expected in occupied:
            expected += 1
        if item.class_id != expected:
            raise ModelAPIError("POLICY_CLASS_ID_INVALID", "新增类别未使用最小可用 class_id", detail=f"class={item.name}, expected={expected}", recoverable=True, suggested_action="修正新增类别编号")
        occupied.add(item.class_id)


def _append_observability_warning(req: PolicyCompileRequest, proposal: PolicyProposal) -> None:
    physical_terms = ("毫米", "厘米", "真实深度", "实际深度", "mm", "cm")
    if any(term.casefold() in req.latest_message.casefold() for term in physical_terms):
        warning = "普通图像无标尺时无法可靠观测真实物理尺寸，建议改用视觉等级"
        if warning not in proposal.warnings:
            proposal.warnings.append(warning)
