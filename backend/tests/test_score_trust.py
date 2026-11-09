"""The score contract: a classic QR code scores 100, anything else cannot pass for one."""

import json
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from skimage import data

from qrimage.qr import QrSpec, build_qr
from qrimage.scoring import score as score_module
from qrimage.scoring.conditions import CONDITIONS
from qrimage.scoring.readers import READERS, Reader
from qrimage.scoring.score import ScoreReport, score_image

ROOT = Path(__file__).resolve().parents[2]
QR = ROOT / "qr"

CONTENTS = [
    "https://example.com",
    "HELLO WORLD 123",
    "https://example.com/a/longer/path?with=query&and=more#fragment",
    "Crème brûlée à Paris",
    "日本語のテキスト",
    "tel:+33123456789",
]
# Contents that once scored below 100, each with the level that showed it.
REGRESSION_CASES = [
    ("mailto:bob@example.org?subject=Salut", "H"),
    ("BEGIN:VCARD\nVERSION:3.0\nFN:Ana\nEND:VCARD", "H"),
    ("x" * 120, "H"),
]
LENGTH_SWEEP = ("https://example.com/" + "abcdefghij" * 12)[:120]
LENGTH_SWEEP_STEPS = range(10, 121, 5)
# Each keeps one QR encoding mode at every length, so that version grows with length.
VERSION_SWEEP_TEXTS = {
    "url": "https://example.org/" + "k3lm9" * 200,
    "text": "Une phrase ordinaire, en francais. " * 40,
    "digits": "0123456789" * 150,
}
VERSIONS = range(1, 12)
PHOTOS = {
    "astronaut": data.astronaut,
    "camera": data.camera,
    "chelsea": data.chelsea,
    "coffee": data.coffee,
}
EXPECTED = "https://example.com"
OTHER = "https://other.example/abc"
TOTAL_READS = len(CONDITIONS) * len(READERS)
# Fine steps where measured scores fall (a code is gone by about 20% cover), then coarse.
NOISE_LEVELS = [level / 100 for level in range(0, 31, 2)] + [0.40, 0.60, 1.0]
NOISE_SEEDS = range(5)
# Readers are unstable near their failure point, so a score may rise a little as noise grows.
MAX_SCORE_RISE = 15


def all_reads(report: ScoreReport) -> list:
    return [read for condition in report.conditions for read in condition.reads]


def covered_with_noise(spec: QrSpec, fraction: float, seed: int = 0) -> Image.Image:
    """Replace a share of the module-sized cells of the canvas with random pixels.

    Cells are drawn in one fixed order and the noise never changes, so each level
    covers everything the level before it covered, and more.
    """
    rng = np.random.default_rng(seed)
    pixels = np.array(spec.image)
    noise = rng.integers(0, 256, pixels.shape, dtype=np.uint8)
    side = spec.module_px
    cells = spec.canvas // side + 1
    order = rng.permutation(cells * cells)
    for cell in order[: round(fraction * cells * cells)]:
        row, column = divmod(int(cell), cells)
        area = (slice(row * side, (row + 1) * side), slice(column * side, (column + 1) * side))
        pixels[area] = noise[area]
    return Image.fromarray(pixels)


def fake_pipeline(
    monkeypatch: pytest.MonkeyPatch, conditions: int, *readers: list[str]
) -> None:
    """Replace conditions and readers, so that the arithmetic can be checked alone."""
    fake_conditions = [
        score_module.CONDITIONS[index % len(score_module.CONDITIONS)]
        for index in range(conditions)
    ]
    fake_readers = [
        Reader(f"reader{index}", lambda _image, found=found: list(found))
        for index, found in enumerate(readers)
    ]
    monkeypatch.setattr(score_module, "CONDITIONS", fake_conditions)
    monkeypatch.setattr(score_module, "READERS", fake_readers)


def first_length_of_version(text: str, version: int, ec: str) -> int:
    """Return the shortest prefix length of `text` whose code reaches `version`."""
    low, high = 1, len(text)
    while low < high:
        middle = (low + high) // 2
        if build_qr(text[:middle], ec=ec).version >= version:
            high = middle
        else:
            low = middle + 1
    return low


def assert_scores_exactly_100(content: str, ec: str) -> None:
    report = score_image(build_qr(content, ec=ec).image, content)

    failures = [
        (condition.name, read.reader, read.status)
        for condition in report.conditions
        for read in condition.reads
        if read.status != "ok"
    ]
    assert failures == []
    assert report.score == 100
    assert report.successful_reads == report.total_reads == TOTAL_READS
    assert all(read.decoded == content for read in all_reads(report))


@pytest.mark.parametrize("ec", ["M", "H"])
@pytest.mark.parametrize("content", CONTENTS)
def test_classic_code_scores_exactly_100(content: str, ec: str) -> None:
    assert_scores_exactly_100(content, ec)


