"""Pascal VOC XML writer using the standard XML builder."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Mapping, Sequence
import xml.etree.ElementTree as ET

from .class_mapper import ExportClassMapper
from .snapshot import ExportImage
from .splitter import SplitAssignment
from .yolo_exporter import _copy_image, clipped_xyxy


class VocExporter:
    """Write one parseable XML file per image with documented 0-based bounds."""

    def export(
        self,
        root: Path,
        images: Sequence[ExportImage],
        splits: Mapping[str, SplitAssignment],
        names: Mapping[str, str],
        mapper: ExportClassMapper,
        copy_mode: str,
    ) -> None:
        for image in images:
            split = splits[image.id].split
            output_name = names[image.id]
            _copy_image(Path(image.source_path), root / "images" / split / output_name, copy_mode)
            annotation_dir = root / "Annotations" / split
            annotation_dir.mkdir(parents=True, exist_ok=True)
            tree = ET.ElementTree(self._build(image, split, output_name, mapper))
            ET.indent(tree, space="  ")
            tree.write(annotation_dir / f"{Path(output_name).stem}.xml", encoding="utf-8", xml_declaration=True)

    def _build(self, image: ExportImage, split: str, output_name: str, mapper: ExportClassMapper) -> ET.Element:
        root = ET.Element("annotation")
        ET.SubElement(root, "folder").text = split
        ET.SubElement(root, "filename").text = output_name
        ET.SubElement(root, "path").text = f"images/{split}/{output_name}"
        source = ET.SubElement(root, "source")
        ET.SubElement(source, "database").text = "RoadLabel Studio"
        size = ET.SubElement(root, "size")
        ET.SubElement(size, "width").text = str(image.width)
        ET.SubElement(size, "height").text = str(image.height)
        ET.SubElement(size, "depth").text = "3"
        ET.SubElement(root, "segmented").text = "0"
        for obj in image.objects:
            export_class = mapper.resolve(obj)
            x1, y1, x2, y2 = clipped_xyxy(image, obj.bbox_xyxy)
            node = ET.SubElement(root, "object")
            ET.SubElement(node, "name").text = export_class.name
            ET.SubElement(node, "pose").text = "Unspecified"
            ET.SubElement(node, "truncated").text = "1" if tuple(obj.bbox_xyxy) != (x1, y1, x2, y2) else "0"
            ET.SubElement(node, "difficult").text = "0"
            box = ET.SubElement(node, "bndbox")
            ET.SubElement(box, "xmin").text = str(max(0, min(image.width, math.floor(x1))))
            ET.SubElement(box, "ymin").text = str(max(0, min(image.height, math.floor(y1))))
            ET.SubElement(box, "xmax").text = str(max(0, min(image.width, math.ceil(x2))))
            ET.SubElement(box, "ymax").text = str(max(0, min(image.height, math.ceil(y2))))
        return root
