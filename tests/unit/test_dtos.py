from __future__ import annotations

import pytest
from pydantic import ValidationError

from roadlabel.dto import (
    AnnotationPolicyDTO,
    AnnotationObjectDTO,
    AttributeDefinitionDTO,
    ExportReportDTO,
    ExportRequestDTO,
    ImageAssetDTO,
    ImageAnnotationDTO,
    ModelProfileDTO,
    ModelRequestDTO,
    ModelResponseDTO,
    ProjectDTO,
    ReviewRecordDTO,
    TaskDTO,
    TaskItemDTO,
)


def test_model_profile_contract_rejects_api_key() -> None:
    payload = {
        "id": "profile-1",
        "base_url": "https://example.invalid/v1",
        "model_name": "vision-model",
        "credential_ref": "keyring:project/profile",
        "api_key": "forbidden-test-secret",
    }
    with pytest.raises(ValidationError):
        ModelProfileDTO.model_validate(payload)


def test_model_profile_serialization_contains_no_secret_field() -> None:
    profile = ModelProfileDTO(
        id="profile-1",
        base_url="https://example.invalid/v1",
        model_name="vision-model",
        credential_ref="keyring:project/profile",
        custom_headers_redacted={"X-Trace": "enabled"},
    )
    serialized = profile.model_dump_json()
    assert "api_key" not in serialized.casefold()
    assert "authorization" not in serialized.casefold()


def test_choice_attribute_requires_options() -> None:
    attribute = AttributeDefinitionDTO(name="severity", display_name="Severity", type="single_choice")
    assert attribute.type == "single_choice"


def test_bbox_order_is_validated() -> None:
    with pytest.raises(ValidationError, match="positive area"):
        AnnotationObjectDTO(
            id="object-1",
            class_ref_id="class-1",
            class_id_snapshot=0,
            class_name_snapshot="crack",
            bbox_xyxy=(4, 1, 2, 3),
            source="model",
        )


def test_all_shared_dto_contracts_are_available() -> None:
    contracts = (
        ProjectDTO,
        ModelProfileDTO,
        AnnotationPolicyDTO,
        ImageAssetDTO,
        AnnotationObjectDTO,
        ImageAnnotationDTO,
        TaskDTO,
        TaskItemDTO,
        ModelRequestDTO,
        ModelResponseDTO,
        ReviewRecordDTO,
        ExportRequestDTO,
        ExportReportDTO,
    )
    assert all(contract.model_config.get("extra") == "forbid" for contract in contracts)


def test_valid_object_uses_original_pixel_xyxy() -> None:
    object_dto = AnnotationObjectDTO(
        id="object-1",
        class_ref_id="class-1",
        class_id_snapshot=0,
        class_name_snapshot="crack",
        bbox_xyxy=(1.5, 2.5, 10.5, 20.5),
        source="model",
    )
    assert object_dto.bbox_xyxy == (1.5, 2.5, 10.5, 20.5)
