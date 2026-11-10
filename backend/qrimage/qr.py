"""Build QR codes on an exact pixel grid, as specified in docs/architecture.md."""

from dataclasses import dataclass

import numpy as np
import qrcode
from PIL import Image
from qrcode.constants import (
    ERROR_CORRECT_H,
    ERROR_CORRECT_L,
    ERROR_CORRECT_M,
    ERROR_CORRECT_Q,
)
from qrcode.exceptions import DataOverflowError

from qrimage import config

_EC_LEVELS = {
    "L": ERROR_CORRECT_L,
    "M": ERROR_CORRECT_M,
    "Q": ERROR_CORRECT_Q,
    "H": ERROR_CORRECT_H,
}

_BACKGROUND = 0x80
_DARK = 0
_LIGHT = 255


class QrContentTooLongError(ValueError):
    """The content does not fit in a QR code at the requested error correction."""


@dataclass(frozen=True)
class QrSpec:
    image: Image.Image
    version: int
    modules: int
    module_px: int
    padding: int
    canvas: int
    ec: str


def _layout(modules: int, module_px: int) -> tuple[int, int]:
    """Return (padding, canvas) for a code of `modules` modules per side."""
    code_px = modules * module_px
    # Integer form of ceil(3.9 * module_px), which avoids float rounding.
    min_padding = (39 * module_px + 9) // 10
    canvas = (code_px + 2 * min_padding + 7) // 8 * 8
    return (canvas - code_px) // 2, canvas


def build_qr(content: str, ec: str = config.ERROR_CORRECTION, module_px: int = 20) -> QrSpec:
    """Build the smallest QR code holding `content`, on a mid-gray canvas.

    Raises QrContentTooLongError when the content cannot fit, and ValueError on
    empty content, an unknown level or an unusable `module_px`.
    """
    if not content:
        raise ValueError("QR content must not be empty")
    if ec not in _EC_LEVELS:
        raise ValueError(f"Unknown error correction level {ec!r}, expected one of L, M, Q, H")
    # The module count is always odd and the canvas always even, so an odd
    # module_px would leave an odd margin that cannot be split into two paddings.
    if module_px <= 0 or module_px % 2:
        raise ValueError(f"module_px must be a positive even number, got {module_px}")

    code = qrcode.QRCode(version=None, error_correction=_EC_LEVELS[ec], box_size=1, border=0)
    code.add_data(content)
    try:
        code.make(fit=True)
    except (DataOverflowError, ValueError) as error:
        # Past version 40, qrcode raises a bare ValueError ("Invalid version")
        # instead of DataOverflowError. The other inputs were validated above.
        size = len(content.encode("utf-8"))
        raise QrContentTooLongError(
            f"Content of {size} bytes does not fit in a QR code at level {ec}"
        ) from error

    dark = np.array(code.get_matrix(), dtype=bool)
    modules = dark.shape[0]
    padding, canvas = _layout(modules, module_px)
    code_px = modules * module_px

    code_pixels = np.where(dark, _DARK, _LIGHT).astype(np.uint8)
    code_pixels = code_pixels.repeat(module_px, axis=0).repeat(module_px, axis=1)
    pixels = np.full((canvas, canvas, 3), _BACKGROUND, dtype=np.uint8)
    pixels[padding : padding + code_px, padding : padding + code_px] = code_pixels[..., None]

    return QrSpec(
        image=Image.fromarray(pixels),
        version=code.version,
        modules=modules,
        module_px=module_px,
        padding=padding,
        canvas=canvas,
        ec=ec,
    )
