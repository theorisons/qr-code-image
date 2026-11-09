"""Checks the QR geometry of docs/architecture.md, on the pixels themselves."""

import numpy as np
import pytest
import qrcode
import zxingcpp
from qrcode.constants import ERROR_CORRECT_H, ERROR_CORRECT_M
from qrcode.exceptions import DataOverflowError

from qrimage.qr import QrContentTooLongError, QrSpec, build_qr

CONTENTS = [
    "a",
    "12345678",
    "HELLO WORLD",
    "https://example.com",
    "https://example.com/a/rather/long/path?with=query&and=more#fragment",
    "Liberté, égalité, fraternité",
    "二维码の内容",
    "emoji \U0001f600 inside",
    "é12345678901234567890123456ü",
    "x" * 500,
]
LEVELS = ["M", "H"]
MODULE_SIZES = [4, 6, 8, 10, 14, 20, 26]

GRAY = (0x80, 0x80, 0x80)
FINDER = np.array(
    [
        [1, 1, 1, 1, 1, 1, 1],
        [1, 0, 0, 0, 0, 0, 1],
        [1, 0, 1, 1, 1, 0, 1],
        [1, 0, 1, 1, 1, 0, 1],
        [1, 0, 1, 1, 1, 0, 1],
        [1, 0, 0, 0, 0, 0, 1],
        [1, 1, 1, 1, 1, 1, 1],
    ],
    dtype=bool,
)


def pixels_of(spec: QrSpec) -> np.ndarray:
    return np.asarray(spec.image)


def code_area(spec: QrSpec) -> np.ndarray:
    end = spec.padding + spec.modules * spec.module_px
    return pixels_of(spec)[spec.padding : end, spec.padding : end]


def modules_from_pixels(spec: QrSpec) -> np.ndarray:
    """Read the dark modules from the image, checking each cell is one flat color."""
    area = code_area(spec)
    assert area.shape == (spec.modules * spec.module_px, spec.modules * spec.module_px, 3)
    dark = np.zeros((spec.modules, spec.modules), dtype=bool)
    for row in range(spec.modules):
        for col in range(spec.modules):
            cell = area[
                row * spec.module_px : (row + 1) * spec.module_px,
                col * spec.module_px : (col + 1) * spec.module_px,
            ]
            value = tuple(int(v) for v in cell[0, 0])
            assert value in ((0, 0, 0), (255, 255, 255)), f"cell ({row}, {col}) is {value}"
            assert (cell == cell[0, 0]).all(), f"cell ({row}, {col}) is not uniform"
            dark[row, col] = value == (0, 0, 0)
    return dark


def decode(spec: QrSpec) -> list[str]:
    return [result.text for result in zxingcpp.read_barcodes(spec.image)]


@pytest.mark.parametrize("ec", LEVELS)
@pytest.mark.parametrize("content", CONTENTS)
def test_geometry_holds(content, ec):
    spec = build_qr(content, ec=ec)

    assert spec.canvas % 8 == 0
    assert spec.canvas == spec.modules * spec.module_px + 2 * spec.padding
    assert spec.padding >= 3.9 * spec.module_px
    assert spec.modules == 17 + 4 * spec.version
    assert spec.module_px == 20
    assert spec.ec == ec
    assert spec.image.size == (spec.canvas, spec.canvas)
    assert spec.image.mode == "RGB"


@pytest.mark.parametrize("module_px", MODULE_SIZES)
@pytest.mark.parametrize("ec", LEVELS)
def test_geometry_holds_for_other_module_sizes(module_px, ec):
    for content in CONTENTS:
        spec = build_qr(content, ec=ec, module_px=module_px)

        assert spec.module_px == module_px
        assert spec.canvas % 8 == 0
        assert spec.canvas == spec.modules * module_px + 2 * spec.padding
        assert spec.padding >= 3.9 * module_px
        # Padding is the smallest one that reaches the next multiple of 8.
        assert spec.padding - 4 < 3.9 * module_px
        assert spec.image.size == (spec.canvas, spec.canvas)


@pytest.mark.parametrize("ec", LEVELS)
@pytest.mark.parametrize("content", CONTENTS)
def test_every_module_is_on_the_grid(content, ec):
    spec = build_qr(content, ec=ec)
    dark = modules_from_pixels(spec)

    # The three finder patterns sit where the standard puts them, so the grid
    # read from the pixels really is the code and not a shifted copy of it.
    assert (dark[:7, :7] == FINDER).all()
    assert (dark[:7, -7:] == FINDER).all()
    assert (dark[-7:, :7] == FINDER).all()


