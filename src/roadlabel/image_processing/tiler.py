"""Lazy tile descriptors and coordinate mapping."""

from __future__ import annotations

from dataclasses import dataclass
import math
from PIL import Image

from .bbox import BBox, BBoxConverter


@dataclass(frozen=True, slots=True)
class TileDescriptor:
    slice_id: str
    x_offset: int
    y_offset: int
    width: int
    height: int
    valid_region: BBox
    row: int
    col: int
    padded_size: tuple[int, int]


class ImageTiler:
    @staticmethod
    def create_tiles(
        image_size: tuple[int, int], tile_size: int = 1024, overlap: float = 0.15, *, pad_edges: bool = False
    ) -> tuple[TileDescriptor, ...]:
        width, height = image_size
        if width <= 0 or height <= 0 or tile_size <= 0:
            raise ValueError("image dimensions and tile_size must be positive")
        if not 0.0 <= overlap < 1.0:
            raise ValueError("overlap must be in [0, 1)")
        stride = max(1, round(tile_size * (1.0 - overlap)))
        xs = _origins(width, tile_size, stride)
        ys = _origins(height, tile_size, stride)
        result: list[TileDescriptor] = []
        for row, y in enumerate(ys):
            for col, x in enumerate(xs):
                actual_width = min(tile_size, width - x)
                actual_height = min(tile_size, height - y)
                padded = (tile_size, tile_size) if pad_edges else (actual_width, actual_height)
                result.append(
                    TileDescriptor(
                        f"r{row}_c{col}", x, y, actual_width, actual_height,
                        BBox(0, 0, actual_width, actual_height), row, col, padded,
                    )
                )
        return tuple(result)

    @staticmethod
    def pixels(image: Image.Image, tile: TileDescriptor, *, fill: tuple[int, int, int] = (0, 0, 0)) -> Image.Image:
        crop = image.crop((tile.x_offset, tile.y_offset, tile.x_offset + tile.width, tile.y_offset + tile.height))
        if crop.size == tile.padded_size:
            return crop
        output = Image.new(image.mode, tile.padded_size, fill)
        output.paste(crop, (0, 0))
        return output

    @staticmethod
    def map_model_box(tile: TileDescriptor, normalized_box: BBox) -> BBox | None:
        """Map a normalized tile box to original pixels and discard pure padding."""
        tile_box = BBoxConverter.from_normalized_1000(normalized_box, tile.padded_size)
        valid = tile_box.intersection(tile.valid_region)
        return valid.translate(tile.x_offset, tile.y_offset) if valid else None


def _origins(length: int, tile_size: int, stride: int) -> list[int]:
    if length <= tile_size:
        return [0]
    count = math.ceil((length - tile_size) / stride) + 1
    origins = [min(index * stride, length - tile_size) for index in range(count)]
    return list(dict.fromkeys(origins))
