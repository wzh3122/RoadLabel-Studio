from pathlib import Path

from PIL import Image

from roadlabel.workflow import WorkflowState


def _project_with_images(tmp_path: Path) -> WorkflowState:
    state = WorkflowState()
    state.create_project(str(tmp_path), "v2")
    for index, color in enumerate(("gray", "white", "black")):
        source = tmp_path / f"road-{index}.png"
        Image.new("RGB", (2000, 1200), color).save(source)
        state.import_images([str(source)])
    return state


def test_v2_policy_json_compare_and_rollback(tmp_path: Path) -> None:
    state = _project_with_images(tmp_path)
    original = state.policy_version
    changed = [dict(item) for item in state.classes]
    changed.append({"class_id": 6, "name": "lane_arrow", "display_name": "导向箭头", "enabled": True, "attributes": []})

    new_version = state.publish_policy("新增导向箭头", changed)
    diff = state.compare_policy_versions(original, new_version)
    assert diff["added"][0]["name"] == "lane_arrow"

    exported = tmp_path / "policy.json"
    state.export_policy_json(str(exported))
    imported = state.import_policy_json(str(exported), "roundtrip")
    assert imported == new_version + 1

    rollback_version = state.rollback_policy(original)
    assert rollback_version == imported + 1
    assert all(item["name"] != "lane_arrow" for item in state.classes)


def test_v2_filters_batch_reannotate_and_quality_metrics(tmp_path: Path) -> None:
    state = _project_with_images(tmp_path)
    first, second = state.images[:2]
    state.add_annotation(first.id, 0, (10, 10, 100, 100), attributes={"grade": "high"}, source="model")
    state.add_annotation(first.id, 1, (120, 120, 180, 180), source="human")
    state.add_annotation(second.id, 1, (20, 20, 80, 80), source="model")
    first.risk_flags.append("low_confidence")
    first.image_grade = "C"
    state.task_events.extend([
        {"kind": "api_failure", "image_id": first.id},
        {"kind": "json_failure", "image_id": second.id},
        {"kind": "success", "image_id": second.id},
    ])
    state.save()

    assert state.query_images(class_ids={0}) == [first]
    assert state.query_images(image_grade="C") == [first]
    assert state.risk_review_queue() == [first]

    result = state.batch_reannotate([first.id])
    assert result == {"queued": 1, "protected_human_objects": 1}
    assert len(first.objects) == 1
    assert first.objects[0]["source"] == "human"

    quality = state.quality_summary()
    assert quality["empty_annotations"] == 1
    assert quality["api_failure_rate"] == 1 / 3
    assert quality["json_failure_rate"] == 1 / 3
    assert "人工新增率" not in quality


def test_v2_tiling_mapping_and_export_zip_preview(tmp_path: Path) -> None:
    state = _project_with_images(tmp_path)
    image = state.images[0]
    plan = state.tile_plan([image.id], tile_size=1024, overlap=0.25)
    assert plan["request_count"] > 1

    mapped = state.map_tile_bbox(image.id, "r0_c0", (100, 100, 300, 300), tile_size=1024, overlap=0.25)
    assert mapped == (102.4, 102.4, 307.2, 307.2)

    state.add_annotation(image.id, 0, (10, 10, 100, 100), source="model")
    state.confirm([image.id])
    target = tmp_path / "dataset"
    report = state.export(str(target), {"yolo", "voc", "jsonl", "preview"}, create_zip=True)

    assert report.image_count == 1
    assert (target / "previews/train/road-0.png").is_file()
    assert target.with_suffix(".zip").is_file()
