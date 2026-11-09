"""Tests for the outputs/ folder store."""

import json
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path

import pytest
from PIL import Image

from qrimage import cli, config, storage

PARAMETERS = {"steps": 30, "guidance_scale": 7.5, "negative_prompt": "blurry"}


def report(score: int) -> dict:
    return {
        "score": score,
        "successful_reads": score,
        "total_reads": 100,
        "expected": "https://example.com",
        "conditions": [],
    }


def picture(color: tuple[int, int, int] = (200, 30, 90)) -> Image.Image:
    return Image.new("RGB", (32, 32), color)


def make_run(*scores: int) -> str:
    run_id = storage.create_run("https://example.com", "a forest", len(scores), PARAMETERS)
    for index, score in enumerate(scores):
        storage.save_image(run_id, f"{index:03d}", picture(), index, PARAMETERS, report(score), 1.5)
    return run_id


@pytest.fixture(autouse=True)
def outputs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "outputs"
    monkeypatch.setattr(config, "OUTPUTS_DIR", folder)
    return folder


def listed_ids() -> list[str]:
    return [run["id"] for run in storage.list_runs()]


def test_saving_then_reading_a_run_returns_the_same_data():
    content = "https://example.com/é?q=日本語"
    run_id = storage.create_run(content, "une forêt", 1, PARAMETERS)
    saved = storage.save_image(run_id, "000", picture(), 42, PARAMETERS, report(75), 12.345)

    run = storage.read_run(run_id)

    assert run["id"] == run_id
    assert run["content"] == content
    assert run["prompt"] == "une forêt"
    assert run["count"] == 1
    assert run["parameters"] == PARAMETERS
    assert isinstance(run["created_at"], str)
    assert run["images"] == [saved]
    assert saved == {
        "id": "000",
        "run_id": run_id,
        "url": f"/api/runs/{run_id}/images/000/file",
        "score": 75,
        "report": report(75),
        "seed": 42,
        "improved_from": None,
        "parameters": PARAMETERS,
        "duration_seconds": 12.35,
    }


def test_the_saved_png_has_the_same_pixels():
    image = Image.effect_noise((64, 64), 80).convert("RGB")
    run_id = storage.create_run("x", "y", 1, PARAMETERS)
    storage.save_image(run_id, "000", image, 1, PARAMETERS, report(50), 1.0)

    with Image.open(storage.image_path(run_id, "000")) as saved:
        assert saved.format == "PNG"
        assert saved.convert("RGB").tobytes() == image.tobytes()


def test_the_folder_follows_the_documented_layout(outputs: Path):
    run_id = make_run(10)
    storage.save_image(run_id, "000-improved", picture(), 0, PARAMETERS, report(20), 2.0)

    assert sorted(path.name for path in (outputs / run_id).iterdir()) == [
        "000-improved.json",
        "000-improved.png",
        "000.json",
        "000.png",
        "run.json",
    ]
    assert set(json.loads((outputs / run_id / "run.json").read_text())) == {
        "content",
        "prompt",
        "count",
        "parameters",
        "created_at",
    }
    assert set(json.loads((outputs / run_id / "000.json").read_text())) == {
        "seed",
        "parameters",
        "report",
        "duration_seconds",
    }


def test_images_are_sorted_by_score_best_first():
    run_id = make_run(40, 90, 10, 65)

    run = storage.read_run(run_id)

    assert [image["score"] for image in run["images"]] == [90, 65, 40, 10]
    assert [image["id"] for image in run["images"]] == ["001", "003", "000", "002"]


def test_equal_scores_are_ordered_by_id():
    run = storage.read_run(make_run(50, 50, 50))
    assert [image["id"] for image in run["images"]] == ["000", "001", "002"]


def test_an_improved_image_names_its_original_and_ranks_with_the_others():
    run_id = make_run(40)
    saved = storage.save_image(run_id, "000-improved", picture(), 0, PARAMETERS, report(95), 3.0)

    assert saved["improved_from"] == "000"
    run = storage.read_run(run_id)
    assert [image["id"] for image in run["images"]] == ["000-improved", "000"]


def test_runs_are_listed_newest_first():
    first, second, third = make_run(10), make_run(20), make_run(30)
    assert listed_ids() == [third, second, first]


def test_a_new_run_can_be_read_but_is_not_listed_before_its_first_image():
    run_id = storage.create_run("x", "y", 2, PARAMETERS)

    assert storage.read_run(run_id)["images"] == []
    assert listed_ids() == []


