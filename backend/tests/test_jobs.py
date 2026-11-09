"""Tests for the job queue, with a fake generator and a fake scorer: no GPU."""

import json
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from PIL import Image

from qrimage import config, jobs, storage
from qrimage.generation.generate import GenerationCancelled, GenerationParams
from qrimage.jobs import JobManager
from qrimage.qr import build_qr

CONTENT = "https://example.com"
WAIT = 10


@dataclass
class FakeReport:
    score: int = 80

    def to_dict(self) -> dict:
        return {
            "score": self.score,
            "successful_reads": self.score,
            "total_reads": 100,
            "expected": CONTENT,
            "conditions": [],
        }


def fake_scorer(image: Image.Image, expected: str) -> FakeReport:
    return FakeReport()


@dataclass
class FakeGenerator:
    """Runs a few fake steps. `calls` holds what each image was asked for."""

    steps: int = 2
    delay: float = 0
    calls: list = field(default_factory=list)
    running: int = 0
    most_running: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock)

    def __call__(self, pipeline, spec, prompt, seed, params, on_step, cancel) -> Image.Image:
        with self.lock:
            self.calls.append({"prompt": prompt, "seed": seed, "spec": spec, "params": params})
            self.running += 1
            self.most_running = max(self.most_running, self.running)
        try:
            for step in range(1, self.steps + 1):
                time.sleep(self.delay)
                on_step(step, self.steps)
            return Image.new("RGB", (32, 32), (10, 200, 30))
        finally:
            with self.lock:
                self.running -= 1


@pytest.fixture(autouse=True)
def outputs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "outputs"
    monkeypatch.setattr(config, "OUTPUTS_DIR", folder)
    return folder


@pytest.fixture
def make_manager():
    managers = []

    def make(generator=None, scorer=fake_scorer, pipeline_loader=lambda: "pipeline") -> JobManager:
        manager = JobManager(generator or FakeGenerator(), scorer, pipeline_loader)
        managers.append(manager)
        return manager

    yield make
    for manager in managers:
        manager.shutdown()


def collect(job: jobs.Job, stop_at: str | None = None) -> list[dict]:
    """Read a job's events until its last one, or `stop_at`, failing rather than hanging."""
    deadline = time.monotonic() + WAIT
    events: list[dict] = []
    while time.monotonic() < deadline:
        events += job.read_events(len(events), timeout=0.05)
        if events and events[-1]["type"] in {"job_done", "job_cancelled", "job_error"}:
            return events
        if stop_at and any(event["type"] == stop_at for event in events):
            return events
    raise AssertionError(f"no end of job within {WAIT} s, got {events}")


def types(events: list[dict]) -> list[str]:
    return [event["type"] for event in events]


def of_type(events: list[dict], name: str) -> list[dict]:
    return [event for event in events if event["type"] == name]


# Events


def test_a_batch_sends_the_events_in_the_documented_form(make_manager):
    manager = make_manager(FakeGenerator(steps=2))

    job = manager.submit(CONTENT, "a forest", 2)
    events = collect(job)

    assert events[0] == {"type": "job_started", "total": 2}
    assert events[-1] == {"type": "job_done"}
    assert sorted(types(events)) == sorted(
        ["job_started", "progress", "progress", "progress", "progress"]
        + ["image_ready", "image_ready", "job_done"]
    )
    assert of_type(events, "progress") == [
        {"type": "progress", "image_index": 0, "step": 1, "total_steps": 2},
        {"type": "progress", "image_index": 0, "step": 2, "total_steps": 2},
        {"type": "progress", "image_index": 1, "step": 1, "total_steps": 2},
        {"type": "progress", "image_index": 1, "step": 2, "total_steps": 2},
    ]
    json.dumps(events)


def test_image_ready_holds_the_documented_fields_and_the_run_is_stored(make_manager):
    manager = make_manager()

    job = manager.submit(CONTENT, "a forest", 2, seed=7)
    ready = of_type(collect(job), "image_ready")

    assert [event["image"]["id"] for event in ready] == ["000", "001"]
    image = ready[0]["image"]
    assert image["run_id"] == job.run_id
    assert image["url"] == f"/api/runs/{job.run_id}/images/000/file"
    assert image["score"] == 80
    assert image["report"] == FakeReport().to_dict()
    assert image["seed"] == 7
    assert image["improved_from"] is None

    run = storage.read_run(job.run_id)
    assert run["content"] == CONTENT
    assert run["prompt"] == "a forest"
    assert run["count"] == 2
    assert [saved["id"] for saved in run["images"]] == ["000", "001"]
    assert storage.image_path(job.run_id, "001").is_file()


