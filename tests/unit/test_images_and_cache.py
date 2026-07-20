from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from roadlabel.image_processing.cache import ImageCache
from roadlabel.image_processing.compressor import ApiImagePreparer
from roadlabel.image_processing.errors import ImageProcessingError
from roadlabel.image_processing.loader import ImageLoader
from roadlabel.image_processing.thumbnailer import ThumbnailGenerator


def test_loader_applies_exif_orientation_and_returns_rgb(tmp_path: Path) -> None:
    path = tmp_path / "rotated.jpg"
    image = Image.new("RGB", (40, 20), "red")
    exif = Image.Exif(); exif[274] = 6
    image.save(path, exif=exif)
    loaded = ImageLoader().load(path)
    assert loaded.original_size == (40, 20)
    assert loaded.display_size == (20, 40)
    assert loaded.image.mode == "RGB"
    assert loaded.exif_orientation == 6


def test_loader_returns_diagnostic_error_for_corruption(tmp_path: Path) -> None:
    path = tmp_path / "bad.jpg"; path.write_bytes(b"not an image")
    with pytest.raises(ImageProcessingError) as caught:
        ImageLoader().load(path)
    assert caught.value.code == "IMAGE_DECODE_FAILED"
    assert str(path) not in caught.value.detail


def test_thumbnail_cache_key_includes_content_and_parameters(tmp_path: Path) -> None:
    source = tmp_path / "source.png"; Image.new("RGB", (400, 200), "blue").save(source)
    generator = ThumbnailGenerator(tmp_path / "cache")
    first = generator.generate(source, 100)
    second = generator.generate(source, 100)
    other = generator.generate(source, 120)
    assert first == second and first != other
    assert Image.open(first).size == (100, 50)


def test_api_preparer_composites_alpha_and_preserves_source() -> None:
    source = Image.new("RGBA", (100, 50), (255, 0, 0, 0))
    result = ApiImagePreparer().prepare(source, long_edge=50, background=(10, 20, 30))
    assert source.size == (100, 50) and source.mode == "RGBA"
    assert result.prepared_size == (50, 25)
    assert result.background_composited and result.background == (10, 20, 30)
    assert result.content.startswith(b"\xff\xd8")


def test_lru_cache_obeys_byte_limit_and_recency() -> None:
    cache: ImageCache[str, bytes] = ImageCache(6)
    assert cache.put("a", b"aaa") and cache.put("b", b"bbb")
    assert cache.get("a") == b"aaa"
    assert cache.put("c", b"ccc")
    assert cache.get("b") is None
    assert cache.current_bytes == 6 and len(cache) == 2
    assert not cache.put("huge", b"1234567")
