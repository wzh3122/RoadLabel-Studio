import pytest

from roadlabel.model_api.capability_tester import bbox_metrics, coordinate_status


def test_bbox_metrics_for_exact_box() -> None:
    metrics = bbox_metrics([100, 200, 700, 800], [100, 200, 700, 800])
    assert metrics == {"iou": 1.0, "center_offset": 0.0, "boundary_error": 0.0}


@pytest.mark.parametrize(("iou", "status"), [(0.75, "pass"), (0.5, "warning"), (0.49, "failed")])
def test_coordinate_thresholds(iou: float, status: str) -> None:
    assert coordinate_status(iou) == status
