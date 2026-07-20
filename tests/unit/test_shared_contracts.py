from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from roadlabel import AnnotationObjectDTO, AppError, ModelProfileDTO, ServiceResult


def test_shared_model_profile_forbids_plaintext_api_key() -> None:
    with pytest.raises(ValidationError):
        ModelProfileDTO.model_validate(
            {
                "id": "profile-1",
                "base_url": "https://models.example.invalid/v1",
                "model_name": "vision-model",
                "api_key": "non-secret-test-placeholder",
            }
        )


def test_shared_model_profile_serialization_contains_no_secret_field() -> None:
    profile = ModelProfileDTO(
        id="profile-1",
        base_url="https://models.example.invalid/v1",
        model_name="vision-model",
        custom_headers_redacted={"Authorization": "***"},
        credential_ref="credential/profile-1",
    )

    serialized = json.dumps(profile.model_dump(mode="json"))

    assert "api_key" not in serialized.lower()
    assert "credential/profile-1" in serialized


def test_shared_service_result_requires_exactly_one_outcome() -> None:
    success = ServiceResult[str](value="ok")
    failure = ServiceResult[str](
        error=AppError(code="PROJECT_NOT_FOUND", message="项目不存在")
    )

    assert success.is_success
    assert not failure.is_success
    with pytest.raises(ValidationError):
        ServiceResult[str]()
    with pytest.raises(ValidationError):
        ServiceResult[str](
            value="unexpected",
            error=AppError(code="INVALID", message="无效结果"),
        )


def test_shared_bbox_requires_positive_area_and_origin() -> None:
    valid = AnnotationObjectDTO(
        id="annotation-1",
        class_ref_id="class-1",
        class_id_snapshot=0,
        class_name_snapshot="crack",
        bbox_xyxy=(1.0, 2.0, 10.0, 20.0),
        source="human",
    )
    assert valid.bbox_xyxy == (1.0, 2.0, 10.0, 20.0)

    with pytest.raises(ValidationError):
        AnnotationObjectDTO(
            id="annotation-2",
            class_ref_id="class-1",
            class_id_snapshot=0,
            class_name_snapshot="crack",
            bbox_xyxy=(10.0, 2.0, 1.0, 20.0),
            source="model",
        )
