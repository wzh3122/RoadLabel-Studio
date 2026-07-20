"""Stable public contracts for RoadLabel Studio modules."""

from roadlabel.dto import (
    AnnotationObjectDTO,
    AnnotationPolicyDTO,
    AttributeDefinitionDTO,
    DetectionClassDTO,
    ExportReportDTO,
    ExportRequestDTO,
    ImageAnnotationDTO,
    ImageAssetDTO,
    ModelProfileDTO,
    ModelRequestDTO,
    ModelResponseDTO,
    ProjectDTO,
    ReviewRecordDTO,
    TaskDTO,
    TaskItemDTO,
)
from roadlabel.errors import AppError, Page, ServiceResult
from roadlabel.events import DomainEvent

__all__ = [
    "AnnotationObjectDTO",
    "AnnotationPolicyDTO",
    "AppError",
    "AttributeDefinitionDTO",
    "DetectionClassDTO",
    "DomainEvent",
    "ExportReportDTO",
    "ExportRequestDTO",
    "ImageAnnotationDTO",
    "ImageAssetDTO",
    "ModelProfileDTO",
    "ModelRequestDTO",
    "ModelResponseDTO",
    "Page",
    "ProjectDTO",
    "ReviewRecordDTO",
    "ServiceResult",
    "TaskDTO",
    "TaskItemDTO",
]

__version__ = "0.1.0"
