from __future__ import annotations

import json
from pathlib import Path
import xml.etree.ElementTree as ET

from PIL import Image
import pytest

from roadlabel.exporters.coordinator import ExportCoordinator, ExportValidationError
from roadlabel.exporters.preview_exporter import ExportCancelled
from roadlabel.exporters.snapshot import ExportSnapshot, SnapshotClass, SnapshotImage, SnapshotObject
from roadlabel.exporters.yolo_exporter import YoloExporter


def build_snapshot(tmp_path: Path) -> ExportSnapshot:
    sources = tmp_path / "sources"
    paths = [sources / "a" / "same.png", sources / "b" / "same.png", sources / "路面.png", sources / "empty.png", sources / "tiny.png"]
    sizes = [(100, 80), (80, 60), (64, 64), (40, 40), (2, 2)]
    for index, (path, size) in enumerate(zip(paths, sizes, strict=True)):
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", size, (20 * index, 30, 40)).save(path)
    return ExportSnapshot(
        "Golden export",
        "policy-v7",
        (SnapshotClass(2, "crack"), SnapshotClass(9, "pothole"), SnapshotClass(12, "sign&mark")),
        (
            SnapshotImage("i0", paths[0], "a/same.png", "h0", 100, 80, objects=(SnapshotObject("o0", 2, (-5, 2, 50.2, 40.7), {"severity": "minor"}, "model", "low"),)),
            SnapshotImage("i1", paths[1], "b/same.png", "h1", 80, 60, objects=(SnapshotObject("o1", 9, (10, 10, 30, 35), {"severity": "major"}, "human", "low"),)),
            SnapshotImage("i2", paths[2], "路面.png", "h2", 64, 64, objects=(SnapshotObject("o2", 2, (0, 0, 64, 64), {"severity": "minor"}, "human", "low"),)),
            SnapshotImage("i3", paths[3], str(paths[3].resolve()), "h3", 40, 40),
            SnapshotImage("i4", paths[4], "tiny.png", "h4", 2, 2, objects=(SnapshotObject("o4", 12, (0.1, 0.2, 1.8, 1.9), source="human", risk_level="low"),)),
        ),
        policy={
            "name": "policy",
            "api_key": "SENSITIVE_MARKER",
            "base_url": "https://example.test/v1?signature=SENSITIVE_QUERY_MARKER",
            "note": "ordinary metadata",
        },
    )


def request(target: Path, **overrides: object) -> dict[str, object]:
    value: dict[str, object] = {
        "target_dir": target,
        "formats": ["yolo", "voc", "jsonl", "preview"],
        "split_ratios": {"train": 0.6, "val": 0.2, "test": 0.2},
        "seed": 991,
        "stratify_by": "class",
        "group_key": "none",
        "class_mode": "base",
        "include_statuses": ["confirmed"],
        "empty_image_policy": "include",
        "copy_mode": "copy",
        "create_zip": True,
    }
    value.update(overrides)
    return value


