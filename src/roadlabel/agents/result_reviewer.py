from __future__ import annotations

import json

from roadlabel.model_api.models import VisionModelRequest
from roadlabel.model_api.response_parser import parse_model

from .contracts import ReviewCandidate, ReviewRequest
from .annotation_executor import validate_candidate_against_policy
from .prompts.review import SYSTEM_PROMPT


class ResultReviewer:
    def __init__(self, client: object) -> None:
        self._client = client

    async def review(self, req: ReviewRequest) -> ReviewCandidate:
        prompt = json.dumps({"policy": req.policy.model_dump(), "original": req.original.model_dump(), "issues": req.issues}, ensure_ascii=False)
        raw = await self._client.analyze_images(VisionModelRequest(config=req.config, request_id=req.request_id, system_prompt=SYSTEM_PROMPT, user_prompt=prompt, response_schema=ReviewCandidate.model_json_schema(), images=[req.image]))
        result = parse_model(raw.text, ReviewCandidate)[0]
        if result.corrected_candidate is not None:
            validate_candidate_against_policy(result.corrected_candidate, req.policy)
        return result
