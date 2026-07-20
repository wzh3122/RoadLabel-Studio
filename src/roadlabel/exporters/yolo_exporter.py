"""YOLO Detect file writer."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import stat
from typing import Mapping, Sequence

from .class_mapper import ExportClassMapper
from .snapshot import ExportImage
from .splitter import SplitAssignment


def clipped_xyxy(image: ExportImage, bbox: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    x1, y1, x2, y2 = bbox
    return (max(0.0, min(float(image.width), x1)), max(0.0, min(float(image.height), y1)), max(0.0, min(float(image.width), x2)), max(0.0, min(float(image.height), y2)))


def normalized_xywh(image: ExportImage, bbox: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    x1, y1, x2, y2 = clipped_xyxy(image, bbox)
    return ((x1 + x2) / 2 / image.width, (y1 + y2) / 2 / image.height, (x2 - x1) / image.width, (y2 - y1) / image.height)


class YoloExporter:
    """Write images, labels, class names, and portable YOLO metadata."""

    def export(
        self,
        root: Path,
        images: Sequence[ExportImage],
        splits: Mapping[str, SplitAssignment],
        names: Mapping[str, str],
        mapper: ExportClassMapper,
        copy_mode: str,
    ) -> None:
        split_order = {"train": 0, "val": 1, "test": 2, "empty": 3}
        active_splits = sorted({assignment.split for assignment in splits.values()}, key=lambda item: split_order.get(item, 99))
        for split in active_splits:
            (root / "images" / split).mkdir(parents=True, exist_ok=True)
            (root / "labels" / split).mkdir(parents=True, exist_ok=True)
        for image in images:
            split = splits[image.id].split
            output_name = names[image.id]
            destination = root / "images" / split / output_name
            _copy_image(Path(image.source_path), destination, copy_mode)
            lines = []
            for obj in image.objects:
                export_class = mapper.resolve(obj)
                cx, cy, width, height = normalized_xywh(image, obj.bbox_xyxy)
                lines.append(f"{export_class.export_class_id} {cx:.6f} {cy:.6f} {width:.6f} {height:.6f}")
            (root / "labels" / split / f"{Path(output_name).stem}.txt").write_text(
                "\n".join(lines) + ("\n" if lines else ""), encoding="utf-8"
            )
        class_names = [item.name for item in mapper.classes]
        (root / "classes.txt").write_text("\n".join(class_names) + "\n", encoding="utf-8")
        yaml_lines = ["path: .", "train: images/train"]
        if "val" in active_splits:
            yaml_lines.append("val: images/val")
        if "test" in active_splits:
            yaml_lines.append("test: images/test")
        yaml_lines.append("names:")
        yaml_lines.extend(f"  {index}: {json.dumps(name, ensure_ascii=False)}" for index, name in enumerate(class_names))
        (root / "data.yaml").write_text("\n".join(yaml_lines) + "\n", encoding="utf-8")


def _copy_image(source: Path, destination: Path, copy_mode: str) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        return
    if copy_mode == "hardlink_when_safe":
        try:
            source_stat = source.stat()
            writable_bits = stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH
            if source_stat.st_dev == destination.parent.stat().st_dev and not source_stat.st_mode & writable_bits:
                os.link(source, destination)
                return
        except OSError:
            pass
    shutil.copy2(source, destination)