def test_events_blocks_and_yields_until_the_last_event(make_manager):
    manager = make_manager(FakeGenerator(delay=0.01))

    job = manager.submit(CONTENT, "a forest", 1)
    events = list(job.events())

    assert events[0]["type"] == "job_started"
    assert events[-1]["type"] == "job_done"
    assert job.finished


def test_a_late_reader_gets_every_event(make_manager):
    manager = make_manager()
    job = manager.submit(CONTENT, "a forest", 1)
    first_read = collect(job)

    assert job.read_events() == first_read
    assert list(job.events()) == first_read


def test_read_events_returns_nothing_when_the_wait_times_out(make_manager):
    release = threading.Event()

    def blocked(pipeline, spec, prompt, seed, params, on_step, cancel):
        release.wait(WAIT)
        return Image.new("RGB", (8, 8))

    manager = make_manager(blocked)
    job = manager.submit(CONTENT, "a forest", 1)
    seen = len(collect(job, stop_at="job_started"))

    assert job.read_events(seen, timeout=0.01) == []
    release.set()


def test_the_seeds_follow_the_given_seed_and_wrap_around(make_manager):
    generator = FakeGenerator()
    manager = make_manager(generator)

    collect(manager.submit(CONTENT, "a forest", 2, seed=2**32 - 1))

    assert [call["seed"] for call in generator.calls] == [2**32 - 1, 0]


def test_without_a_seed_each_image_gets_its_own(make_manager):
    generator = FakeGenerator()
    manager = make_manager(generator)

    collect(manager.submit(CONTENT, "a forest", 3))

    assert len({call["seed"] for call in generator.calls}) == 3


def test_the_request_reaches_the_generator_and_the_run(make_manager):
    generator = FakeGenerator()
    manager = make_manager(generator)
    params = GenerationParams(steps=5, guidance_scale=6.0)

    job = manager.submit(CONTENT, "a forest", 1, params=params, ec="Q")
    collect(job)

    call = generator.calls[0]
    assert call["prompt"] == "a forest"
    assert call["params"] == params
    assert call["spec"].ec == "Q"
    assert storage.read_run(job.run_id)["parameters"]["steps"] == 5
    assert storage.read_run(job.run_id)["parameters"]["ec"] == "Q"


def test_the_duration_is_stored_with_the_image(make_manager):
    manager = make_manager(FakeGenerator(steps=2, delay=0.05))

    job = manager.submit(CONTENT, "a forest", 1)
    collect(job)

    assert storage.read_run(job.run_id)["images"][0]["duration_seconds"] >= 0.05


# Bad input


@pytest.mark.parametrize(
    "arguments",
    [
        {"content": CONTENT, "prompt": "   ", "count": 1},
        {"content": CONTENT, "prompt": "a forest", "count": 0},
        {"content": CONTENT, "prompt": "a forest", "count": 1, "seed": -1},
        {"content": CONTENT, "prompt": "a forest", "count": 1, "seed": 2**32},
        {"content": "", "prompt": "a forest", "count": 1},
        {"content": "x" * 5000, "prompt": "a forest", "count": 1},
        {"content": CONTENT, "prompt": "a forest", "count": 1, "ec": "Z"},
        {"content": CONTENT, "prompt": "a forest", "count": 1, "params": GenerationParams(steps=0)},
    ],
)
def test_bad_input_is_refused_before_anything_is_created(make_manager, outputs, arguments):
    generator = FakeGenerator()
    manager = make_manager(generator)

    with pytest.raises(ValueError):
        manager.submit(**arguments)

    assert not outputs.exists() or list(outputs.iterdir()) == []
    assert generator.calls == []


def test_an_unknown_job_is_not_found(make_manager):
    manager = make_manager()

    with pytest.raises(storage.NotFoundError):
        manager.get("nope")
    with pytest.raises(storage.NotFoundError):
        manager.cancel("nope")