@pytest.mark.parametrize(("content", "ec"), REGRESSION_CASES)
def test_contents_that_once_failed_score_exactly_100(content: str, ec: str) -> None:
    assert_scores_exactly_100(content, ec)


@pytest.mark.parametrize("ec", ["M", "H"])
@pytest.mark.parametrize("length", LENGTH_SWEEP_STEPS)
def test_every_content_length_scores_exactly_100(length: int, ec: str) -> None:
    assert_scores_exactly_100(LENGTH_SWEEP[:length], ec)


@pytest.mark.parametrize("ec", ["M", "H"])
@pytest.mark.parametrize("version", VERSIONS)
@pytest.mark.parametrize("style", VERSION_SWEEP_TEXTS)
@pytest.mark.parametrize("end", ["shortest", "longest"])
def test_every_version_scores_exactly_100(style: str, version: int, ec: str, end: str) -> None:
    text = VERSION_SWEEP_TEXTS[style]
    length = (
        first_length_of_version(text, version, ec)
        if end == "shortest"
        else first_length_of_version(text, version + 1, ec) - 1
    )
    content = text[:length]

    assert build_qr(content, ec=ec).version == version
    assert_scores_exactly_100(content, ec)


@pytest.mark.parametrize("photo", PHOTOS)
def test_photo_scores_exactly_0(photo: str) -> None:
    report = score_image(Image.fromarray(PHOTOS[photo]()), EXPECTED)

    assert report.score == 0
    assert report.successful_reads == 0
    assert report.total_reads == TOTAL_READS
    assert {read.status for read in all_reads(report)} == {"not_found"}
    assert all(read.decoded is None for read in all_reads(report))


@pytest.mark.parametrize("ec", ["M", "H"])
def test_code_holding_other_content_scores_exactly_0(ec: str) -> None:
    report = score_image(build_qr(OTHER, ec=ec).image, EXPECTED)

    assert report.score == 0
    assert report.successful_reads == 0
    assert report.total_reads == TOTAL_READS
    assert {read.status for read in all_reads(report)} == {"wrong_content"}
    assert all(read.decoded == OTHER for read in all_reads(report))


@pytest.mark.parametrize("seed", NOISE_SEEDS)
def test_score_falls_from_100_to_0_as_noise_covers_a_code(seed: int) -> None:
    spec = build_qr(EXPECTED, ec="H")
    scores = [
        score_image(covered_with_noise(spec, level, seed), EXPECTED).score
        for level in NOISE_LEVELS
    ]

    assert scores[0] == 100, scores
    assert scores[-1] == 0, scores
    rises = [after - before for before, after in zip(scores, scores[1:])]
    assert max(rises) <= MAX_SCORE_RISE, scores
    # Without a partial score, the checks above would only compare 100 and 0.
    assert any(0 < score < 100 for score in scores), scores


@pytest.mark.parametrize("seed", NOISE_SEEDS)
def test_noise_levels_are_nested(seed: int) -> None:
    spec = build_qr(EXPECTED, ec="H")
    clean = np.array(spec.image)
    fully_covered = np.array(covered_with_noise(spec, 1.0, seed))
    previous = np.zeros(clean.shape[:2], dtype=bool)
    for level in NOISE_LEVELS:
        pixels = np.array(covered_with_noise(spec, level, seed))
        changed = (pixels != clean).any(axis=2)
        assert not (previous & ~changed).any()
        assert ((pixels == clean) | (pixels == fully_covered)).all()
        previous = changed


def test_json_output_matches_the_architecture() -> None:
    report = score_image(build_qr(EXPECTED).image, EXPECTED)
    payload = json.loads(json.dumps(report.to_dict()))

    assert list(payload) == ["score", "successful_reads", "total_reads", "expected", "conditions"]
    assert payload["score"] == 100
    assert payload["successful_reads"] == 24
    assert payload["total_reads"] == 24
    assert payload["expected"] == EXPECTED
    assert [condition["name"] for condition in payload["conditions"]] == [
        "full",
        "half",
        "small",
        "blur",
        "jpeg",
        "rotate",
        "perspective",
        "low_contrast",
    ]
    for condition, source in zip(payload["conditions"], CONDITIONS):
        assert list(condition) == ["name", "label", "passed", "total", "reads"]
        assert condition["label"] == source.label
        assert condition["passed"] == 3
        assert condition["total"] == 3
        assert [read["reader"] for read in condition["reads"]] == [
            "apple_vision",
            "zxing",
            "wechat",
        ]
        for read in condition["reads"]:
            assert list(read) == ["reader", "status", "decoded"]
            assert read == {"reader": read["reader"], "status": "ok", "decoded": EXPECTED}


