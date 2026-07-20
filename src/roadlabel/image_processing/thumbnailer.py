"""Content-addressed thumbnail generation."""

from __future__ import annotations

import hashlib
from pathlib import Path
from PIL import Image

from .loader import ImageLoader


class ThumbnailGenerator:
    def __init__(self, cache_dir: str | Path, *, loader: ImageLoader | None = None) -> None:
        self.cache_dir = Path(cache_dir)
        self.loader = loader or ImageLoader()

    def cache_key(self, path: str | Path, long_edge: int = 256) -> str:
        if long_edge <= 0:
            raise ValueError("long_edge must be positive")
        digest = hashlib.sha256()
        with Path(path).open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        digest.update(f"|long_edge={long_edge}|mode=RGB|v=1".encode())
        return digest.hexdigest()

    def generate(self, path: str | Path, long_edge: int = 256) -> Path:
        """Return a cached JPEG thumbnail without modifying the source image."""
        key = self.cache_key(path, long_edge)
        target = self.cache_dir / key[:2] / f"{key}.jpg"
        if target.exists():
            return target
        image = self.loader.load(path).image
        image.thumbnail((long_edge, long_edge), Image.Resampling.LANCZOS)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_suffix(".tmp")
        image.save(temporary, format="JPEG", quality=85, optimize=True)
        temporary.replace(target)
        return target