def test_submitting_after_shutdown_is_refused(make_manager):
    manager = make_manager()
    manager.shutdown()

    with pytest.raises(RuntimeError):
        manager.submit(CONTENT, "a forest", 1)


# One job at a time


def test_two_jobs_never_run_at_the_same_time(make_manager):
    generator = FakeGenerator(steps=3, delay=0.02)
    manager = make_manager(generator)

    submitted = [manager.submit(CONTENT, f"prompt {n}", 2) for n in range(3)]
    for job in submitted:
        assert collect(job)[-1]["type"] == "job_done"

    assert generator.most_running == 1
    assert [call["prompt"] for call in generator.calls] == [
        "prompt 0",
        "prompt 0",
        "prompt 1",
        "prompt 1",
        "prompt 2",
        "prompt 2",
    ]


def test_a_queued_job_waits_without_any_event(make_manager):
    release = threading.Event()

    def blocked(pipeline, spec, prompt, seed, params, on_step, cancel):
        release.wait(WAIT)
        return Image.new("RGB", (8, 8))

    manager = make_manager(blocked)
    first = manager.submit(CONTENT, "first", 1)
    collect(first, stop_at="job_started")

    second = manager.submit(CONTENT, "second", 1)

    assert second.read_events(timeout=0.1) == []
    release.set()
    assert collect(first)[-1]["type"] == "job_done"
    assert collect(second)[-1]["type"] == "job_done"


# Cancelling


def test_cancelling_keeps_finished_images_and_sends_job_cancelled(make_manager):
    second_started = threading.Event()
    finished: list[int] = []

    def generator(pipeline, spec, prompt, seed, params, on_step, cancel):
        on_step(1, 2)
        if len(finished) == 1:
            second_started.set()
            assert cancel.wait(WAIT)
            on_step(2, 2)
            raise GenerationCancelled
        finished.append(seed)
        on_step(2, 2)
        return Image.new("RGB", (32, 32))

    manager = make_manager(generator)

    job = manager.submit(CONTENT, "a forest", 3)
    assert second_started.wait(WAIT)
    assert manager.cancel(job.id) is True
    events = collect(job)

    assert events[-1] == {"type": "job_cancelled"}
    assert types(events).count("job_cancelled") == 1
    assert [event["image"]["id"] for event in of_type(events, "image_ready")] == ["000"]
    assert "job_done" not in types(events)
    assert [image["id"] for image in storage.read_run(job.run_id)["images"]] == ["000"]


def test_cancelling_stops_a_generator_that_ignores_the_signal(make_manager):
    generator = FakeGenerator(steps=1, delay=0.05)
    manager = make_manager(generator)

    job = manager.submit(CONTENT, "a forest", 20)
    collect(job, stop_at="image_ready")
    manager.cancel(job.id)
    events = collect(job)

    assert events[-1] == {"type": "job_cancelled"}
    assert len(generator.calls) < 20
    assert len(of_type(events, "image_ready")) == len(generator.calls)


def test_an_image_that_finishes_during_the_cancel_is_kept(make_manager):
    def generator(pipeline, spec, prompt, seed, params, on_step, cancel):
        assert cancel.wait(WAIT)
        return Image.new("RGB", (32, 32))

    manager = make_manager(generator)
    job = manager.submit(CONTENT, "a forest", 2)
    collect(job, stop_at="job_started")

    manager.cancel(job.id)
    events = collect(job)

    assert types(events) == ["job_started", "image_ready", "job_cancelled"]


def test_cancelling_a_queued_job_ends_it_at_once_and_it_never_runs(make_manager):
    release = threading.Event()
    prompts: list[str] = []

    def generator(pipeline, spec, prompt, seed, params, on_step, cancel):
        prompts.append(prompt)
        release.wait(WAIT)
        return Image.new("RGB", (8, 8))

    manager = make_manager(generator)
    first = manager.submit(CONTENT, "first", 1)
    collect(first, stop_at="job_started")
    queued = manager.submit(CONTENT, "queued", 1)
    last = manager.submit(CONTENT, "last", 1)

    assert manager.cancel(queued.id) is True

    assert collect(queued) == [{"type": "job_cancelled"}]
    release.set()
    assert collect(first)[-1]["type"] == "job_done"
    assert collect(last)[-1]["type"] == "job_done"
    assert prompts == ["first", "last"]