def test_a_missing_outputs_folder_lists_nothing():
    assert storage.list_runs() == []


CORRUPT_RUN_JSON = {
    "garbage": b"{not json",
    "empty": b"",
    "truncated": b'{"content": "x", "pro',
    "not_utf8": b"\xff\xfe\xff",
    "array": b"[]",
    "null": b"null",
    "no_fields": b"{}",
    "wrong_type": b'{"content": 1, "prompt": "y", "count": 1, "parameters": {}, "created_at": "z"}',
    "too_deep": b"[" * 200_000,
}


@pytest.mark.parametrize("data", CORRUPT_RUN_JSON.values(), ids=CORRUPT_RUN_JSON.keys())
def test_a_corrupt_run_json_is_skipped(outputs: Path, data: bytes):
    good = make_run(50)
    bad = make_run(60)
    (outputs / bad / "run.json").write_bytes(data)

    assert listed_ids() == [good]
    with pytest.raises(storage.NotFoundError):
        storage.read_run(bad)


def test_a_folder_without_run_json_is_skipped(outputs: Path):
    good = make_run(50)
    half = outputs / "20260101-000000-abcdef"
    half.mkdir()
    picture().save(half / "000.png")

    assert listed_ids() == [good]


def test_a_run_json_that_is_a_folder_is_skipped(outputs: Path):
    good = make_run(50)
    (outputs / "20260101-000000-abcdef" / "run.json").mkdir(parents=True)

    assert listed_ids() == [good]


def test_a_file_named_like_a_run_and_other_folders_are_ignored(outputs: Path):
    good = make_run(50)
    (outputs / "20260101-000000-abcdef").write_text("not a folder")
    (outputs / "feasibility").mkdir()
    (outputs / ".DS_Store").write_text("x")

    assert listed_ids() == [good]


def corrupt_details(path: Path) -> None:
    path.with_suffix(".json").write_text("{broken")


def details_without_score(path: Path) -> None:
    details = json.loads(path.with_suffix(".json").read_text())
    del details["report"]["score"]
    path.with_suffix(".json").write_text(json.dumps(details))


def missing_details(path: Path) -> None:
    path.with_suffix(".json").unlink()


def missing_png(path: Path) -> None:
    path.unlink()


def garbage_png(path: Path) -> None:
    path.write_bytes(b"not a png")


def empty_png(path: Path) -> None:
    path.write_bytes(b"")


def truncated_png(path: Path) -> None:
    path.write_bytes(path.read_bytes()[:40])


