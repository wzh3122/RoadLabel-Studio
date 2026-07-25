from __future__ import annotations

import csv
import json
from pathlib import Path

from PIL import Image

from roadlabel.ui.workflow_pages import QualityPage
from roadlabel.workflow import WorkflowState


def _state(tmp_path: Path) -> WorkflowState:
    state = WorkflowState()
    state.create_project(str(tmp_path), "qa")
    source = tmp_path / "road.png"
    Image.new("RGB", (200, 120), "gray").save(source)
    state.import_images([str(source)])
    return state


def test_quality_issue_queue_detects_actionable_review_items(tmp_path: Path) -> None:
    state = _state(tmp_path)
    image = state.images[0]
    first = state.add_annotation(image.id, 0, (10, 10, 80, 80), attributes={}, source="model")
    second = state.add_annotation(image.id, 0, (11, 11, 79, 79), attributes={}, source="model")
    first["risk_level"] = "high"
    first["confidence"] = 0.3
    second["id"] = "overlap-target"
    image.risk_flags.append("json_repaired")
    state.save()

    qa = state.qa_summary(require_image_grade=True, require_object_grade=True)
    codes = {issue["code"] for issue in qa["issues"]}

    assert qa["issue_count"] >= 6
    assert qa["blocking_count"] == 0
    assert {"pending_review", "model_risk_flag", "high_risk_object", "low_confidence", "duplicate_overlap", "missing_image_grade", "missing_object_grade"} <= codes


def test_quality_issue_queue_exports_json_and_csv(tmp_path: Path) -> None:
    state = _state(tmp_path)
    image = state.images[0]
    obj = state.add_annotation(image.id, 0, (10, 10, 80, 80), source="model")
    obj["class_id"] = 42
    obj["class_name"] = "retired_class"
    state.save()
    target = tmp_path / "qa-report"

    paths = state.export_qa_report(str(target))

    payload = json.loads(Path(paths["json"]).read_text(encoding="utf-8"))
    assert payload["blocking_count"] == 1
    assert any(issue["code"] == "unknown_class" for issue in payload["issues"])

    with Path(paths["csv"]).open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert rows
    assert rows[0]["file_name"] == "road.png"


def test_quality_page_renders_issue_table(qtbot, tmp_path: Path) -> None:
    state = _state(tmp_path)
    page = QualityPage(state)
    qtbot.addWidget(page)

    page.refresh()

    assert page.issue_table.rowCount() >= 2
