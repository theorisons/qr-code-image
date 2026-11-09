"""Tests for the ./qr demo command: fake generation for the fast ones, the real GPU for the last."""

import functools
import json
import subprocess
import threading
import time
from pathlib import Path

import pytest
from PIL import Image

from qrimage import cli, config, jobs, storage
from qrimage.generation import models

QR = Path(__file__).resolve().parents[2] / "qr"
EVENT_TYPES = {"job_started", "progress", "image_ready", "job_done", "job_cancelled", "job_error"}


class FakeReport:
    def to_dict(self) -> dict:
        return {"score": 75, "successful_reads": 18, "total_reads": 24, "expected": "x", "conditions": []}


def fake_generator(pipeline, spec, prompt, seed, params, on_step, cancel) -> Image.Image:
    on_step(1, 2)
    on_step(2, 2)
    return Image.new("RGB", (32, 32), (10, 200, 30))


def failing_generator(pipeline, spec, prompt, seed, params, on_step, cancel) -> Image.Image:
    raise RuntimeError("out of memory")


def use_generator(monkeypatch, generator) -> None:
    manager = functools.partial(
        jobs.JobManager,
        generator=generator,
        scorer=lambda image, expected: FakeReport(),
        pipeline_loader=object,
    )
    monkeypatch.setattr(jobs, "JobManager", manager)


@pytest.fixture
def outputs(tmp_path, monkeypatch) -> Path:
    folder = tmp_path / "outputs"
    monkeypatch.setattr(config, "OUTPUTS_DIR", folder)
    return folder


def event_lines(stdout: str) -> list[str]:
    return [line for line in stdout.splitlines() if line.split()[0] in EVENT_TYPES]


def test_demo_prints_events_in_order(outputs, monkeypatch, capsys):
    use_generator(monkeypatch, fake_generator)

    assert cli.main(["demo", "--count", "2"]) == 0

    lines = event_lines(capsys.readouterr().out)
    assert lines[0] == "job_started total=2"
    assert lines[-1] == "job_done"
    assert [line for line in lines if line.startswith("progress")] == [
        "progress image_index=0 step=1 total_steps=2",
        "progress image_index=0 step=2 total_steps=2",
        "progress image_index=1 step=1 total_steps=2",
        "progress image_index=1 step=2 total_steps=2",
    ]
    ready = [line for line in lines if line.startswith("image_ready")]
    assert [line.split()[1:3] for line in ready] == [["id=000", "score=75"], ["id=001", "score=75"]]


def test_demo_prints_the_run_folder_and_leaves_a_complete_run(outputs, monkeypatch, capsys):
    use_generator(monkeypatch, fake_generator)

    assert cli.main(["demo", "--count", "2"]) == 0

    first_line = capsys.readouterr().out.splitlines()[0]
    folder = Path(first_line.removeprefix("Run: "))
    assert folder.parent == outputs
    assert sorted(path.name for path in folder.iterdir()) == [
        "000.json",
        "000.png",
        "001.json",
        "001.png",
        "run.json",
    ]
    run = storage.read_run(folder.name)
    assert run["count"] == 2
    assert run["content"] == cli.DEMO_CONTENT
    assert run["prompt"] == cli.DEMO_PROMPT


def test_demo_makes_two_images_by_default(outputs, monkeypatch, capsys):
    use_generator(monkeypatch, fake_generator)

    assert cli.main(["demo"]) == 0

    assert "job_started total=2" in capsys.readouterr().out.splitlines()


def test_demo_honours_the_count(outputs, monkeypatch, capsys):
    use_generator(monkeypatch, fake_generator)

    assert cli.main(["demo", "--count", "3"]) == 0

    lines = event_lines(capsys.readouterr().out)
    assert lines[0] == "job_started total=3"
    assert len([line for line in lines if line.startswith("image_ready")]) == 3


@pytest.mark.parametrize("count", [0, -1, config.MAX_COUNT + 1])
def test_demo_refuses_a_bad_count_without_creating_a_run(outputs, monkeypatch, capsys, count):
    use_generator(monkeypatch, fake_generator)

    assert cli.main(["demo", "--count", str(count)]) == 1

    captured = capsys.readouterr()
    assert "qr demo:" in captured.err
    assert str(config.MAX_COUNT) in captured.err
    assert captured.out == ""
    assert not outputs.exists()


def test_demo_rejects_a_count_that_is_not_a_number(capsys):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["demo", "--count", "two"])

    assert stopped.value.code == 2
    assert "invalid int value" in capsys.readouterr().err


def test_demo_reports_a_failed_job_and_exits_with_an_error(outputs, monkeypatch, capsys):
    use_generator(monkeypatch, failing_generator)

    assert cli.main(["demo", "--count", "2"]) == 1

    lines = event_lines(capsys.readouterr().out)
    assert lines == ["job_started total=2", "job_error message=out of memory"]


