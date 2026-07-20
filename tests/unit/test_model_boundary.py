import pytest
from pydantic import SecretStr

from roadlabel.domain.dto import AnnotationPolicyDTO, DetectionClassDTO
from roadlabel.model_api.redaction import redact_text, redact_url
from roadlabel.model_api.response_parser import parse_annotation
from roadlabel.model_api.unified_client import RuntimeModelConfig


POLICY = AnnotationPolicyDTO(detection_classes=[DetectionClassDTO(class_id=0, name="crack", display_name="裂缝")])


def test_runtime_config_repr_masks_key():
    config = RuntimeModelConfig(base_url="https://example.test/v1", api_key=SecretStr("synthetic-secret-value"), model_name="v")
    assert "synthetic-secret-value" not in repr(config)
    assert "synthetic-secret-value" not in str(config.model_dump())


def test_redacts_headers_query_and_image_data():
    text = "Authorization: Bearer-token api_key=synthetic-secret data:image/png;base64,AAAA"
    safe = redact_text(text, ("synthetic-secret",))
    assert "synthetic-secret" not in safe
    assert "AAAA" not in safe
    url = redact_url("https://example.test/v1?api_key=synthetic-secret&mode=x")
    assert "synthetic-secret" not in url and "mode=x" in url


def test_parser_accepts_fenced_json_and_rejects_unknown_class():
    body = '''```json
    {"schema_version":"1.0","image_attributes":{},"objects":[{"client_object_id":"m1","class_id":0,"class_name":"crack","bbox":[1,2,100,200],"bbox_format":"xyxy_normalized_1000"}],"uncertainties":[]}
    ```'''
    assert parse_annotation(body, POLICY).objects[0].class_name == "crack"
    with pytest.raises(ValueError):
        parse_annotation(body.replace('"class_id":0', '"class_id":9'), POLICY)


def test_parser_rejects_multiple_objects_and_invalid_bbox():
    with pytest.raises(ValueError):
        parse_annotation('```json\n{}\n``` and ```json\n{}\n```', POLICY)
    bad = '{"schema_version":"1.0","image_attributes":{},"objects":[{"client_object_id":"m1","class_id":0,"class_name":"crack","bbox":[100,2,1,200],"bbox_format":"xyxy_normalized_1000"}]}'
    with pytest.raises(ValueError):
        parse_annotation(bad, POLICY)

