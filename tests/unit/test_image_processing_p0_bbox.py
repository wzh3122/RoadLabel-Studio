from __future__ import annotations

import math
import pytest

from roadlabel.image_processing.bbox import BBox, BBoxConverter, BBoxValidationStatus


def test_geometry_and_float_preserving_round_trip() -> None:
    left, right = BBox(0.5, 0.5, 10.5, 10.5), BBox(5.5, 5.5, 15.5, 15.5)
    assert left.area == 100 and left.center == (5.5, 5.5)
    assert left.iou(right) == pytest.approx(25 / 175)
    original = BBox(13.25, 20.5, 999.75, 511.125)
    restored = BBoxConverter.from_normalized_1000(BBoxConverter.to_normalized_1000(original, (1920, 1080)), (1920, 1080))
    assert restored.as_tuple() == pytest.approx(original.as_tuple(), abs=1e-9)


@pytest.mark.parametrize(
    ("values", "status"),
    [
        ((1, 1, 20, 20), BBoxValidationStatus.VALID),
        ((-1, 1, 20, 20), BBoxValidationStatus.REPAIRED),
        ((-50, 1, 20, 20), BBoxValidationStatus.REVIEW_REQUIRED),
        ((5, 5, 5, 10), BBoxValidationStatus.INVALID),
        ((math.nan, 0, 2, 2), BBoxValidationStatus.INVALID),
        ((10, 0, 2, 2), BBoxValidationStatus.REVIEW_REQUIRED),
        ((200, 200, 220, 220), BBoxValidationStatus.INVALID),
    ],
)
def test_untrusted_candidate_validation(values: tuple[float, ...], status: BBoxValidationStatus) -> None:
    assert BBox.validate_candidate(values, (100, 100)).status == status
