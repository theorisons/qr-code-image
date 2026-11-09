"""Image transforms imitating how a phone camera sees a picture.

Sizes and strengths are relative to the image where that matters, so a score
does not depend on the resolution the image happens to have.
"""

from collections.abc import Callable
from dataclasses import dataclass
from io import BytesIO

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter

_SMALL_SIDE = 200
_BLUR_RADIUS_RATIO = 0.003
_MIN_BLUR_RADIUS = 1.0
_JPEG_QUALITY = 40
_ROTATION_DEGREES = 8
_PERSPECTIVE_INSET_RATIO = 0.04
_CONTRAST_FACTOR = 0.6
# What surrounds the picture once it is tilted or turned.
_SURROUNDING = (255, 255, 255)
# Gamma below 1 brightens the mid-tones and keeps black and white as they are. Without
# it, zxing's local threshold reads the mid-gray margin of a classic code as dark or
# light depending on where its blocks fall, so codes fail at arbitrary sizes.
_BRIGHTENING_GAMMA = 0.55
_BRIGHTENING_TABLE = [round(255 * (value / 255) ** _BRIGHTENING_GAMMA) for value in range(256)] * 3


@dataclass(frozen=True)
class Condition:
    """A named pure transform: calling it leaves its input untouched."""

    name: str
    label: str
    transform: Callable[[Image.Image], Image.Image]

    def __call__(self, image: Image.Image) -> Image.Image:
        return self.transform(image)


def _full(image: Image.Image) -> Image.Image:
    return image.copy()


def _brightened(image: Image.Image) -> Image.Image:
    return image.point(_BRIGHTENING_TABLE)


def _resized(
    image: Image.Image, scale: float, resample: Image.Resampling = Image.Resampling.BILINEAR
) -> Image.Image:
    width, height = image.size
    size = (max(1, round(width * scale)), max(1, round(height * scale)))
    return image.convert("RGB").resize(size, resample)


def _half(image: Image.Image) -> Image.Image:
    return _resized(image, 0.5)


def _small(image: Image.Image) -> Image.Image:
    longest = max(image.size)
    # An image already at the target size must still be degraded.
    target = _SMALL_SIDE - 8 if longest == _SMALL_SIDE else _SMALL_SIDE
    return _brightened(_resized(image, target / longest, Image.Resampling.LANCZOS))


def _blur(image: Image.Image) -> Image.Image:
    radius = max(_MIN_BLUR_RADIUS, max(image.size) * _BLUR_RADIUS_RATIO)
    return _brightened(image.convert("RGB").filter(ImageFilter.GaussianBlur(radius)))


def _jpeg(image: Image.Image) -> Image.Image:
    buffer = BytesIO()
    image.convert("RGB").save(buffer, format="JPEG", quality=_JPEG_QUALITY)
    buffer.seek(0)
    with Image.open(buffer) as decoded:
        return decoded.convert("RGB")


def _rotate(image: Image.Image) -> Image.Image:
    return image.convert("RGB").rotate(
        _ROTATION_DEGREES,
        resample=Image.Resampling.BICUBIC,
        expand=True,
        fillcolor=_SURROUNDING,
    )


def _perspective_coefficients(size: tuple[int, int]) -> list[float]:
    """Return the Pillow coefficients mapping output pixels back to source pixels.

    The picture becomes a trapezoid with a narrower top, like a phone held below it.
    """
    width, height = size
    inset = width * _PERSPECTIVE_INSET_RATIO
    output_corners = [(inset, 0), (width - inset, 0), (width, height), (0, height)]
    source_corners = [(0, 0), (width, 0), (width, height), (0, height)]

    matrix = []
    target = []
    for (x, y), (u, v) in zip(output_corners, source_corners):
        matrix.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
        matrix.append([0, 0, 0, x, y, 1, -v * x, -v * y])
        target.extend([u, v])
    return np.linalg.solve(np.array(matrix, dtype=float), np.array(target, dtype=float)).tolist()


def _perspective(image: Image.Image) -> Image.Image:
    tilted = image.convert("RGB").transform(
        image.size,
        Image.Transform.PERSPECTIVE,
        _perspective_coefficients(image.size),
        resample=Image.Resampling.BICUBIC,
        fillcolor=_SURROUNDING,
    )
    return _brightened(tilted)


def _low_contrast(image: Image.Image) -> Image.Image:
    return ImageEnhance.Contrast(image.convert("RGB")).enhance(_CONTRAST_FACTOR)


CONDITIONS: tuple[Condition, ...] = (
    Condition("full", "Full image", _full),
    Condition("half", "Half size", _half),
    Condition("small", "Small (200 px)", _small),
    Condition("blur", "Blur", _blur),
    Condition("jpeg", "JPEG compression", _jpeg),
    Condition("rotate", "Rotated", _rotate),
    Condition("perspective", "Perspective", _perspective),
    Condition("low_contrast", "Low contrast", _low_contrast),
)
