from __future__ import annotations

import base64
import io
from pathlib import Path
from time import perf_counter

from PIL import Image

from roadlabel.ui.model_center.desktop_service import DesktopModelCenterService
from roadlabel.workflow import WorkflowImage, WorkflowState


def test_project_state_recovers_one_thousand_images(tmp_path: Path):
    state = WorkflowState()
    state.create_project(str(tmp_path), "scale")
    state.images = [
        WorkflowImage(str(index), str(tmp_path / f"{index}.jpg"), f"{index}.jpg", 1920, 1080, f"{index:064x}")
        for index in range(1000)
    ]
    started = perf_counter()
    state.save()
    restored = WorkflowState.open_project(state.project_root)
    elapsed = perf_counter() - started

    assert len(restored.images) == 1000
    assert elapsed < 5


def test_high_resolution_image_is_downscaled_before_model_request(tmp_path: Path):
    source = tmp_path / "high-resolution.jpg"
    Image.new("RGB", (6000, 4000), "gray").save(source, quality=80)

    prepared = DesktopModelCenterService._prepared_file(source, 1536, 85)
    payload = base64.b64decode(prepared.data_url.split(",", 1)[1])
    with Image.open(io.BytesIO(payload)) as image:
        assert max(image.size) == 1536
        assert image.size == (1536, 1024)