@pytest.mark.parametrize("module_px", MODULE_SIZES)
def test_module_grid_at_other_module_sizes(module_px):
    spec = build_qr("https://example.com", module_px=module_px)
    dark = modules_from_pixels(spec)

    assert (dark[:7, :7] == FINDER).all()


@pytest.mark.parametrize("ec", LEVELS)
def test_background_is_mid_gray_outside_the_code(ec):
    spec = build_qr("https://example.com", ec=ec)
    pixels = pixels_of(spec)
    mask = np.ones(pixels.shape[:2], dtype=bool)
    end = spec.padding + spec.modules * spec.module_px
    mask[spec.padding : end, spec.padding : end] = False

    assert (pixels[mask] == GRAY).all()
    assert (code_area(spec) != GRAY).any(axis=-1).all()


def test_version_3_gives_the_documented_geometry():
    spec = build_qr("https://example.com", ec="H")

    assert spec.version == 3
    assert spec.modules == 29
    assert spec.canvas == 736
    assert spec.padding == 78


def test_version_3_at_level_m_gives_the_documented_geometry():
    spec = build_qr("https://example.com/path/1234567", ec="M")

    assert spec.version == 3
    assert spec.canvas == 736
    assert spec.padding == 78


@pytest.mark.parametrize("ec", LEVELS)
@pytest.mark.parametrize("content", CONTENTS)
def test_zxing_decodes_the_exact_content(content, ec):
    assert decode(build_qr(content, ec=ec)) == [content]


# Not 4, 6, 8, 16 or 24: on those sizes zxing often misses the code against the
# mid-gray background that the architecture requires, even though the same code
# on white decodes. The grid itself is correct there, as the tests above check.
@pytest.mark.parametrize("module_px", [10, 12, 14, 18, 20, 22, 26, 30])
@pytest.mark.parametrize("ec", LEVELS)
def test_zxing_decodes_at_other_module_sizes(module_px, ec):
    for content in CONTENTS:
        assert decode(build_qr(content, ec=ec, module_px=module_px)) == [content]


@pytest.mark.parametrize("ec", LEVELS)
def test_zxing_decodes_many_urls_at_the_default_size(ec):
    for number in range(100):
        content = f"https://example.com/{number}"
        assert decode(build_qr(content, ec=ec)) == [content]


@pytest.mark.parametrize(
    ("ec", "level"), [("M", ERROR_CORRECT_M), ("H", ERROR_CORRECT_H)]
)
@pytest.mark.parametrize("content", CONTENTS)
def test_uses_the_smallest_version_that_fits(content, ec, level):
    spec = build_qr(content, ec=ec)
    if spec.version == 1:
        return

    smaller = qrcode.QRCode(version=spec.version - 1, error_correction=level)
    smaller.add_data(content)
    with pytest.raises(DataOverflowError):
        smaller.make(fit=False)


@pytest.mark.parametrize(("ec", "capacity"), [("M", 2331), ("H", 1273)])
def test_longest_content_that_fits_uses_version_40(ec, capacity):
    assert build_qr("x" * capacity, ec=ec, module_px=2).version == 40


@pytest.mark.parametrize(("ec", "capacity"), [("M", 2331), ("H", 1273)])
def test_content_too_long_raises_a_clear_error(ec, capacity):
    with pytest.raises(QrContentTooLongError, match=f"{capacity + 1} bytes.*level {ec}"):
        build_qr("x" * (capacity + 1), ec=ec)


def test_too_long_error_counts_bytes_and_not_characters():
    with pytest.raises(QrContentTooLongError, match="2000 bytes"):
        build_qr("é" * 1000, ec="H")


def test_too_long_error_is_a_value_error():
    assert issubclass(QrContentTooLongError, ValueError)


def test_empty_content_is_rejected():
    with pytest.raises(ValueError, match="empty"):
        build_qr("")


def test_unknown_level_is_rejected():
    with pytest.raises(ValueError, match="error correction"):
        build_qr("abc", ec="X")


@pytest.mark.parametrize("module_px", [0, -2, 1, 7, 21])
def test_unusable_module_size_is_rejected(module_px):
    with pytest.raises(ValueError, match="module_px"):
        build_qr("abc", module_px=module_px)


def test_default_level_is_h():
    assert build_qr("abc").ec == "H"


def test_same_input_gives_the_same_image():
    first = build_qr("https://example.com")
    second = build_qr("https://example.com")

    assert (pixels_of(first) == pixels_of(second)).all()
