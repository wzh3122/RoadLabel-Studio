"""Prepare bounded image bytes for an external vision API."""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from PIL import Image


@dataclass(frozen=True, slots=True)
class PreparedImage:
    content: bytes
    media_type: str
    original_size: tuple[int, int]
    prepared_size: tuple[int, int]
    background_composited: bool
    background: tuple[int, int, int] | None


class ApiImagePreparer:
    def prepare(
        self,
        image: Image.Image,
        *,
        long_edge: int = 2048,
        jpeg_quality: int = 85,
        background: tuple[int, int, int] = (255, 255, 255),
    ) -> PreparedImage:
        if long_edge <= 0 or not 1 <= jpeg_quality <= 95:
            raise ValueError("long_edge must be positive and jpeg_quality must be in [1, 95]")
        original_size = image.size
        working = image.copy()
        working.thumbnail((long_edge, long_edge), Image.Resampling.LANCZOS)
        has_alpha = working.mode in {"RGBA", "LA"} or "transparency" in working.info
        if has_alpha:
            rgba = working.convert("RGBA")
            base = Image.new("RGBA", rgba.size, (*background, 255))
            working = Image.alpha_composite(base, rgba).convert("RGB")
        else:
            working = working.convert("RGB")
        output = BytesIO()
        working.save(output, format="JPEG", quality=jpeg_quality, optimize=True)
        return PreparedImage(
            output.getvalue(), "image/jpeg", original_size, working.size, has_alpha, background if has_alpha else None
        )
