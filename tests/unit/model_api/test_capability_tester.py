import pytest

from roadlabel.model_api.capability_tester import CapabilityTester
from roadlabel.model_api.models import ModelRawResponse, PreparedImage, RuntimeModelConfig, VisionModelRequest


class FakeClient:
    def __init__(self, text: str) -> None:
        self.text = text

    async def analyze_images(self, req):
        return ModelRawResponse(request_id=req.request_id, text=self.text, status_code=200, attempt=1)


def request() -> VisionModelRequest:
    config = RuntimeModelConfig(base_url="https://example.test/v1", api_key="diagnostic-secret", model_name="one-model")
    image = PreparedImage(media_type="image/png", data_url="data:image/png;base64,VEVTVA==", image_id="generated-fixture")
    return VisionModelRequest(config=config, request_id="cap-1", system_prompt="json", user_prompt="inspect", images=[image])


@pytest.mark.asyncio
async def test_vision_probe_checks_color_and_shape_and_redacts() -> None:
    result = await CapabilityTester(FakeClient('{"color":"red","shape":"rectangle","note":"diagnostic-secret"}')).test_vision(request(), expected_color="red", expected_shape="rectangle")
    assert result.status == "pass"
    assert "diagnostic-secret" not in result.raw_response_redacted


@pytest.mark.asyncio
async def test_coordinate_probe_calculates_threshold_status() -> None:
    result = await CapabilityTester(FakeClient('{"bbox":[100,200,700,800]}')).test_coordinates(request(), [100, 200, 700, 800])
    assert result.status == "pass"
    assert result.metrics["iou"] == 1.0