class InterruptedJob:
    run_id = "20260101-000000-abcdef"

    def events(self):
        yield {"type": "job_started", "total": 2}
        raise KeyboardInterrupt


class RecordingManager:
    def __init__(self):
        self.shutdowns = 0

    def submit(self, content, prompt, count):
        return InterruptedJob()

    def shutdown(self):
        self.shutdowns += 1


def test_demo_interrupted_shuts_the_manager_down(outputs, monkeypatch, capsys):
    manager = RecordingManager()
    monkeypatch.setattr(jobs, "JobManager", lambda: manager)

    assert cli.main(["demo"]) == 130

    assert manager.shutdowns == 1
    assert "cancelled" in capsys.readouterr().err


@pytest.mark.parametrize(
    "event, line",
    [
        ({"type": "job_started", "total": 2}, "job_started total=2"),
        (
            {"type": "progress", "image_index": 1, "step": 3, "total_steps": 30},
            "progress image_index=1 step=3 total_steps=30",
        ),
        ({"type": "job_done"}, "job_done"),
        ({"type": "job_cancelled"}, "job_cancelled"),
        ({"type": "job_error", "message": "no memory"}, "job_error message=no memory"),
    ],
)
def test_format_event(event, line):
    assert cli.format_event(event) == line


def test_format_event_leaves_out_the_report():
    image = {"id": "000", "run_id": "r", "url": "u", "score": 75, "report": {"conditions": []}, "seed": 9}

    assert cli.format_event({"type": "image_ready", "image": image}) == "image_ready id=000 score=75 seed=9"


def test_launcher_passes_the_count_option():
    result = subprocess.run([str(QR), "demo", "--help"], capture_output=True, text=True, timeout=120)

    assert result.returncode == 0, result.stderr
    assert "usage: qr demo" in result.stdout
    assert "--count" in result.stdout


@pytest.mark.gpu
def test_gpu_demo_leaves_two_scored_images_in_outputs():
    """Runs the real launcher, so its run stays in outputs/, like any other demo."""
    assert models.models_ready(), f"Run download_models() first: weights missing from {config.MODELS_DIR}"
    runs_before = set(config.OUTPUTS_DIR.iterdir())

    process = subprocess.Popen([str(QR), "demo", "--count", "2"], stdout=subprocess.PIPE, text=True)
    watchdog = threading.Timer(1200, process.kill)
    watchdog.start()
    try:
        received = [(time.monotonic(), line.rstrip("\n")) for line in process.stdout]
        returncode = process.wait()
    finally:
        watchdog.cancel()
    assert returncode == 0, received[-5:]

    lines = [line for _, line in received]
    events = [line for line in lines if line.split() and line.split()[0] in EVENT_TYPES]
    steps = config.STEPS
    assert events[0] == "job_started total=2"
    assert events[-1] == "job_done"
    assert [line for line in events if line.startswith("progress")] == [
        f"progress image_index={index} step={step} total_steps={steps}"
        for index in range(2)
        for step in range(1, steps + 1)
    ]
    ready = [line.split()[1] for line in events if line.startswith("image_ready")]
    assert ready == ["id=000", "id=001"]

    # Printed as they come: the first step shows long before the end of the job.
    times = {}
    for arrival, line in received:
        times.setdefault(line.split()[0] if line.split() else "", arrival)
    assert times["job_done"] - times["progress"] > 30

    run_line = next(line for line in lines if line.startswith("Run: "))
    folder = Path(run_line.removeprefix("Run: "))
    assert folder.parent == config.OUTPUTS_DIR
    assert folder not in runs_before
    assert sorted(path.name for path in folder.iterdir()) == [
        "000.json",
        "000.png",
        "001.json",
        "001.png",
        "run.json",
    ]
    assert len(storage.read_run(folder.name)["images"]) == 2

    for stem in ("000", "001"):
        with Image.open(folder / f"{stem}.png") as image:
            assert image.width == image.height > 0
        report = json.loads((folder / f"{stem}.json").read_text())["report"]
        assert report["expected"] == cli.DEMO_CONTENT
        assert report["total_reads"] == 24
        assert report["score"] == round(100 * report["successful_reads"] / report["total_reads"])
        assert [condition["name"] for condition in report["conditions"]] == [
            "full",
            "half",
            "small",
            "blur",
            "jpeg",
            "rotate",
            "perspective",
            "low_contrast",
        ]
        statuses = {read["status"] for condition in report["conditions"] for read in condition["reads"]}
        assert statuses <= {"ok", "wrong_content", "not_found"}
