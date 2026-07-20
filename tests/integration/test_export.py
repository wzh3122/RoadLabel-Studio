import json
import xml.etree.ElementTree as ET
from pathlib import Path

from PIL import Image

from roadlabel.domain.dto import AnnotationObjectDTO, DetectionClassDTO, ExportRequestDTO, ReviewStatus
from roadlabel.exporters import ExportCoordinator, ExportImage, ExportSnapshot


def make_snapshot(tmp_path: Path) -> ExportSnapshot:
    image_path = tmp_path / "道路 & 1.png"
    Image.new("RGB", (100, 50), "gray").save(image_path)
    obj = AnnotationObjectDTO(
        class_ref_id="class-db-id", class_id_snapshot=7, class_name_snapshot="crack",
        bbox_xyxy=(10.2, 5.1, 90.8, 45.9), attributes={"visual_severity": "moderate"},
        review_status=ReviewStatus.CONFIRMED,
    )
    return ExportSnapshot(
        project_name="测试项目", policy_version="v1",
        classes=(DetectionClassDTO(class_id=7, name="crack", display_name="裂缝 & 病害"),),
        images=(ExportImage(
            id="image-1", source_path=str(image_path), export_name="road_1.png", width=100, height=50,
            sha256="abc", review_status="confirmed", objects=(obj,),
        ),),
    )


def test_atomic_export_and_readback(tmp_path):
    snapshot = make_snapshot(tmp_path)
    target = tmp_path / "dataset"
    report = ExportCoordinator().export(snapshot, ExportRequestDTO(
        target_dir=str(target), split_ratios=(1.0, 0.0, 0.0)
    ))
    assert report.image_count == 1 and report.object_count == 1
    label = (target / "labels/train/road_1.txt").read_text().split()
    assert label[0] == "0" and all(0 <= float(v) <= 1 for v in label[1:])
    root = ET.parse(target / "annotations/train/road_1.xml").getroot()
    assert root.findtext("object/name") == "crack"
    mapping = json.loads((target / "metadata/class_mapping.json").read_text(encoding="utf-8"))
    assert mapping["classes"][0]["project_class_id"] == 7
    assert mapping["classes"][0]["export_class_id"] == 0
    all_text = "\n".join(p.read_text(encoding="utf-8", errors="ignore") for p in target.rglob("*") if p.is_file() and p.suffix != ".png")
    assert str(tmp_path) not in all_text
    assert "api_key" not in all_text.lower()


def test_export_failure_does_not_publish_partial_target(tmp_path):
    snapshot = make_snapshot(tmp_path)
    missing = snapshot.model_copy(update={"images": (snapshot.images[0].model_copy(update={"source_path": str(tmp_path / "missing.png")}),)})
    target = tmp_path / "bad-dataset"
    try:
        ExportCoordinator().export(missing, ExportRequestDTO(target_dir=str(target), split_ratios=(1.0, 0.0, 0.0)))
    except ValueError:
        pass
    assert not target.exists()