def test_cancelling_a_finished_job_changes_nothing(make_manager):
    manager = make_manager()
    job = manager.submit(CONTENT, "a forest", 1)
    events = collect(job)

    assert manager.cancel(job.id) is False
    assert job.read_events() == events
    assert events[-1]["type"] == "job_done"


# Errors


def test_an_error_in_one_image_sends_job_error_and_the_worker_survives(make_manager):
    good = FakeGenerator(steps=1)

    def generator(pipeline, spec, prompt, seed, params, on_step, cancel):
        if prompt == "broken" and len(good.calls) == 1:
            raise RuntimeError("MPS backend out of memory")
        return good(pipeline, spec, prompt, seed, params, on_step, cancel)

    manager = make_manager(generator)

    broken = manager.submit(CONTENT, "broken", 3)
    events = collect(broken)

    assert events[-1] == {"type": "job_error", "message": "MPS backend out of memory"}
    assert [event["image"]["id"] for event in of_type(events, "image_ready")] == ["000"]
    assert [image["id"] for image in storage.read_run(broken.run_id)["images"]] == ["000"]

    after = manager.submit(CONTENT, "after", 1)
    assert collect(after)[-1]["type"] == "job_done"
    assert manager._gpu_thread.is_alive()
    assert manager._scoring_thread.is_alive()


def test_an_error_without_a_message_still_says_something(make_manager):
    def generator(*arguments):
        raise MemoryError

    manager = make_manager(generator)

    events = collect(manager.submit(CONTENT, "a forest", 1))

    assert events[-1] == {"type": "job_error", "message": "MemoryError"}


def test_a_scoring_error_sends_job_error_and_stops_the_batch(make_manager):
    generator = FakeGenerator(steps=1, delay=0.02)

    def scorer(image, expected):
        raise ValueError("reader exploded")

    manager = make_manager(generator, scorer=scorer)

    job = manager.submit(CONTENT, "a forest", 20)
    events = collect(job)

    assert events[-1] == {"type": "job_error", "message": "reader exploded"}
    assert types(events).count("job_error") == 1
    assert "image_ready" not in types(events)
    assert len(generator.calls) < 20

    # The scoring thread survives and still ends the next job.
    assert collect(manager.submit(CONTENT, "a forest", 1))[-1]["type"] == "job_error"
    assert manager._scoring_thread.is_alive()


def test_a_failed_pipeline_load_is_a_job_error_and_is_tried_again(make_manager):
    attempts: list[int] = []

    def loader():
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("Models missing")
        return "pipeline"

    generator = FakeGenerator(steps=1)
    manager = make_manager(generator, pipeline_loader=loader)

    first = collect(manager.submit(CONTENT, "a forest", 1))
    second = collect(manager.submit(CONTENT, "a forest", 1))
    third = collect(manager.submit(CONTENT, "a forest", 1))

    assert types(first) == ["job_started", "job_error"]
    assert first[-1]["message"] == "Models missing"
    assert second[-1]["type"] == "job_done"
    assert third[-1]["type"] == "job_done"
    assert len(attempts) == 2


# Threads


def test_the_pipeline_is_loaded_on_the_gpu_thread_and_given_to_the_generator(make_manager):
    seen = {}

    def loader():
        seen["loader_thread"] = threading.current_thread()
        return "the pipeline"

    def generator(pipeline, spec, prompt, seed, params, on_step, cancel):
        seen["pipeline"] = pipeline
        seen["generator_thread"] = threading.current_thread()
        return Image.new("RGB", (8, 8))

    manager = make_manager(generator, pipeline_loader=loader)
    collect(manager.submit(CONTENT, "a forest", 1))

    assert seen["pipeline"] == "the pipeline"
    assert seen["loader_thread"] is seen["generator_thread"] is manager._gpu_thread


