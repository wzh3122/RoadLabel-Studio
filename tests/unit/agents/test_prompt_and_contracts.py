import pytest
from pydantic import ValidationError

from roadlabel.agents.contracts import AnnotationCandidate, PolicyClass, PolicyDefinition
from roadlabel.agents.prompts.annotation import build_annotation_prompt


def test_annotation_prompt_contains_coordinate_protocol_and_enabled_class() -> None:
    policy = PolicyDefinition(version="v1", classes=[PolicyClass(class_id=0, name="crack", display_name="裂缝")])
    prompt = build_annotation_prompt(policy)
    from roadlabel.agents.prompts.annotation import SYSTEM_PROMPT
    assert "xyxy_normalized_1000" in SYSTEM_PROMPT
    assert "0 到 1000" in SYSTEM_PROMPT
    assert '"name": "crack"' in prompt


def test_illegal_bbox_is_rejected() -> None:
    with pytest.raises(ValidationError):
        AnnotationCandidate.model_validate({"schema_version": "1.0", "objects": [{"client_object_id": "m1", "class_id": 0, "class_name": "crack", "bbox": [900, 100, 100, 200], "bbox_format": "xyxy_normalized_1000"}]})


def test_duplicate_policy_classes_are_rejected() -> None:
    with pytest.raises(ValidationError):
        PolicyDefinition(version="v1", classes=[PolicyClass(class_id=0, name="crack", display_name="裂缝"), PolicyClass(class_id=0, name="pothole", display_name="坑槽")])
