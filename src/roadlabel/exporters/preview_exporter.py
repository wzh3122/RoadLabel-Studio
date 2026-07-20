"""Streaming preview generation, one image at a time."""

from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from typing import Callable, Mapping, Sequence

from PIL import Image, ImageDraw, ImageFont

from .class_mapper import ExportClassMapper
from .snapshot import ExportImage
from .splitter import SplitAssignment
from .yolo_exporter import clipped_xyxy


class ExportCancelled(RuntimeError):
    pass


class PreviewExporter:
    def export(
        self,
        root: Path,
        images: Sequence[ExportImage],
        splits: Mapping[str, SplitAssignment],
        names: Mapping[str, str],
        mapper: ExportClassMapper,
        is_cancelled: Callable[[], bool],
    ) -> list[str]:
        warnings: list[str] = []
        font = ImageFont.load_default()
        for image_info in images:
            if is_cancelled():
                raise ExportCancelled("export cancelled during preview generation")
            with Image.open(Path(image_info.source_path)) as source:
                image = source.convert("RGB")
                draw = ImageDraw.Draw(image)
                for obj in image_info.objects:
                    mapped = mapper.resolve(obj)
                    color = _stable_color(mapped.name)
                    box = clipped_xyxy(image_info, obj.bbox_xyxy)
                    draw.rectangle(box, outline=color, width=max(1, min(image_info.width, image_info.height) // 300))
                    try:
                        draw.text((box[0] + 2, box[1] + 2), mapped.name, fill=color, font=font)
                    except UnicodeEncodeError:
                        warnings.append(f"font fallback omitted non-ASCII label for object {obj.id}")
                destination = root / "previews" / splits[image_info.id].split / names[image_info.id]
                destination.parent.mkdir(parents=True, exist_ok=True)
                image.save(destination)
        return warnings


def _stable_color(name: str) -> tuple[int, int, int]:
    digest = sha256(name.encode("utf-8")).digest()
    return tuple(64 + value % 192 for value in digest[:3])  # type: ignore[return-value]
