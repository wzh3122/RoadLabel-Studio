from pathlib import Path

import pytest

from roadlabel.exporters.snapshot import SnapshotImage, SnapshotObject
from roadlabel.exporters.splitter import DatasetSplitter, SplitError


def image(index: int, group: str) -> SnapshotImage:
    return SnapshotImage(
        f"i{index}",
        Path(f"{index}.png"),
        f"{index}.png",
        str(index),
        10,
        10,
        objects=(SnapshotObject(f"o{index}", index % 2, (1, 1, 3, 3)),),
        custom_group=group,
    )


def test_split_is_reproducible_and_groups_never_leak() -> None:
    images = [image(0, "a"), image(1, "a"), image(2, "b"), image(3, "c"), image(4, "d")]
    ratios = {"train": 0.6, "val": 0.2, "test": 0.2}
    splitter = DatasetSplitter()

    first = splitter.split(images, ratios, 73, "custom_group")
    second = splitter.split(list(reversed(images)), ratios, 73, "custom_group")

    assert first == second
    assert first["i0"].split == first["i1"].split
    assert {assignment.split for assignment in first.values()} == {"train", "val", "test"}


def test_split_blocks_when_groups_cannot_fill_requested_splits() -> None:
    images = [image(0, "same"), image(1, "same")]
    with pytest.raises(SplitError, match="too few independent groups"):
        DatasetSplitter().split(images, {"train": 0.8, "val": 0.1, "test": 0.1}, 1, "custom_group")