def half_png(path: Path) -> None:
    data = path.read_bytes()
    path.write_bytes(data[: len(data) // 2])


def no_end_png(path: Path) -> None:
    path.write_bytes(path.read_bytes()[:-12])


def flipped_byte_png(path: Path) -> None:
    data = bytearray(path.read_bytes())
    data[len(data) // 2] ^= 0xFF
    path.write_bytes(bytes(data))


DAMAGE = [
    corrupt_details,
    details_without_score,
    missing_details,
    missing_png,
    garbage_png,
    empty_png,
    truncated_png,
    half_png,
    no_end_png,
    flipped_byte_png,
]


@pytest.mark.parametrize("damage", DAMAGE)
def test_a_damaged_image_is_dropped_and_the_others_kept(outputs: Path, damage):
    run_id = make_run(80, 30)
    damage(outputs / run_id / "000.png")

    run = storage.read_run(run_id)

    assert [image["id"] for image in run["images"]] == ["001"]
    assert listed_ids() == [run_id]
    with pytest.raises(storage.NotFoundError):
        storage.image_path(run_id, "000")


@pytest.mark.parametrize("damage", DAMAGE)
def test_a_run_whose_only_image_is_damaged_is_not_listed(outputs: Path, damage):
    good = make_run(50)
    bad = make_run(60)
    damage(outputs / bad / "000.png")

    assert listed_ids() == [good]


def png_chunk(kind: bytes, data: bytes) -> bytes:
    checksum = zlib.crc32(kind + data)
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", checksum)


def write_oversized_png(path: Path) -> None:
    """A PNG with a valid header that declares 20000x20000 pixels and holds none."""
    header = struct.pack(">IIBBBBB", 20000, 20000, 8, 2, 0, 0, 0)
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", header) + png_chunk(b"IEND", b"")
    )


def test_a_png_over_the_size_limit_is_dropped_and_the_good_run_kept(outputs: Path):
    good = make_run(50)
    bad = make_run(60)
    write_oversized_png(outputs / bad / "000.png")

    assert listed_ids() == [good]
    assert storage.read_run(bad)["images"] == []
    with pytest.raises(storage.NotFoundError):
        storage.image_path(bad, "000")


def test_leftover_temporary_files_are_ignored(outputs: Path):
    run_id = make_run(50)
    (outputs / run_id / ".001.png.tmp").write_bytes(b"half")
    (outputs / run_id / ".001.json.tmp").write_bytes(b"{")

    assert [image["id"] for image in storage.read_run(run_id)["images"]] == ["000"]


def test_a_report_that_cannot_be_stored_leaves_no_file(outputs: Path):
    run_id = make_run()

    with pytest.raises(TypeError):
        storage.save_image(run_id, "000", picture(), 1, PARAMETERS, {"score": object()}, 1.0)

    assert [path.name for path in (outputs / run_id).iterdir()] == ["run.json"]


def test_content_that_cannot_be_stored_creates_no_folder(outputs: Path):
    with pytest.raises(UnicodeEncodeError):
        storage.create_run("\ud800", "y", 1, PARAMETERS)

    assert not outputs.exists()


def test_saving_into_a_run_that_does_not_exist_is_refused(outputs: Path):
    with pytest.raises(storage.NotFoundError):
        storage.save_image(
            "20260101-000000-abcdef", "000", picture(), 1, PARAMETERS, report(1), 1.0
        )

    assert not (outputs / "20260101-000000-abcdef").exists()


BAD_RUN_IDS = [
    "..",
    "../..",
    "../secret",
    "/etc",
    "a/b",
    "20260101-000000-abcdef/..",
    "20260101-000000-abcdef\n",
    "20260101-000000-ABCDEF",
    "",
]
BAD_IMAGE_IDS = ["..", "../run", "../../etc/passwd", "/etc/passwd", "000/..", "000\n", "run", ""]


@pytest.mark.parametrize("run_id", BAD_RUN_IDS)
def test_a_bad_run_id_is_refused(run_id: str):
    with pytest.raises(storage.InvalidIdError):
        storage.read_run(run_id)
    with pytest.raises(storage.InvalidIdError):
        storage.image_path(run_id, "000")
    with pytest.raises(storage.InvalidIdError):
        storage.save_image(run_id, "000", picture(), 1, PARAMETERS, report(1), 1.0)


@pytest.mark.parametrize("image_id", BAD_IMAGE_IDS)
def test_a_bad_image_id_is_refused(outputs: Path, image_id: str):
    run_id = make_run(50)
    before = sorted(path.name for path in outputs.rglob("*"))

    with pytest.raises(storage.InvalidIdError):
        storage.image_path(run_id, image_id)
    with pytest.raises(storage.InvalidIdError):
        storage.save_image(run_id, image_id, picture(), 1, PARAMETERS, report(1), 1.0)

    assert sorted(path.name for path in outputs.rglob("*")) == before


def test_traversal_cannot_reach_a_png_outside_the_run(outputs: Path):
    run_id = make_run(50)
    secret = outputs.parent / "secret.png"
    picture().save(secret)

    with pytest.raises(storage.InvalidIdError):
        storage.image_path(run_id, "../../secret")


def test_unknown_run_and_image_are_not_found():
    run_id = make_run(50)

    with pytest.raises(storage.NotFoundError):
        storage.read_run("20260101-000000-abcdef")
    with pytest.raises(storage.NotFoundError):
        storage.image_path("20260101-000000-abcdef", "000")
    with pytest.raises(storage.NotFoundError):
        storage.image_path(run_id, "007")


@dataclass(frozen=True)
class FakeParams:
    steps: int = 30


@dataclass(frozen=True)
class FakeReport:
    def to_dict(self) -> dict:
        return report(70)


def test_a_run_saved_by_qr_try_can_be_read():
    path = cli.save_try(picture(), "content", "prompt", 7, FakeParams(), FakeReport(), 2.0)

    run_id = path.parent.name
    run = storage.read_run(run_id)

    assert run["content"] == "content"
    assert [image["seed"] for image in run["images"]] == [7]
    assert run["images"][0]["report"] == report(70)
    assert storage.image_path(run_id, "000") == path
    assert listed_ids() == [run_id]
