from __future__ import annotations

import json

from roadlabel.model_api.models import TextModelRequest
from roadlabel.model_api.response_parser import parse_model

from .contracts import PreflightRequest, PreflightResult
from .prompts.diagnostics import SYSTEM_PROMPT


class PreflightAgent:
    def __init__(self, client: object) -> None:
        self._client = client

    async def run(self, req: PreflightRequest) -> PreflightResult:
        hard_blockers = []
        if not req.diagnostics.get("connection_ok", False): hard_blockers.append("model_connection_unavailable")
        if not req.diagnostics.get("vision_ok", False): hard_blockers.append("vision_capability_missing")
        if not req.diagnostics.get("coordinates_ok", False): hard_blockers.append("coordinate_capability_missing")
        if req.task_parameters.get("policy_status") != "published": hard_blockers.append("policy_not_published")
        prompt = json.dumps({"project": req.project_summary, "policy": req.policy.model_dump(), "images": req.image_statistics, "diagnostics": req.diagnostics, "task": req.task_parameters, "hard_blockers": hard_blockers}, ensure_ascii=False)
        raw = await self._client.complete_text(TextModelRequest(config=req.config, request_id=req.request_id, system_prompt=SYSTEM_PROMPT, user_prompt=prompt, response_schema=PreflightResult.model_json_schema()))
        result = parse_model(raw.text, PreflightResult)[0]
        if hard_blockers:
            result.executable = False
            result.blockers = list(dict.fromkeys(hard_blockers + result.blockers))
        return result
