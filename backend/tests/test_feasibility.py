"""Tests for the feasibility measurements and for docs/feasibility.md."""

import re

import pytest
from PIL import Image

from qrimage import config, feasibility

DOC = config.ROOT / "docs" / "feasibility.md"
MINIMUM_IMAGES = 5


def between(text: str, name: str) -> str:
    match = re.search(rf"<!-- {name}:start -->\n(.*?)<!-- {name}:end -->", text, re.DOTALL)
    assert match is not None, f"Markers for {name} are missing from {DOC}"
    return match.group(1).strip()


def quality(score):
    return {"score": score, "black": False}


SAMPLE = {
    "float32": {
        "canvas": 736,
        "gpu_peak_bytes": 2 * feasibility.GB,
        "peak_footprint_bytes": 3 * feasibility.GB,
        "images": [
            {"prompt": "a", "seed": 1, "seconds": 10.0, **quality(50)},
            {"prompt": "b", "seed": 2, "seconds": 20.0, **quality(70)},
        ],
    },
}


def test_black_image_is_detected():
    assert feasibility.is_black(Image.new("RGB", (8, 8), (0, 0, 0)))


def test_normal_image_is_not_black():
    assert not feasibility.is_black(Image.new("RGB", (8, 8), (128, 90, 40)))


def test_peak_footprint_is_read_from_the_time_output():
    output = "  100  maximum resident set size\n  4096  peak memory footprint\n"
    assert feasibility.parse_peak_footprint(output) == 4096


def test_peak_footprint_missing_is_an_error():
    with pytest.raises(ValueError):
        feasibility.parse_peak_footprint("nothing useful")


def test_render_averages_the_generation_runs():
    table = feasibility.render(SAMPLE)
    assert "| float32 | 2 | 15.0 | 10.0 | 20.0 | 3.0 | 2.0 | 0 | 60.0 |" in table


def test_every_table_in_the_doc_comes_from_the_results_file():
    assert between(DOC.read_text(), "measurements") == feasibility.render(feasibility.load_results()).strip()


@pytest.mark.parametrize("precision", ["float32", "float16"])
def test_both_precisions_were_measured_on_enough_images(precision):
    measurement = feasibility.load_results()[precision]
    assert len(measurement["images"]) >= MINIMUM_IMAGES
    assert measurement["peak_footprint_bytes"] > 0


def test_the_doc_is_complete():
    text = DOC.read_text().lower()
    assert "incomplete" not in text
    assert "not measured" not in text


def test_the_defaults_in_the_doc_are_the_ones_in_the_config():
    defaults = re.findall(r"`(\w+)` is `(.+?)`", between(DOC.read_text(), "defaults"))
    assert defaults, "The defaults section names no setting"
    for name, value in defaults:
        assert str(getattr(config, name)) == value, name
