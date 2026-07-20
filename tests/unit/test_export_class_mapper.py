from pathlib import Path

import pytest

from roadlabel.exporters.class_mapper import ClassMappingError, ExportClassMapper
from roadlabel.exporters.snapshot import ExportSnapshot, SnapshotClass, SnapshotImage, SnapshotObject


def make_snapshot(*objects: SnapshotObject) -> ExportSnapshot:
    return ExportSnapshot(
        "project",
        "v1",
        (SnapshotClass(2, "crack"), SnapshotClass(9, "pothole")),
        (SnapshotImage("i1", Path("unused.png"), "unused.png", "hash", 100, 50, objects=objects),),
    )


def test_base_mapping_remaps_sparse_ids_contiguously() -> None:
    snapshot = make_snapshot(
        SnapshotObject("a", 9, (1, 1, 5, 5)),
        SnapshotObject("b", 2, (1, 1, 5, 5)),
    )
    mapper = ExportClassMapper()
    classes = mapper.build(snapshot)

    assert [(item.project_class_id, item.export_class_id) for item in classes] == [(2, 0), (9, 1)]
    assert mapper.resolve(snapshot.images[0].objects[0]).export_class_id == 1


def test_expanded_mapping_is_stable_and_blocks_missing_value() -> None:
    valid = make_snapshot(
        SnapshotObject("a", 2, (1, 1, 5, 5), {"severity": "minor"}),
        SnapshotObject("b", 2, (2, 2, 6, 6), {"severity": "major"}),
    )
    mapper = ExportClassMapper("expanded_attribute", "severity")
    assert [item.name for item in mapper.build(valid)] == ["crack__major", "crack__minor"]

    missing = make_snapshot(SnapshotObject("c", 2, (1, 1, 5, 5)))
    with pytest.raises(ClassMappingError, match="missing expanded attribute"):
        ExportClassMapper("expanded_attribute", "severity").build(missing)


def test_expanded_mapping_rejects_non_ascii_only_value() -> None:
    snapshot = make_snapshot(SnapshotObject("a", 2, (1, 1, 5, 5), {"severity": "严重"}))
    with pytest.raises(ClassMappingError, match="ASCII-safe"):
        ExportClassMapper("expanded_attribute", "severity").build(snapshot)
