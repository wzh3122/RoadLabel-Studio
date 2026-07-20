from __future__ import annotations

from pathlib import Path
from PIL import Image

from roadlabel.image_processing.bbox import BBox
from roadlabel.image_processing.loader import ImageLoader
from roadlabel.image_processing.tiler import ImageTiler
from roadlabel.ui.annotation_editor.commands import CommandStack, CreateBoxCommand
from roadlabel.ui.annotation_editor.document import AnnotationBox, EditableAnnotationDocument


def test_loaded_oriented_image_drives_tile_and_editor_coordinates(tmp_path: Path) -> None:
    source = tmp_path / "input.jpg"
    image = Image.new("RGB", (80, 40), "white")
    exif = Image.Exif(); exif[274] = 6; image.save(source, exif=exif)
    loaded = ImageLoader().load(source)
    tile = ImageTiler.create_tiles(loaded.display_size, tile_size=1024, pad_edges=True)[0]
    # The model coordinates are relative to the padded 1024 px tile.
    mapped = ImageTiler.map_model_box(tile, BBox(0, 0, 19.53125, 39.0625))
    assert mapped == BBox(0, 0, 20, 40)
    document = EditableAnnotationDocument(loaded.display_size)
    CommandStack(100).push(CreateBoxCommand(AnnotationBox("box", mapped, "crack")), document)
    assert document.get("box").bbox == BBox(0, 0, 20, 40)
    assert document.serializable_snapshot()["image_size"] == [40, 80]
