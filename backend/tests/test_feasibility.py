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


def quality(score, errors):
    return {"score": score, "module_errors": errors, "black": False}


SAMPLE = {
    "generate/float32": {
        "canvas": 736,
        "gpu_peak_bytes": 2 * feasibility.GB,
        "peak_footprint_bytes": 3 * feasibility.GB,
        "images": [
            {"prompt": "a", "seed": 1, "seconds": 10.0, **quality(50, 100)},
            {"prompt": "b", "seed": 2, "seconds": 20.0, **quality(70, 200)},
        ],
    },
    "improve/float32/original": {
        "iterations": 20,
        "gpu_peak_bytes": 4 * feasibility.GB,
        "peak_footprint_bytes": 5 * feasibility.GB,
        "images": [
            {
                "seconds": 40.0,
                "iterations": 20,
                "seconds_per_iteration": 2.0,
                "before": quality(50, 100),
                "after": quality(90, 10),
            },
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
    assert "| float32 | 2 | 15.0 | 10.0 | 20.0 | 3.0 | 2.0 | 0 | 60.0 | 150.0 |" in table


def test_render_reports_before_and_after_improvement():
    table = feasibility.render(SAMPLE)
    assert "| float32 | original | 1 | 2.00 | 20.0 | 5.0 | 50.0 | 90.0 | 100.0 | 10.0 |" in table
    assert "50 -> 90" in table


def test_render_copes_with_a_single_iteration():
    results = {
        "generate/float32": SAMPLE["generate/float32"],
        "improve/float32/original": {
            **SAMPLE["improve/float32/original"],
            "images": [{**SAMPLE["improve/float32/original"]["images"][0], "seconds_per_iteration": None}],
        },
    }
    assert "n/a" in feasibility.render(results)


def test_mean_difference_is_in_gray_levels():
    first = Image.new("RGB", (4, 4), (10, 10, 10))
    second = Image.new("RGB", (4, 4), (13, 13, 13))
    assert feasibility.mean_difference(first, second) == 3
    assert feasibility.mean_difference(first, first) == 0


def test_render_shows_the_comparison_of_the_perceptual_terms():
    table = feasibility.render({**SAMPLE, "compare/float32": {"differences": [0.0, 0.25]}})
    assert "| float32 | 1 | 0.25 |" in table


def test_every_table_in_the_doc_comes_from_the_results_file():
    assert between(DOC.read_text(), "measurements") == feasibility.render(feasibility.load_results()).strip()


@pytest.mark.parametrize("precision", ["float32", "float16"])
def test_both_precisions_were_measured_on_enough_images(precision):
    measurement = feasibility.load_results()[f"generate/{precision}"]
    assert len(measurement["images"]) >= MINIMUM_IMAGES
    assert measurement["peak_footprint_bytes"] > 0


@pytest.mark.parametrize("precision", ["float32", "float16"])
@pytest.mark.parametrize("mode", ["original", "fixed"])
def test_both_perceptual_terms_were_measured_on_enough_images(precision, mode):
    measurement = feasibility.load_results()[f"improve/{precision}/{mode}"]
    assert len(measurement["images"]) >= MINIMUM_IMAGES
    assert all(image["seconds_per_iteration"] for image in measurement["images"])


@pytest.mark.parametrize("precision", ["float32", "float16"])
def test_the_two_perceptual_terms_were_compared_on_enough_images(precision):
    assert len(feasibility.load_results()[f"compare/{precision}"]["differences"]) >= MINIMUM_IMAGES


def test_the_doc_records_the_removal():
    text = DOC.read_text()
    assert "incomplete" not in text.lower()
    assert "not measured" not in text.lower()
    assert "`SRMPGD_PERCEPTUAL`" not in between(text, "defaults")


def test_the_defaults_in_the_doc_are_the_ones_in_the_config():
    rows = re.findall(r"^\| `(\w+)` \| `(.+?)` \|", between(DOC.read_text(), "defaults"), re.MULTILINE)
    assert rows, "The defaults table is empty"
    for name, value in rows:
        assert str(getattr(config, name)) == value, name