def test_json_output_of_failed_reads() -> None:
    photo = score_image(Image.fromarray(data.astronaut()), EXPECTED).to_dict()
    wrong = score_image(build_qr(OTHER).image, EXPECTED).to_dict()

    assert photo["conditions"][0]["reads"][0] == {
        "reader": "apple_vision",
        "status": "not_found",
        "decoded": None,
    }
    assert wrong["conditions"][0]["reads"][0] == {
        "reader": "apple_vision",
        "status": "wrong_content",
        "decoded": OTHER,
    }


def test_score_follows_the_formula(monkeypatch: pytest.MonkeyPatch) -> None:
    # 8 conditions, 3 readers, two of them right: 16 of 24 reads, 66.67 rounds to 67.
    fake_pipeline(monkeypatch, 8, [EXPECTED], [EXPECTED], [])
    report = score_image(Image.new("RGB", (64, 64)), EXPECTED)

    assert (report.successful_reads, report.total_reads, report.score) == (16, 24, 67)
    assert [condition.passed for condition in report.conditions] == [2] * 8
    assert [condition.total for condition in report.conditions] == [3] * 8


def test_expected_content_among_several_decoded_strings_is_ok(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_pipeline(monkeypatch, 1, [OTHER, EXPECTED])
    read = all_reads(score_image(Image.new("RGB", (64, 64)), EXPECTED))[0]

    assert (read.status, read.decoded) == ("ok", EXPECTED)


def test_near_match_is_wrong_content(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_pipeline(monkeypatch, 1, [EXPECTED + "/"])
    report = score_image(Image.new("RGB", (64, 64)), EXPECTED)

    assert report.score == 0
    assert all_reads(report)[0].status == "wrong_content"


def test_reader_error_counts_as_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(_image: Image.Image) -> list[str]:
        raise RuntimeError("the reader crashed")

    monkeypatch.setattr(score_module, "READERS", [Reader("broken", broken)])
    report = score_image(Image.new("RGB", (64, 64)), EXPECTED)

    assert report.score == 0
    assert {read.status for read in all_reads(report)} == {"not_found"}


def test_score_leaves_its_input_untouched() -> None:
    image = build_qr(EXPECTED).image
    before = image.tobytes()
    score_image(image, EXPECTED)
    assert image.tobytes() == before


def run_score(*args: str, cwd: Path = ROOT) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(QR), "score", *args], cwd=cwd, capture_output=True, text=True, timeout=120
    )


def assert_table_lists_everything(output: str) -> None:
    for condition in CONDITIONS:
        assert condition.label in output
    for reader in READERS:
        assert reader.name in output


def test_command_prints_100_for_a_classic_code(tmp_path: Path) -> None:
    path = tmp_path / "code.png"
    build_qr(EXPECTED).image.save(path)

    result = run_score(str(path), EXPECTED)

    assert result.returncode == 0, result.stderr
    assert_table_lists_everything(result.stdout)
    assert "Score: 100 (24 of 24 reads)" in result.stdout


def test_command_prints_0_for_a_photo(tmp_path: Path) -> None:
    path = tmp_path / "photo.png"
    Image.fromarray(data.astronaut()).save(path)

    result = run_score(str(path), EXPECTED)

    assert result.returncode == 0, result.stderr
    assert_table_lists_everything(result.stdout)
    assert "not_found" in result.stdout
    assert "Score: 0 (0 of 24 reads)" in result.stdout


def test_command_reports_wrong_content(tmp_path: Path) -> None:
    path = tmp_path / "other.png"
    build_qr(OTHER).image.save(path)

    result = run_score(str(path), EXPECTED)

    assert result.returncode == 0, result.stderr
    assert "wrong_content" in result.stdout
    assert "Score: 0 (0 of 24 reads)" in result.stdout


def test_command_json_is_the_report(tmp_path: Path) -> None:
    path = tmp_path / "code.png"
    build_qr(EXPECTED).image.save(path)

    result = run_score(str(path), EXPECTED, "--json")

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == score_image(Image.open(path).convert("RGB"), EXPECTED).to_dict()


def test_command_accepts_a_path_relative_to_the_caller(tmp_path: Path) -> None:
    build_qr(EXPECTED).image.save(tmp_path / "code.png")

    result = run_score("code.png", EXPECTED, cwd=tmp_path)

    assert result.returncode == 0, result.stderr
    assert "Score: 100" in result.stdout


@pytest.mark.parametrize("name", ["missing.png", "not-an-image.png"])
def test_command_explains_an_unreadable_image(tmp_path: Path, name: str) -> None:
    (tmp_path / "not-an-image.png").write_text("this is text")

    result = run_score(str(tmp_path / name), EXPECTED)

    assert result.returncode == 1
    assert "cannot read image" in result.stderr
    assert "Traceback" not in result.stderr