def test_scoring_runs_off_the_gpu_thread_and_never_blocks_generation(make_manager):
    release_scorer = threading.Event()
    scorer_threads = []

    def scorer(image, expected):
        scorer_threads.append(threading.current_thread())
        assert release_scorer.wait(WAIT)
        return FakeReport()

    generator = FakeGenerator(steps=1)
    manager = make_manager(generator, scorer=scorer)

    job = manager.submit(CONTENT, "a forest", 3)
    deadline = time.monotonic() + WAIT
    while len(generator.calls) < 3 and time.monotonic() < deadline:
        time.sleep(0.01)

    # Every image generated while the first one is still being scored.
    assert len(generator.calls) == 3
    assert "image_ready" not in types(job.read_events())
    assert not job.finished

    release_scorer.set()
    events = collect(job)

    assert [event["image"]["id"] for event in of_type(events, "image_ready")] == [
        "000",
        "001",
        "002",
    ]
    assert events[-1]["type"] == "job_done"
    assert set(scorer_threads) == {manager._scoring_thread}
    assert manager._scoring_thread is not manager._gpu_thread


def test_the_real_scorer_gives_100_to_a_classic_qr_code_through_a_job(make_manager):
    def generator(pipeline, spec, prompt, seed, params, on_step, cancel):
        return build_qr(CONTENT).image.convert("RGB")

    manager = make_manager(generator, scorer=jobs._score_image)

    events = collect(manager.submit(CONTENT, "a forest", 1))

    assert of_type(events, "image_ready")[0]["image"]["score"] == 100
    assert events[-1]["type"] == "job_done"


def test_shutdown_stops_a_running_job_and_both_threads(make_manager):
    def generator(pipeline, spec, prompt, seed, params, on_step, cancel):
        assert cancel.wait(WAIT)
        raise GenerationCancelled

    manager = make_manager(generator)
    job = manager.submit(CONTENT, "a forest", 2)
    collect(job, stop_at="job_started")

    manager.shutdown()

    assert job.finished
    assert job.read_events()[-1] == {"type": "job_cancelled"}
    assert not manager._gpu_thread.is_alive()
    assert not manager._scoring_thread.is_alive()


# RAM presets


@pytest.mark.parametrize(
    ("ram", "name", "precision"),
    [
        (16, "16 GB", "float16"),
        (24, "16 GB", "float16"),
        (31.9, "16 GB", "float16"),
        (32, "32 GB", "float32"),
        (64, "32 GB", "float32"),
        (128, "32 GB", "float32"),
    ],
)
def test_the_preset_follows_the_ram(ram, name, precision):
    preset = config.preset_for_ram(ram)

    assert preset.name == name
    assert preset.precision == precision


@pytest.mark.parametrize("ram", [0, 8, 15.9])
def test_less_than_16_gb_is_refused(ram):
    with pytest.raises(ValueError, match="at least 16 GB"):
        config.preset_for_ram(ram)


def test_every_preset_limits_the_gpu_memory():
    assert config.RAM_PRESETS[0].min_ram_gib == 16
    for preset in config.RAM_PRESETS:
        # 0 would remove the limit; above 1 goes past Metal's recommended size.
        assert 0 < preset.mps_memory_fraction <= 1
        assert preset.precision in ("float32", "float16")


def test_the_ram_of_this_mac_is_read():
    # Every Mac this tool supports has at least 16 GB.
    assert config.total_ram_gib() >= 16


def test_the_memory_limit_is_set_before_the_models_load(monkeypatch):
    import torch

    from qrimage.generation import models

    order: list[tuple] = []
    monkeypatch.setattr(config, "total_ram_gib", lambda: 16.0)
    monkeypatch.setattr(
        torch.mps, "set_per_process_memory_fraction", lambda value: order.append(("limit", value))
    )

    def fake_load(precision):
        order.append(("load", precision))
        return "pipeline"

    monkeypatch.setattr(models, "load_pipeline", fake_load)

    assert jobs.load_limited_pipeline() == "pipeline"
    assert order == [("limit", 0.9), ("load", "float16")]


def test_too_little_ram_ends_the_job_with_a_clear_error(make_manager, monkeypatch):
    monkeypatch.setattr(config, "total_ram_gib", lambda: 8.0)
    manager = make_manager(pipeline_loader=jobs.load_limited_pipeline)

    events = collect(manager.submit(CONTENT, "a forest", 1))

    assert events[-1]["type"] == "job_error"
    assert "at least 16 GB" in events[-1]["message"]
