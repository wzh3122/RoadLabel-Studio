import random
from pathlib import Path

from roadlabel.exporters.snapshot import SnapshotImage
from roadlabel.exporters.yolo_exporter import normalized_xywh


def test_random_legal_boxes_normalize_to_positive_unit_range() -> None:
    rng = random.Random(1122)
    image = SnapshotImage("i", Path("unused.png"), "unused.png", "hash", 641, 479)
    for _ in range(500):
        x1 = rng.uniform(0, image.width - 0.01)
        y1 = rng.uniform(0, image.height - 0.01)
        x2 = rng.uniform(x1 + 0.001, image.width)
        y2 = rng.uniform(y1 + 0.001, image.height)
        cx, cy, width, height = normalized_xywh(image, (x1, y1, x2, y2))
        assert 0 <= cx <= 1
        assert 0 <= cy <= 1
        assert 0 < width <= 1
        assert 0 < height <= 1
