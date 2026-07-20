from __future__ import annotations

import pytest

from roadlabel.image_processing.bbox import BBox
from roadlabel.image_processing.bbox_merger import (
    BBoxMergeConfig, BBoxMerger, BoxCandidate, MergeAction,
)
from roadlabel.image_processing.tiler import ImageTiler


def test_padded_edge_tile_clips_padding_and_applies_offset() -> None:
    tiles = ImageTiler.create_tiles((600, 400), tile_size=1024, pad_edges=True)
    tile = tiles[0]
    assert tile.padded_size == (1024, 1024)
    assert tile.valid_region == BBox(0, 0, 600, 400)
    assert ImageTiler.map_model_box(tile, BBox(900, 900, 1000, 1000)) is None
    mapped = ImageTiler.map_model_box(tile, BBox(0, 0, 500, 250))
    assert mapped == BBox(0, 0, 512, 256)


def test_tiles_cover_image_and_have_stable_unique_offsets() -> None:
    tiles = ImageTiler.create_tiles((2500, 1400), 1024, 0.15)
    assert len({(tile.x_offset, tile.y_offset) for tile in tiles}) == len(tiles)
    assert max(tile.x_offset + tile.width for tile in tiles) == 2500
    assert max(tile.y_offset + tile.height for tile in tiles) == 1400


def test_high_iou_merges_and_preserves_sources() -> None:
    left = BoxCandidate(BBox(0, 0, 100, 100), "crack", 0.8, 0.2, {"level": 2}, ("a",))
    right = BoxCandidate(BBox(5, 5, 105, 105), "crack", 0.9, 0.1, {"level": 2}, ("b",))
    result = BBoxMerger().evaluate(left, right)
    assert result and result.action is MergeAction.MERGED
    assert result.candidate and result.candidate.bbox == right.bbox
    assert result.candidate.slice_ids == ("a", "b")


def test_attribute_conflict_requires_review() -> None:
    left = BoxCandidate(BBox(0, 0, 100, 100), 0, attributes={"severity": "low"})
    right = BoxCandidate(BBox(2, 2, 102, 102), 0, attributes={"severity": "high"})
    result = BBoxMerger().evaluate(left, right)
    assert result and result.action is MergeAction.REVIEW
    assert "attribute_conflict" in result.reasons


def test_nearby_nonoverlap_is_suggestion_only() -> None:
    merger = BBoxMerger(BBoxMergeConfig(boundary_distance=5))
    result = merger.evaluate(BoxCandidate(BBox(0, 0, 10, 50), 0), BoxCandidate(BBox(13, 0, 23, 50), 0))
    assert result and result.action is MergeAction.REVIEW
