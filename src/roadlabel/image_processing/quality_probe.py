"""Fast deterministic image quality signals."""

from __future__ import annotations

from dataclasses import dataclass
from PIL import Image, ImageFilter, ImageStat


@dataclass(frozen=True, slots=True)
class ImageQualityReport:
    width: int
    height: int
    luminance_mean: float
    luminance_stddev: float
    edge_energy: float
    warnings: tuple[str, ...]


class ImageQualityProbe:
    def probe(self, image: Image.Image) -> ImageQualityReport:
        gray = image.convert("L")
        sample = gray.copy()
        sample.thumbnail((512, 512), Image.Resampling.BILINEAR)
        stats = ImageStat.Stat(sample)
        edges = sample.filter(ImageFilter.FIND_EDGES)
        energy = ImageStat.Stat(edges).mean[0]
        mean, stddev = stats.mean[0], stats.stddev[0]
        warnings: list[str] = []
        if mean < 30:
            warnings.append("underexposed")
        if mean > 225:
            warnings.append("overexposed")
        if stddev < 10:
            warnings.append("low_contrast")
        if energy < 5:
            warnings.append("possibly_blurred")
        return ImageQualityReport(image.width, image.height, mean, stddev, energy, tuple(warnings))
