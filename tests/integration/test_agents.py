import json

import pytest

from roadlabel.agents.contracts import AnnotationCandidate, AnnotationRequest, PolicyClass, PolicyCompileRequest, PolicyDefinition, PreflightRequest, ReviewRequest
from roadlabel.agents.orchestrator import AgentOrchestrator
from roadlabel.model_api.models import ModelAPIError, ModelRawResponse, PreparedImage, RuntimeModelConfig


CFG = RuntimeModelConfig(base_url="https://mock.test/v1", api_key="fixture-secret", model_name="one-model")
POLICY = PolicyDefinition(version="v1", classes=[PolicyClass(class_id=0, name="crack", display_name="裂缝", attributes={"severity": ["low", "high"]})], image_attributes={"quality": ["good", "poor"]})
IMAGE = PreparedImage(media_type="image/png", data_url="data:image/png;base64,VEVTVA==", image_id="image-1")


class QueueClient:
    def __init__(self, *responses: str) -> None:
        self.responses = list(responses)
        self.config_ids: list[int] = []

    async def complete_text(self, req):
        self.config_ids.append(id(req.config))
        return ModelRawResponse(request_id=req.request_id, text=self.responses.pop(0), status_code=200, attempt=1)

    async def analyze_images(self, req):
        self.config_ids.append(id(req.config))
        return ModelRawResponse(request_id=req.request_id, text=self.responses.pop(0), status_code=200, attempt=1)


@pytest.mark.asyncio
async def test_annotation_accepts_known_class_and_attributes() -> None:
    body = json.dumps({"schema_version": "1.0", "image_attributes": {"quality": "good"}, "objects": [{"client_object_id": "m1", "class_id": 0, "class_name": "crack", "bbox": [100, 100, 500, 500], "bbox_format": "xyxy_normalized_1000", "attributes": {"severity": "high"}, "confidence": 0.8}], "uncertainties": []})
    client = QueueClient(body)
    result = await AgentOrchestrator(client).annotate(AnnotationRequest(config=CFG, request_id="r1", policy=POLICY, image=IMAGE))
    assert result.objects[0].class_name == "crack"
    assert client.config_ids == [id(CFG)]


@pytest.mark.asyncio
async def test_unknown_class_never_becomes_candidate() -> None:
    body = json.dumps({"schema_version": "1.0", "objects": [{"client_object_id": "m1", "class_id": 99, "class_name": "invented", "bbox": [1, 1, 2, 2], "bbox_format": "xyxy_normalized_1000"}]})
    with pytest.raises(ModelAPIError) as raised:
        await AgentOrchestrator(QueueClient(body)).annotate(AnnotationRequest(config=CFG, request_id="r1", policy=POLICY, image=IMAGE))
    assert raised.value.code == "MODEL_UNKNOWN_CLASS"


@pytest.mark.asyncio
async def test_policy_schema_failure_gets_exactly_one_repair_call() -> None:
    valid = json.dumps({"summary": "ok", "proposed_policy": POLICY.model_dump()})
    client = QueueClient('{"summary": 1}', valid)
    result = await AgentOrchestrator(client).compile_policy(PolicyCompileRequest(config=CFG, request_id="r2", current_policy=POLICY.model_dump(), road_template={}, latest_message="保持类别"))
    assert result.proposed_policy.version == "v1"
    assert len(client.config_ids) == 2


@pytest.mark.asyncio
async def test_policy_preserves_existing_mapping_and_warns_about_physical_units() -> None:
    valid = json.dumps({"summary": "ok", "proposed_policy": POLICY.model_dump()})
    request = PolicyCompileRequest(config=CFG, request_id="r2b", current_policy=POLICY.model_dump(), road_template={}, latest_message="按裂缝毫米宽度分级")
    result = await AgentOrchestrator(QueueClient(valid)).compile_policy(request)
    assert any("无法可靠观测" in warning for warning in result.warnings)


@pytest.mark.asyncio
async def test_preflight_model_cannot_override_local_hard_blocker() -> None:
    body = json.dumps({"executable": True, "recommended_mode": "whole_image", "recommended_sample_size": 5})
    result = await AgentOrchestrator(QueueClient(body)).preflight(PreflightRequest(config=CFG, request_id="r3", project_summary={}, policy=POLICY, image_statistics={}, diagnostics={"connection_ok": True, "vision_ok": False, "coordinates_ok": True}, task_parameters={"policy_status": "published"}))
    assert not result.executable
    assert "vision_capability_missing" in result.blockers


@pytest.mark.asyncio
async def test_review_correction_is_independent_and_policy_validated() -> None:
    original = AnnotationCandidate(schema_version="1.0")
    body = json.dumps({"decision": "modify", "corrected_candidate": {"schema_version": "1.0", "objects": [{"client_object_id": "x", "class_id": 99, "class_name": "invented", "bbox": [1, 1, 2, 2], "bbox_format": "xyxy_normalized_1000"}]}})
    request = ReviewRequest(config=CFG, request_id="r4", policy=POLICY, image=IMAGE, original=original, issues=["unknown"])
    with pytest.raises(ModelAPIError) as raised:
        await AgentOrchestrator(QueueClient(body)).review(request)
    assert raised.value.code == "MODEL_UNKNOWN_CLASS"