def test_golden_export_yolo_voc_jsonl_preview_and_zip(tmp_path: Path) -> None:
    snapshot = build_snapshot(tmp_path)
    target = tmp_path / "dataset"
    report = ExportCoordinator().export(snapshot, request(target), app_version="test")

    assert Path(report.target_dir) == target.resolve()
    assert target.with_suffix(".zip").is_file()
    assert len(list(target.glob("images/**/*.png"))) == 5
    assert len(list(target.glob("labels/**/*.txt"))) == 5
    assert len(list(target.glob("Annotations/**/*.xml"))) == 5
    assert len(list(target.glob("previews/**/*.png"))) == 5
    assert all(ET.parse(path).getroot().tag == "annotation" for path in target.glob("Annotations/**/*.xml"))

    mapping = json.loads((target / "metadata" / "class_mapping.json").read_text(encoding="utf-8"))
    assert [(item["project_class_id"], item["export_class_id"]) for item in mapping["classes"]] == [(2, 0), (9, 1), (12, 2)]
    image_rows = [json.loads(line) for line in (target / "metadata" / "image_attributes.jsonl").read_text(encoding="utf-8").splitlines()]
    row_i0 = next(row for row in image_rows if row["original_relative_path"] == "a/same.png")
    label = (target / row_i0["image_path"].replace("images/", "labels/")).with_suffix(".txt")
    assert label.read_text(encoding="utf-8").strip() == "0 0.251000 0.266875 0.502000 0.483750"
    assert next(row for row in image_rows if row["image_path"].endswith("empty.png"))["original_relative_path"] == "empty.png"

    text_files = {".json", ".jsonl", ".md", ".yaml", ".txt", ".xml"}
    all_text = "\n".join(path.read_text(encoding="utf-8", errors="ignore") for path in target.rglob("*") if path.is_file() and path.suffix.lower() in text_files)
    assert "SENSITIVE_MARKER" not in all_text
    assert "SENSITIVE_QUERY_MARKER" not in all_text
    assert str(tmp_path.resolve()) not in all_text
    assert json.loads((target / "export_report.json").read_text(encoding="utf-8"))["validation"] == {"voc": "passed", "yolo": "passed"}


def test_same_snapshot_and_seed_produce_identical_splits(tmp_path: Path) -> None:
    snapshot = build_snapshot(tmp_path)
    first, second = tmp_path / "first", tmp_path / "second"
    options = request(first, formats=["jsonl"], create_zip=False)
    ExportCoordinator().export(snapshot, options)
    options["target_dir"] = second
    ExportCoordinator().export(snapshot, options)
    assert (first / "metadata" / "splits.json").read_bytes() == (second / "metadata" / "splits.json").read_bytes()


def test_validation_failure_writes_diagnostics_and_publishes_nothing(tmp_path: Path) -> None:
    snapshot = build_snapshot(tmp_path)
    snapshot.images[0].source_path.unlink()
    target = tmp_path / "broken"
    with pytest.raises(ExportValidationError) as caught:
        ExportCoordinator().export(snapshot, request(target, formats=["yolo"], create_zip=False))
    assert any(issue.code == "IMAGE_MISSING" for issue in caught.value.issues)
    assert not target.exists()
    assert (tmp_path / ".broken.export-failed.json").is_file()
    assert not list(tmp_path.glob(".roadlabel-export-*.tmp"))


def test_cancel_and_write_failure_leave_no_partial_target(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    snapshot = build_snapshot(tmp_path)
    cancelled_target = tmp_path / "cancelled"
    with pytest.raises(ExportCancelled):
        ExportCoordinator().export(snapshot, request(cancelled_target, create_zip=False), is_cancelled=lambda: True)
    assert not cancelled_target.exists()

    failed_target = tmp_path / "write-failed"
    def fail_write(*args: object, **kwargs: object) -> None:
        raise OSError("simulated disk write failure")
    monkeypatch.setattr(YoloExporter, "export", fail_write)
    with pytest.raises(OSError, match="simulated"):
        ExportCoordinator().export(snapshot, request(failed_target, formats=["yolo"], create_zip=False))
    assert not failed_target.exists()
    assert (tmp_path / ".write-failed.export-failed.json").is_file()
    assert not list(tmp_path.glob(".roadlabel-export-*.tmp"))


def test_explicit_overwrite_moves_old_dataset_to_recoverable_backup(tmp_path: Path) -> None:
    snapshot = build_snapshot(tmp_path)
    target = tmp_path / "dataset"
    target.mkdir()
    (target / "old.txt").write_text("old", encoding="utf-8")
    ExportCoordinator().export(snapshot, request(target, formats=["jsonl"], create_zip=False, conflict_policy="overwrite"))
    backups = list(tmp_path.glob("dataset.backup-*"))
    assert len(backups) == 1
    assert (backups[0] / "old.txt").read_text(encoding="utf-8") == "old"
    assert not (target / "old.txt").exists()
