from __future__ import annotations

from roadlabel.model_api.models import VisionModelRequest
from roadlabel.model_api.response_parser import parse_model

from .contracts import AnnotationCandidate, AnnotationRequest, PolicyDefinition
from .prompts.annotation import SYSTEM_PROMPT, build_annotation_prompt


class AnnotationExecutor:
    def __init__(self, client: object) -> None:
        self._client = client

    async def execute(self, req: AnnotationRequest) -> AnnotationCandidate:
        raw = await self._client.analyze_images(VisionModelRequest(config=req.config, request_id=req.request_id, system_prompt=SYSTEM_PROMPT, user_prompt=build_annotation_prompt(req.policy), response_schema=AnnotationCandidate.model_json_schema(), images=[req.image]))
        candidate, _ = parse_model(raw.text, AnnotationCandidate)
        validate_candidate_against_policy(candidate, req.policy)
        return candidate


def validate_candidate_against_policy(candidate: AnnotationCandidate, policy: PolicyDefinition) -> None:
    """Reject invented classes and values before a candidate crosses the boundary."""

    allowed = {item.class_id: item for item in policy.classes if item.enabled}
    for item in candidate.objects:
        policy_class = allowed.get(item.class_id)
        if policy_class is None or policy_class.name != item.class_name:
            from roadlabel.model_api.models import ModelAPIError
            raise ModelAPIError("MODEL_UNKNOWN_CLASS", "模型返回未知或不匹配的类别", detail=f"class_id={item.class_id}, class_name={item.class_name}", recoverable=True, suggested_action="进入人工复核")
        for key, value in item.attributes.items():
            if key not in policy_class.attributes or value not in policy_class.attributes[key]:
                from roadlabel.model_api.models import ModelAPIError
                raise ModelAPIError("MODEL_ATTRIBUTE_INVALID", "模型返回不适用的属性值", detail=f"attribute={key}", recoverable=True, suggested_action="进入人工复核")
    for key, value in candidate.image_attributes.items():
        allowed_values = policy.image_attributes.get(key)
        values = value if isinstance(value, list) else [value]
        if allowed_values is None or any(item not in allowed_values for item in values):
            from roadlabel.model_api.models import ModelAPIError
            raise ModelAPIError("MODEL_ATTRIBUTE_INVALID", "模型返回无效整图属性", detail=f"attribute={key}", recoverable=True, suggested_action="进入人工复核")
