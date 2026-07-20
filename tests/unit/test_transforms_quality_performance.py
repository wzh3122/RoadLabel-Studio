from __future__ import annotations

from time import perf_counter

import pytest
from PIL import Image

from roadlabel.image_processing.bbox import BBox
from roadlabel.image_processing.quality_probe import ImageQualityProbe
from roadlabel.image_processing.transforms import ImageTransform
from roadlabel.ui.annotation_editor.canvas import PYSIDE6_AVAILABLE, AnnotationEditorWidget
from roadlabel.ui.annotation_editor.document import AnnotationBox, EditableAnnotationDocument


def test_zoom_around_pointer_preserves_image_coordinate_at_high_dpi_scale() -> None:
    transform = ImageTransform(scale=1.5, offset_x=20, offset_y=-10)
    pointer = (640.25, 360.75)
    before = transform.view_to_image(pointer)
    zoomed = transform.zoom_about(pointer, 2.0)
    assert zoomed.scale == 3.0
    assert zoomed.view_to_image(pointer) == pytest.approx(before)
    assert zoomed.bbox_image_to_view(BBox(1, 2, 3, 4)).as_tuple() == pytest.approx((zoomed.offset_x + 3, zoomed.offset_y + 6, zoomed.offset_x + 9, zoomed.offset_y + 12))


def test_quality_probe_reports_deterministic_dark_low_contrast_signals() -> None:
    report = ImageQualityProbe().probe(Image.new("RGB", (100, 50), (2, 2, 2)))
    assert report.width == 100 and report.height == 50
    assert "underexposed" in report.warnings
    assert "low_contrast" in report.warnings


def test_thousand_boxes_document_snapshot_baseline() -> None:
    boxes = [AnnotationBox(str(index), BBox(index % 100, index // 100, index % 100 + 1, index // 100 + 1), "crack") for index in range(1000)]
    started = perf_counter()
    snapshot = EditableAnnotationDocument((200, 200), boxes=boxes).serializable_snapshot()
    elapsed = perf_counter() - started
    assert len(snapshot["boxes"]) == 1000
    assert elapsed < 1.0


def test_qt_widget_has_clear_missing_dependency_failure() -> None:
    if PYSIDE6_AVAILABLE:
        pytest.skip("requires a QApplication in Qt-enabled integration environment")
    with pytest.raises(RuntimeError, match="PySide6"):
        AnnotationEditorWidget()
