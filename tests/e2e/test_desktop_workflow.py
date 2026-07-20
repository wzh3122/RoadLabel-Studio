from pathlib import Path

from PIL import Image

from roadlabel.workflow import WorkflowState


def test_persistent_user_workflow_from_project_to_three_format_export(tmp_path: Path):
    state = WorkflowState()
    state.create_project(str(tmp_path), "acceptance")
    source = tmp_path / "road.webp"
    Image.new("RGB", (80, 60), "gray").save(source)

    added, errors = state.import_images([str(source)])
    assert (added, errors) == (1, [])
    image = state.images[0]
    state.policy_prompt = "识别道路病害并按轻中重分级"
    state.add_annotation(image.id, 0, (5, 6, 50, 40), attributes={"grade": "medium"}, source="model")
    state.update_annotation(image.id, image.objects[0]["id"], {"attributes": {"grade": "high"}})
    assert state.undo(image.id)
    assert image.objects[0]["attributes"] == {"grade": "medium"}
    assert state.redo(image.id)
    assert image.objects[0]["attributes"] == {"grade": "high"}
    assert state.confirm([image.id]) == 1

    restored = WorkflowState.open_project(state.project_root)
    assert restored.images[0].objects[0]["attributes"] == {"grade": "high"}
    assert len(restored.review_history) == 3

    target = tmp_path / "dataset"
    report = restored.export(str(target))
    assert report.image_count == 1
    assert (target / "images/train/road.webp").is_file()
    assert (target / "labels/train/road.txt").is_file()
    assert (target / "data.yaml").is_file()
    assert (target / "Annotations/train/road.xml").is_file()
    assert (target / "metadata/image_attributes.jsonl").is_file()
    assert (target / "metadata/object_attributes.jsonl").is_file()


def test_import_reports_actionable_corrupt_image_error(tmp_path: Path):
    state = WorkflowState()
    state.create_project(str(tmp_path), "broken")
    bad = tmp_path / "bad.jpg"
    bad.write_bytes(b"not an image")

    added, errors = state.import_images([str(bad)])

    assert added == 0
    assert errors[0]["location"] == "图片导入/解码"
    assert errors[0]["reason"]
    assert errors[0]["suggestion"]


def test_bbox_is_strictly_inside_image(tmp_path: Path):
    state = WorkflowState()
    state.create_project(str(tmp_path), "bbox")
    source = tmp_path / "road.png"
    Image.new("RGB", (20, 10), "white").save(source)
    state.import_images([str(source)])

    try:
        state.add_annotation(state.images[0].id, 0, (0, 0, 21, 10))
    except ValueError as exc:
        assert "bbox" in str(exc)
    else:
        raise AssertionError("out-of-bounds bbox was accepted")
