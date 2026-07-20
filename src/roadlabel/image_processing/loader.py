"""Safe image decoding with EXIF orientation normalization."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from PIL import Image, ImageOps, UnidentifiedImageError

from .errors import ImageProcessingError


@dataclass(frozen=True, slots=True)
class LoadedImage:
    image: Image.Image
    original_size: tuple[int, int]
    display_size: tuple[int, int]
    format: str
    exif_orientation: int
    transforms: tuple[str, ...]


class ImageLoader:
    """Decode supported images to independent, standard-orientation RGB data."""

    DEFAULT_FORMATS = frozenset({"JPEG", "PNG", "WEBP", "BMP", "TIFF"})

    def __init__(self, *, max_pixels: int = 100_000_000, supported_formats: set[str] | None = None) -> None:
        if max_pixels <= 0:
            raise ValueError("max_pixels must be positive")
        self.max_pixels = max_pixels
        self.supported_formats = frozenset(supported_formats or self.DEFAULT_FORMATS)

    def load(self, path: str | Path) -> LoadedImage:
        source = Path(path)
        try:
            with Image.open(source) as opened:
                fmt = (opened.format or "").upper()
                if fmt not in self.supported_formats:
                    raise ImageProcessingError(
                        "IMAGE_FORMAT_UNSUPPORTED",
                        "不支持该图片格式",
                        detail=f"Detected format: {fmt or 'unknown'}",
                        suggested_action="请转换为 JPEG、PNG、WebP、BMP 或 TIFF 后重试",
                    )
                original_size = opened.size
                if original_size[0] * original_size[1] > self.max_pixels:
                    raise ImageProcessingError(
                        "IMAGE_TOO_LARGE",
                        "图片尺寸超过安全上限",
                        detail=f"Pixel count exceeds configured limit {self.max_pixels}",
                        suggested_action="请缩小图片尺寸或提高经评估的像素上限",
                        context={"width": original_size[0], "height": original_size[1]},
                    )
                orientation = int(opened.getexif().get(274, 1))
                opened.load()
                normalized = ImageOps.exif_transpose(opened)
                rgb = normalized.convert("RGB").copy()
        except ImageProcessingError:
            raise
        except FileNotFoundError as exc:
            raise ImageProcessingError(
                "IMAGE_NOT_FOUND", "找不到图片", detail=type(exc).__name__, suggested_action="请确认文件仍存在"
            ) from exc
        except PermissionError as exc:
            raise ImageProcessingError(
                "IMAGE_PERMISSION_DENIED", "无权读取图片", detail=type(exc).__name__, suggested_action="请检查文件权限"
            ) from exc
        except (UnidentifiedImageError, OSError, ValueError) as exc:
            raise ImageProcessingError(
                "IMAGE_DECODE_FAILED",
                "图片损坏或无法解码",
                detail=type(exc).__name__,
                suggested_action="请检查文件完整性或转换格式后重试",
            ) from exc

        transforms = (f"exif_orientation_{orientation}",) if orientation != 1 else ()
        return LoadedImage(rgb, original_size, rgb.size, fmt, orientation, transforms)
