"""Checks the eight phone-like conditions of docs/architecture.md."""

import numpy as np
import pytest
from PIL import Image
from skimage import data

from qrimage.qr import build_qr
from qrimage.scoring.conditions import CONDITIONS, Condition

EXPECTED_NAMES = [
    "full",
    "half",
    "small",
    "blur",
    "jpeg",
    "rotate",
    "perspective",
    "low_contrast",
]
DEGRADING = [condition for condition in CONDITIONS if condition.name != "full"]


def by_name(name: str) -> Condition:
    return next(condition for condition in CONDITIONS if condition.name == name)


def noise(size: tuple[int, int] = (320, 240)) -> Image.Image:
    rng = np.random.default_rng(0)
    return Image.fromarray(rng.integers(0, 256, (size[1], size[0], 3), dtype=np.uint8))


IMAGES = {
    "qr": lambda: build_qr("https://example.com").image,
    "photo": lambda: Image.fromarray(data.astronaut()),
    "noise": noise,
}


@pytest.fixture(params=IMAGES, ids=list(IMAGES))
def image(request) -> Image.Image:
    return IMAGES[request.param]()


def same(first: Image.Image, second: Image.Image) -> bool:
    return (
        first.mode == second.mode
        and first.size == second.size
        and first.tobytes() == second.tobytes()
    )


def ids(conditions) -> list[str]:
    return [condition.name for condition in conditions]


def test_exactly_the_eight_names():
    assert [condition.name for condition in CONDITIONS] == EXPECTED_NAMES


def test_labels_are_distinct_and_readable():
    labels = [condition.label for condition in CONDITIONS]
    assert all(isinstance(label, str) and label.strip() for label in labels)
    assert len(set(labels)) == len(labels)
    assert by_name("full").label == "Full image"


@pytest.mark.parametrize("condition", CONDITIONS, ids=ids(CONDITIONS))
def test_returns_a_pil_image(condition, image):
    assert isinstance(condition(image), Image.Image)


@pytest.mark.parametrize("condition", CONDITIONS, ids=ids(CONDITIONS))
def test_deterministic(condition, image):
    assert same(condition(image), condition(image))


@pytest.mark.parametrize("condition", CONDITIONS, ids=ids(CONDITIONS))
def test_deterministic_across_equal_inputs(condition, image):
    assert same(condition(image), condition(image.copy()))


@pytest.mark.parametrize("condition", DEGRADING, ids=ids(DEGRADING))
def test_changes_the_image(condition, image):
    assert not same(condition(image), image)


def test_full_keeps_the_image(image):
    assert same(by_name("full")(image), image)


@pytest.mark.parametrize("condition", CONDITIONS, ids=ids(CONDITIONS))
def test_does_not_modify_its_input(condition, image):
    before = image.copy()
    size, mode = image.size, image.mode
    result = condition(image)
    assert image.size == size and image.mode == mode
    assert same(image, before)
    assert result is not image


@pytest.mark.parametrize("condition", CONDITIONS, ids=ids(CONDITIONS))
def test_editing_the_result_leaves_the_input_alone(condition, image):
    before = image.copy()
    result = condition(image)
    result.paste((1, 2, 3), (0, 0, result.width, result.height))
    assert same(image, before)


@pytest.mark.parametrize("condition", CONDITIONS, ids=ids(CONDITIONS))
@pytest.mark.parametrize("mode", ["L", "RGBA", "P", "1"])
def test_accepts_other_image_modes(condition, mode):
    image = noise().convert(mode)
    before = image.copy()
    assert isinstance(condition(image), Image.Image)
    assert same(image, before)


@pytest.mark.parametrize("size", [(736, 736), (1024, 512), (512, 1024), (100, 80)])
def test_small_brings_the_longest_side_to_about_200(size):
    result = by_name("small")(noise(size))
    assert max(result.size) == 200
    assert result.width / result.height == pytest.approx(size[0] / size[1], rel=0.02)


def test_small_changes_an_image_already_at_200():
    image = noise((200, 200))
    result = by_name("small")(image)
    assert not same(result, image)
    assert 180 <= max(result.size) <= 220


def test_half_divides_each_side_by_two():
    assert by_name("half")(noise((640, 480))).size == (320, 240)


def test_rotate_keeps_the_whole_picture():
    image = noise((400, 400))
    result = by_name("rotate")(image)
    assert result.width > image.width and result.height > image.height


def test_perspective_keeps_the_size_and_narrows_the_top():
    image = Image.new("RGB", (400, 400), (0, 0, 0))
    result = np.array(by_name("perspective")(image))
    assert result.shape[:2] == (400, 400)
    # Black picture on a white surrounding: the top row has white on both sides.
    assert result[2, 5].min() > 200 and result[2, -6].min() > 200
    assert result[2, 200].max() < 50
    assert result[-3, 200].max() < 50


def test_low_contrast_narrows_the_range():
    image = build_qr("https://example.com").image
    before = np.array(image.convert("L"))
    after = np.array(by_name("low_contrast")(image).convert("L"))
    assert int(after.max()) - int(after.min()) < int(before.max()) - int(before.min())


def test_blur_scales_with_the_image():
    # The same picture at twice the size is blurred twice as far, so it stays
    # about as sharp relative to its own size.
    small = Image.new("RGB", (400, 400), (255, 255, 255))
    small.paste((0, 0, 0), (0, 0, 200, 400))
    large = small.resize((1600, 1600), Image.Resampling.NEAREST)

    def edge_width(image: Image.Image) -> int:
        row = np.array(by_name("blur")(image).convert("L"))[image.height // 2]
        return int(np.count_nonzero((row > 20) & (row < 235)))

    assert edge_width(large) > edge_width(small)
