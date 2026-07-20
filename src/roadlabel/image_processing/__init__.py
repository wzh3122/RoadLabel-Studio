"""Deterministic image and bounding-box processing for RoadLabel Studio."""

from .bbox import BBox, BBoxConverter, BBoxValidation, BBoxValidationStatus
from .errors import ImageProcessingError

__all__ = ["BBox", "BBoxConverter", "BBoxValidation", "BBoxValidationStatus", "ImageProcessingError"]
