import pytest

from roadlabel.image_processing.bbox import BBox


def test_normalized_conversion_and_yolo_roundtrip():
    box = BBox.from_normalized_1000((100, 200, 900, 800), 2000, 1000)
    assert box == BBox(200, 200, 1800, 800)
    assert box.to_yolo(2000, 1000) == pytest.approx((0.5, 0.5, 0.8, 0.6))


def test_iou_and_invalid_values():
    assert BBox(0, 0, 10, 10).iou(BBox(5, 5, 15, 15)) == pytest.approx(25 / 175)
    with pytest.raises(ValueError):
        BBox(float("nan"), 0, 1, 1)
    with pytest.raises(ValueError):
        BBox(1, 0, 1, 2)

