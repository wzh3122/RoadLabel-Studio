from pathlib import Path

import pytest

from roadlabel.domain.dto import AnnotationPolicyDTO, DetectionClassDTO, ExportRequestDTO, ModelProfileDTO
from roadlabel.errors import AppError, ServiceResult


def test_model_profile_has_no_plaintext_secret_field():
    profile = ModelProfileDTO(base_url="https://example.test/v1", model_name="vision")
    assert "api_key" not in profile.model_dump()
    with pytest.raises(Exception):
        ModelProfileDTO(base_url="https://example.test/v1", model_name="vision", api_key="forbidden")


def test_policy_rejects_duplicate_class_ids():
    with pytest.raises(ValueError):
        AnnotationPolicyDTO(detection_classes=[
            DetectionClassDTO(class_id=0, name="crack", display_name="裂缝"),
            DetectionClassDTO(class_id=0, name="pothole", display_name="坑槽"),
        ])


def test_export_ratios_must_be_valid(tmp_path: Path):
    with pytest.raises(ValueError):
        ExportRequestDTO(target_dir=str(tmp_path / "out"), split_ratios=(0.8, 0.3, 0.0))


def test_service_result_is_mutually_exclusive():
    error = AppError(code="X", message="x")
    assert ServiceResult[int](value=1).value == 1
    assert ServiceResult[int](error=error).error == error
    with pytest.raises(ValueError):
        ServiceResult[int]()

