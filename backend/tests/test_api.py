"""Tests for the HTTP API, on a real local server through httpx, with fakes for the GPU work."""

import json
import socket
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import httpx
import pytest
import uvicorn
from PIL import Image

from qrimage import api, config, storage
from qrimage.generation.generate import GenerationCancelled
from qrimage.jobs import JobManager

CONTENT = "https://example.com"
WAIT = 10
FRONTEND = "http://127.0.0.1:3765"
BODY = {"content": CONTENT, "prompt": "a forest", "count": 2}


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


@dataclass
class FakeGenerator:
    calls: list = field(default_factory=list)

    def __call__(self, pipeline, spec, prompt, seed, params, on_step, cancel) -> Image.Image:
        self.calls.append({"prompt": prompt, "seed": seed, "spec": spec, "params": params})
        on_step(1, 2)
        on_step(2, 2)
        return Image.new("RGB", (spec.canvas, spec.canvas), (len(self.calls), 200, 30))


def rising_scorer() -> Callable:
    """Score each image higher than the last, so the best is the newest."""
    scores = iter(range(10, 100, 10))
    return lambda image, expected: FakeReport(next(scores))


def fake_improver(pipeline, spec, image, params, on_step, cancel) -> Image.Image:
    on_step(1, params.iterations)
    return Image.new("RGB", image.size, (1, 2, 3))


@pytest.fixture(autouse=True)
def outputs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "outputs"
    monkeypatch.setattr(config, "OUTPUTS_DIR", folder)
    return folder


def no_download(on_progress=None) -> None:
    raise AssertionError("a test must never start the real download")


@pytest.fixture
def start():
    """Start the API on a free local port and return an httpx client for it."""
    servers: list[uvicorn.Server] = []
    threads: list[threading.Thread] = []
    clients: list[httpx.Client] = []

    def run(
        generator=None,
        scorer=None,
        improver=fake_improver,
        models_ready=lambda: True,
        download_models=no_download,
    ) -> httpx.Client:
        manager = JobManager(
            generator or FakeGenerator(),
            scorer or (lambda image, expected: FakeReport()),
            lambda: "pipeline",
            improver,
        )
        app = api.create_app(manager, models_ready, download_models)
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning"))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        deadline = time.monotonic() + WAIT
        while not server.started:
            assert time.monotonic() < deadline, "the server did not start"
            time.sleep(0.01)
        port = server.servers[0].sockets[0].getsockname()[1]
        client = httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=WAIT, trust_env=False)
        servers.append(server)
        threads.append(thread)
        clients.append(client)
        return client

    yield run
    for client in clients:
        client.close()
    for server in servers:
        server.should_exit = True
    for thread in threads:
        thread.join(WAIT)


def stream(client: httpx.Client, path: str) -> list[dict]:
    """Read a server-sent event stream to its end."""
    with client.stream("GET", path) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        return [
            json.loads(line.removeprefix("data: "))
            for line in response.iter_lines()
            if line.startswith("data: ")
        ]


def start_job(client: httpx.Client, **changes) -> dict:
    response = client.post("/api/jobs", json={**BODY, **changes})
    assert response.status_code == 200, response.text
    return response.json()


def finished_job(client: httpx.Client, **changes) -> dict:
    job = start_job(client, **changes)
    assert stream(client, f"/api/jobs/{job['job_id']}/events")[-1]["type"] == "job_done"
    return job


def types(events: list[dict]) -> list[str]:
    return [event["type"] for event in events]


# Jobs


def test_a_job_starts_and_streams_the_documented_events(start):
    client = start()

    job = start_job(client)
    events = stream(client, f"/api/jobs/{job['job_id']}/events")

    assert set(job) == {"job_id", "run_id"}
    assert events[0] == {"type": "job_started", "total": 2}
    assert events[-1] == {"type": "job_done"}
    assert types(events).count("progress") == 4
    assert types(events).count("image_ready") == 2
    image = next(event["image"] for event in events if event["type"] == "image_ready")
    assert image["run_id"] == job["run_id"]
    assert image["url"] == f"/api/runs/{job['run_id']}/images/000/file"


def test_events_are_unnamed_so_that_onmessage_receives_them(start):
    client = start()
    job = start_job(client, count=1)

    with client.stream("GET", f"/api/jobs/{job['job_id']}/events") as response:
        lines = list(response.iter_lines())

    assert any(line.startswith("data: ") for line in lines)
    assert not any(line.startswith("event:") for line in lines)


def test_events_arrive_while_the_job_is_still_running(start):
    release = threading.Event()

    def blocked(pipeline, spec, prompt, seed, params, on_step, cancel):
        on_step(1, 2)
        assert release.wait(WAIT)
        return Image.new("RGB", (32, 32))

    client = start(blocked)
    job = start_job(client, count=1)

    with client.stream("GET", f"/api/jobs/{job['job_id']}/events") as response:
        lines = response.iter_lines()
        data = (json.loads(line[6:]) for line in lines if line.startswith("data: "))
        assert next(data)["type"] == "job_started"
        assert next(data)["type"] == "progress"
        # Nothing has let the job finish yet: the two events came on their own.
        release.set()
        assert [event["type"] for event in data] == ["image_ready", "job_done"]


def test_advanced_options_reach_the_generator_and_the_run(start):
    generator = FakeGenerator()
    client = start(generator)

    job = finished_job(
        client,
        count=1,
        advanced={
            "steps": 5,
            "guidance_scale": 6.5,
            "controlnet_scale": 1.4,
            "negative_prompt": "dull",
            "seed": 42,
            "ec": "Q",
        },
    )

    call = generator.calls[0]
    assert call["seed"] == 42
    assert call["spec"].ec == "Q"
    assert (call["params"].steps, call["params"].guidance_scale) == (5, 6.5)
    assert (call["params"].controlnet_scale, call["params"].negative_prompt) == (1.4, "dull")
    assert client.get(f"/api/runs/{job['run_id']}").json()["parameters"]["ec"] == "Q"


def test_advanced_options_may_be_partial(start):
    generator = FakeGenerator()
    client = start(generator)

    finished_job(client, count=1, advanced={"steps": 7})

    assert generator.calls[0]["params"].steps == 7
    assert generator.calls[0]["params"].guidance_scale == config.GUIDANCE_SCALE
    assert generator.calls[0]["spec"].ec == "H"


def test_cancel_keeps_finished_images(start):
    second_started = threading.Event()
    finished: list[int] = []

    def generator(pipeline, spec, prompt, seed, params, on_step, cancel):
        if finished:
            second_started.set()
            assert cancel.wait(WAIT)
            raise GenerationCancelled
        finished.append(seed)
        return Image.new("RGB", (32, 32))

    client = start(generator)
    job = start_job(client, count=3)
    assert second_started.wait(WAIT)

    response = client.post(f"/api/jobs/{job['job_id']}/cancel")
    events = stream(client, f"/api/jobs/{job['job_id']}/events")

    assert response.status_code == 200
    assert response.json() == {"cancelled": True}
    assert events[-1] == {"type": "job_cancelled"}
    images = client.get(f"/api/runs/{job['run_id']}").json()["images"]
    assert [image["id"] for image in images] == ["000"]


def test_cancelling_a_finished_job_says_so(start):
    client = start()
    job = finished_job(client, count=1)

    assert client.post(f"/api/jobs/{job['job_id']}/cancel").json() == {"cancelled": False}


@pytest.mark.parametrize(
    ("method", "path"),
    [("GET", "/api/jobs/nope/events"), ("POST", "/api/jobs/nope/cancel")],
)
def test_an_unknown_job_is_404(start, method, path):
    response = start().request(method, path)

    assert response.status_code == 404
    assert "nope" in response.json()["detail"]


# Runs and images


def test_runs_are_listed_newest_first(start):
    client = start()
    assert client.get("/api/runs").json() == []

    first = finished_job(client, count=1, prompt="first")
    second = finished_job(client, count=1, prompt="second")

    assert [run["id"] for run in client.get("/api/runs").json()] == [
        second["run_id"],
        first["run_id"],
    ]


def test_a_run_has_its_images_sorted_by_score_best_first(start):
    client = start(scorer=rising_scorer())

    job = finished_job(client, count=3)
    run = client.get(f"/api/runs/{job['run_id']}").json()

    assert run["content"] == CONTENT
    assert run["prompt"] == "a forest"
    assert [(image["id"], image["score"]) for image in run["images"]] == [
        ("002", 30),
        ("001", 20),
        ("000", 10),
    ]


def test_the_image_file_is_the_stored_png(start):
    client = start()
    job = finished_job(client, count=1)
    url = f"/api/runs/{job['run_id']}/images/000/file"

    response = client.get(url)

    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert "content-disposition" not in response.headers
    assert response.content == storage.image_path(job["run_id"], "000").read_bytes()


def test_download_asks_the_browser_to_save_the_file(start):
    client = start()
    job = finished_job(client, count=1)

    response = client.get(f"/api/runs/{job['run_id']}/images/000/file", params={"download": 1})

    assert response.status_code == 200
    disposition = response.headers["content-disposition"]
    assert disposition.startswith("attachment")
    assert f"{job['run_id']}-000.png" in disposition
    assert response.content == storage.image_path(job["run_id"], "000").read_bytes()


def test_unknown_runs_and_images_are_404(start):
    client = start()
    job = finished_job(client, count=1)
    unknown_run = "20200101-000000-abcdef"

    assert client.get(f"/api/runs/{unknown_run}").status_code == 404
    assert client.get(f"/api/runs/{unknown_run}/images/000/file").status_code == 404
    assert client.get(f"/api/runs/{job['run_id']}/images/001/file").status_code == 404
    assert client.post(f"/api/runs/{job['run_id']}/images/001/improve").status_code == 404


# Improvement


def test_improving_saves_a_new_scored_version_and_keeps_the_original(start):
    client = start()
    job = finished_job(client, count=1)
    original = storage.image_path(job["run_id"], "000").read_bytes()

    response = client.post(f"/api/runs/{job['run_id']}/images/000/improve")
    events = stream(client, f"/api/jobs/{response.json()['job_id']}/events")

    assert response.status_code == 200
    assert set(response.json()) == {"job_id"}
    assert events[0] == {"type": "job_started", "total": 1}
    assert events[1] == {
        "type": "progress",
        "image_index": 0,
        "step": 1,
        "total_steps": config.SRMPGD_ITERATIONS,
    }
    assert events[-1] == {"type": "job_done"}
    improved = events[-2]["image"]
    assert improved["id"] == "000-improved"
    assert improved["improved_from"] == "000"
    assert storage.image_path(job["run_id"], "000").read_bytes() == original
    images = client.get(f"/api/runs/{job['run_id']}").json()["images"]
    assert {image["id"] for image in images} == {"000", "000-improved"}


def test_an_improvement_starts_from_the_image_and_the_code_of_its_run(start):
    seen = {}

    def improver(pipeline, spec, image, params, on_step, cancel):
        seen.update(spec=spec, image=image.copy())
        return image

    client = start(improver=improver)
    job = finished_job(client, count=1, advanced={"ec": "Q"})

    response = client.post(f"/api/runs/{job['run_id']}/images/000/improve")
    stream(client, f"/api/jobs/{response.json()['job_id']}/events")

    assert seen["spec"].ec == "Q"
    with Image.open(storage.image_path(job["run_id"], "000")) as stored:
        assert seen["image"].tobytes() == stored.convert("RGB").tobytes()


def test_an_improved_image_cannot_be_improved_again(start):
    client = start()
    job = finished_job(client, count=1)
    first = client.post(f"/api/runs/{job['run_id']}/images/000/improve").json()
    stream(client, f"/api/jobs/{first['job_id']}/events")

    response = client.post(f"/api/runs/{job['run_id']}/images/000-improved/improve")

    assert response.status_code == 400
    assert "already" in response.json()["detail"]


def test_improving_the_same_image_again_replaces_its_improved_version(start):
    client = start()
    job = finished_job(client, count=1)

    for _ in range(2):
        response = client.post(f"/api/runs/{job['run_id']}/images/000/improve")
        assert stream(client, f"/api/jobs/{response.json()['job_id']}/events")[-1] == {
            "type": "job_done"
        }

    images = client.get(f"/api/runs/{job['run_id']}").json()["images"]
    assert sorted(image["id"] for image in images) == ["000", "000-improved"]


IMPROVED_PIXEL = (1, 2, 3)


def score_by_pixel(improved: int, original: int = 40) -> Callable:
    """Score the output of `fake_improver` as `improved`, and anything else as `original`."""

    def scorer(image: Image.Image, expected: str) -> FakeReport:
        return FakeReport(improved if image.getpixel((0, 0)) == IMPROVED_PIXEL else original)

    return scorer


def improve_and_follow(client: httpx.Client, run_id: str, image_id: str = "000") -> list[dict]:
    response = client.post(f"/api/runs/{run_id}/images/{image_id}/improve")
    assert response.status_code == 200, response.text
    return stream(client, f"/api/jobs/{response.json()['job_id']}/events")


def stored_files(outputs: Path, run_id: str, image_id: str) -> dict[str, bytes]:
    return {
        path.name: path.read_bytes()
        for suffix in ("png", "json")
        if (path := outputs / run_id / f"{image_id}.{suffix}").exists()
    }


def test_the_improved_image_has_its_own_score_and_the_run_lists_both(start):
    client = start(scorer=score_by_pixel(improved=90))
    run_id = finished_job(client, count=1)["run_id"]

    events = improve_and_follow(client, run_id)

    sent = events[-2]["image"]
    assert sent["score"] == 90
    assert sent["report"]["score"] == 90
    assert sent["report"]["expected"] == CONTENT
    images = client.get(f"/api/runs/{run_id}").json()["images"]
    assert [(image["id"], image["score"]) for image in images] == [("000-improved", 90), ("000", 40)]
    assert [image["improved_from"] for image in images] == ["000", None]
    assert images[0]["report"] == sent["report"]
    assert images[1]["report"]["score"] == 40
    assert images[0]["url"] == f"/api/runs/{run_id}/images/000-improved/file"


def test_the_improved_file_is_the_result_of_the_improver(start):
    client = start()
    run_id = finished_job(client, count=1)["run_id"]

    improve_and_follow(client, run_id)

    response = client.get(f"/api/runs/{run_id}/images/000-improved/file")
    assert response.status_code == 200
    with Image.open(storage.image_path(run_id, "000-improved")) as stored:
        assert stored.getpixel((0, 0)) == IMPROVED_PIXEL


def test_an_improvement_that_scores_lower_is_listed_after_its_original(start):
    client = start(scorer=score_by_pixel(improved=10))
    run_id = finished_job(client, count=1)["run_id"]

    improve_and_follow(client, run_id)

    images = client.get(f"/api/runs/{run_id}").json()["images"]
    assert [image["id"] for image in images] == ["000", "000-improved"]


def test_the_improvement_records_its_parameters_and_duration(start):
    client = start()
    run_id = finished_job(client, count=1)["run_id"]

    improve_and_follow(client, run_id)

    images = {image["id"]: image for image in client.get(f"/api/runs/{run_id}").json()["images"]}
    improved, original = images["000-improved"], images["000"]
    assert improved["seed"] == original["seed"]
    assert improved["duration_seconds"] >= 0
    assert improved["parameters"]["improvement"] == {
        "iterations": config.SRMPGD_ITERATIONS,
        "learning_rate": config.SRMPGD_LEARNING_RATE,
        "scanning_weight": config.SRMPGD_SCANNING_WEIGHT,
    }
    assert "improvement" not in original["parameters"]


def test_improving_changes_neither_file_of_the_original(start, outputs):
    client = start(scorer=score_by_pixel(improved=90))
    run_id = finished_job(client, count=1)["run_id"]
    before = stored_files(outputs, run_id, "000")
    assert set(before) == {"000.png", "000.json"}

    improve_and_follow(client, run_id)
    improve_and_follow(client, run_id)

    assert stored_files(outputs, run_id, "000") == before


def test_improving_twice_keeps_only_the_newest_result(start, outputs):
    colours = iter([(10, 10, 10), (20, 20, 20)])

    def improver(pipeline, spec, image, params, on_step, cancel):
        return Image.new("RGB", image.size, next(colours))

    def scorer(image: Image.Image, expected: str) -> FakeReport:
        return FakeReport({(10, 10, 10): 50, (20, 20, 20): 70}.get(image.getpixel((0, 0)), 40))

    client = start(improver=improver, scorer=scorer)
    run_id = finished_job(client, count=1)["run_id"]

    improve_and_follow(client, run_id)
    assert client.get(f"/api/runs/{run_id}").json()["images"][0]["score"] == 50
    improve_and_follow(client, run_id)

    images = client.get(f"/api/runs/{run_id}").json()["images"]
    assert [(image["id"], image["score"]) for image in images] == [("000-improved", 70), ("000", 40)]
    with Image.open(storage.image_path(run_id, "000-improved")) as stored:
        assert stored.getpixel((0, 0)) == (20, 20, 20)
    assert sorted(path.name for path in (outputs / run_id).iterdir()) == [
        "000-improved.json",
        "000-improved.png",
        "000.json",
        "000.png",
        "run.json",
    ]


def stopping_improver(pipeline, spec, image, params, on_step, cancel):
    """Report a step, then wait for the cancel like the real one does at the end of an iteration."""
    on_step(1, params.iterations)
    assert cancel.wait(WAIT), "the job was not cancelled"
    raise GenerationCancelled


def cancel_improvement(client: httpx.Client, run_id: str) -> list[dict]:
    response = client.post(f"/api/runs/{run_id}/images/000/improve")
    job_id = response.json()["job_id"]
    deadline = time.monotonic() + WAIT
    with client.stream("GET", f"/api/jobs/{job_id}/events") as events:
        lines = events.iter_lines()
        received = []
        for line in lines:
            assert time.monotonic() < deadline, "the job did not end"
            if not line.startswith("data: "):
                continue
            received.append(json.loads(line.removeprefix("data: ")))
            if received[-1]["type"] == "progress":
                assert client.post(f"/api/jobs/{job_id}/cancel").json() == {"cancelled": True}
    return received


def test_a_cancelled_improvement_saves_nothing(start, outputs):
    client = start(improver=stopping_improver)
    run_id = finished_job(client, count=1)["run_id"]
    before = stored_files(outputs, run_id, "000")

    events = cancel_improvement(client, run_id)

    assert events[-1] == {"type": "job_cancelled"}
    assert not [event for event in events if event["type"] == "image_ready"]
    assert stored_files(outputs, run_id, "000-improved") == {}
    assert stored_files(outputs, run_id, "000") == before


def test_a_cancelled_improvement_leaves_the_earlier_one(start, outputs):
    improvers = iter([fake_improver, stopping_improver])
    client = start(
        improver=lambda *arguments: next(improvers)(*arguments),
        scorer=score_by_pixel(improved=90),
    )
    run_id = finished_job(client, count=1)["run_id"]
    improve_and_follow(client, run_id)
    before = stored_files(outputs, run_id, "000-improved")

    assert cancel_improvement(client, run_id)[-1] == {"type": "job_cancelled"}

    assert stored_files(outputs, run_id, "000-improved") == before
    assert client.get(f"/api/runs/{run_id}").json()["images"][0]["id"] == "000-improved"


def test_a_failed_improvement_is_a_job_error_and_keeps_the_original(start, outputs):
    def improver(pipeline, spec, image, params, on_step, cancel):
        raise RuntimeError("the GPU ran out of memory")

    client = start(improver=improver)
    run_id = finished_job(client, count=1)["run_id"]
    before = stored_files(outputs, run_id, "000")

    events = improve_and_follow(client, run_id)

    assert events[-1] == {"type": "job_error", "message": "the GPU ran out of memory"}
    assert stored_files(outputs, run_id, "000-improved") == {}
    assert stored_files(outputs, run_id, "000") == before


def test_an_image_of_the_wrong_size_is_refused_before_anything_is_queued(start, outputs):
    calls = []

    def improver(pipeline, spec, image, params, on_step, cancel):
        calls.append(image)
        return image

    client = start(improver=improver)
    run_id = storage.create_run(CONTENT, "old", 1, {})
    storage.save_image(run_id, "000", Image.new("RGB", (32, 32)), 1, {}, FakeReport().to_dict(), 1.0)

    response = client.post(f"/api/runs/{run_id}/images/000/improve")

    assert response.status_code == 400
    assert "pixels per side" in response.json()["detail"]
    assert calls == []
    assert stored_files(outputs, run_id, "000-improved") == {}


def test_an_improvement_waits_for_the_job_before_it(start):
    generating = threading.Event()
    release = threading.Event()
    started_during_generation = []

    def generator(pipeline, spec, prompt, seed, params, on_step, cancel):
        if prompt == "blocked":
            generating.set()
            release.wait(WAIT)
        return Image.new("RGB", (spec.canvas, spec.canvas), (9, 9, 9))

    def improver(pipeline, spec, image, params, on_step, cancel):
        started_during_generation.append(not release.is_set())
        return image

    client = start(generator=generator, improver=improver)
    run_id = finished_job(client, count=1)["run_id"]
    blocking = start_job(client, count=1, prompt="blocked")
    assert generating.wait(WAIT)

    improving = client.post(f"/api/runs/{run_id}/images/000/improve").json()
    time.sleep(0.2)
    release.set()

    assert stream(client, f"/api/jobs/{improving['job_id']}/events")[-1] == {"type": "job_done"}
    assert stream(client, f"/api/jobs/{blocking['job_id']}/events")[-1] == {"type": "job_done"}
    assert started_during_generation == [False]


# Path traversal


@pytest.fixture
def secret(tmp_path: Path) -> Path:
    """A valid PNG and its JSON just outside the outputs folder."""
    image = tmp_path / "000.png"
    Image.new("RGB", (8, 8)).save(image)
    (tmp_path / "000.json").write_text("{}")
    return image


TRAVERSALS = [
    "..",
    "%2e%2e",
    "..%2f..",
    "%2e%2e%2f%2e%2e%2fetc",
    "..%5c..",
    "20200101-000000-abcdef%2f..",
    "20200101-000000-abcdef%00",
    "..%252f..",
    "000.png",
    "%2fetc%2fpasswd",
]


def assert_refused(response: httpx.Response) -> None:
    assert 400 <= response.status_code < 500, response.status_code
    assert response.headers["content-type"] != "image/png"


@pytest.mark.parametrize("bad", TRAVERSALS)
def test_a_traversal_in_a_run_id_is_refused(start, secret, bad):
    client = start()

    assert_refused(client.get(f"/api/runs/{bad}"))
    assert_refused(client.get(f"/api/runs/{bad}/images/000/file"))
    assert_refused(client.post(f"/api/runs/{bad}/images/000/improve"))


@pytest.mark.parametrize("bad", TRAVERSALS)
def test_a_traversal_in_an_image_id_is_refused(start, secret, bad):
    client = start()
    job = finished_job(client, count=1)

    assert_refused(client.get(f"/api/runs/{job['run_id']}/images/{bad}/file"))
    assert_refused(client.post(f"/api/runs/{job['run_id']}/images/{bad}/improve"))


def test_a_malformed_id_is_a_400_with_a_message(start):
    client = start()

    response = client.get("/api/runs/%2e%2e")

    assert response.status_code == 400
    assert "invalid run id" in response.json()["detail"]


def test_a_traversal_sent_literally_on_the_socket_is_refused(start, secret):
    client = start()
    host, port = client.base_url.host, client.base_url.port

    # httpx would clean up the dots, so this request is written by hand.
    with socket.create_connection((host, port), timeout=WAIT) as connection:
        connection.sendall(
            b"GET /api/runs/../../000.png/images/000/file HTTP/1.1\r\n"
            b"Host: 127.0.0.1\r\nConnection: close\r\n\r\n"
        )
        received = b""
        while chunk := connection.recv(65536):
            received += chunk

    status = int(received.split(b" ", 2)[1])
    assert 400 <= status < 500
    assert b"image/png" not in received


# Limits


@pytest.mark.parametrize("count", [0, -1, config.MAX_COUNT + 1, 10_000])
def test_a_count_out_of_range_is_refused_clearly(start, outputs, count):
    generator = FakeGenerator()
    client = start(generator)

    response = client.post("/api/jobs", json={**BODY, "count": count})

    assert response.status_code == 400
    assert str(config.MAX_COUNT) in response.json()["detail"]
    assert not outputs.exists() or list(outputs.iterdir()) == []
    assert generator.calls == []


def test_the_largest_count_is_accepted(start):
    response = start().post("/api/jobs", json={**BODY, "count": config.MAX_COUNT})

    assert response.status_code == 200


def test_the_longest_content_at_the_canvas_limit_is_accepted(start):
    generator = FakeGenerator()
    client = start(generator)

    finished_job(client, count=1, content="x" * 58)

    assert generator.calls[0]["spec"].canvas <= config.MAX_CANVAS


@pytest.mark.parametrize("content", ["x" * 59, "x" * 300, "x" * 5000])
def test_content_whose_canvas_is_too_large_is_refused_clearly(start, outputs, content):
    generator = FakeGenerator()
    client = start(generator)

    response = client.post("/api/jobs", json={**BODY, "content": content})

    assert response.status_code == 400
    assert response.json()["detail"]
    assert not outputs.exists() or list(outputs.iterdir()) == []
    assert generator.calls == []


def test_the_canvas_limit_names_the_size_and_the_limit(start):
    response = start().post("/api/jobs", json={**BODY, "content": "x" * 59})

    detail = response.json()["detail"]
    assert "1024 px" in detail
    assert "1056 px" in detail


def test_the_canvas_limit_comes_from_the_config(start, monkeypatch):
    monkeypatch.setattr(config, "MAX_CANVAS", 512)
    client = start()

    response = client.post("/api/jobs", json=BODY)

    assert response.status_code == 400
    assert "512 px" in response.json()["detail"]


def test_a_lower_error_correction_allows_longer_content(start):
    client = start()
    content = "x" * 100

    assert client.post("/api/jobs", json={**BODY, "content": content}).status_code == 400
    response = client.post(
        "/api/jobs", json={**BODY, "content": content, "advanced": {"ec": "L"}}
    )
    assert response.status_code == 200


def test_the_default_limit_is_1024():
    assert config.MAX_CANVAS == 1024


def test_an_old_run_above_the_canvas_limit_cannot_be_improved(start, outputs):
    client = start()
    content = "x" * 59
    run_id = storage.create_run(content, "old", 1, {})
    storage.save_image(run_id, "000", Image.new("RGB", (32, 32)), 1, {}, FakeReport().to_dict(), 1.0)

    response = client.post(f"/api/runs/{run_id}/images/000/improve")

    assert response.status_code == 400
    assert "1024 px" in response.json()["detail"]


@pytest.mark.parametrize(
    "changes",
    [
        {"prompt": "   "},
        {"content": ""},
        {"advanced": {"seed": -1}},
        {"advanced": {"seed": 2**32}},
        {"advanced": {"steps": 0}},
        {"advanced": {"ec": "Z"}},
    ],
)
def test_a_refused_value_is_a_400_with_a_message(start, outputs, changes):
    response = start().post("/api/jobs", json={**BODY, **changes})

    assert response.status_code == 400
    assert isinstance(response.json()["detail"], str) and response.json()["detail"]
    assert not outputs.exists() or list(outputs.iterdir()) == []


@pytest.mark.parametrize(
    ("body", "named"),
    [
        ({"prompt": "a forest", "count": 1}, "content"),
        ({"content": CONTENT, "count": 1}, "prompt"),
        ({"content": CONTENT, "prompt": "a forest"}, "count"),
        ({**BODY, "count": "many"}, "count"),
        ({**BODY, "advanced": {"unknown": 1}}, "advanced.unknown"),
    ],
)
def test_a_malformed_body_is_a_422_naming_the_field(start, body, named):
    response = start().post("/api/jobs", json=body)

    assert response.status_code == 422
    assert named in response.json()["detail"]


# CORS


def test_the_frontend_origin_is_allowed(start):
    response = start().get("/api/runs", headers={"Origin": FRONTEND})

    assert response.headers["access-control-allow-origin"] == FRONTEND


def test_the_frontend_preflight_is_allowed(start):
    response = start().options(
        "/api/jobs",
        headers={
            "Origin": FRONTEND,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == FRONTEND


def test_the_event_stream_is_open_to_the_frontend(start):
    client = start()
    job = start_job(client, count=1)

    with client.stream(
        "GET", f"/api/jobs/{job['job_id']}/events", headers={"Origin": FRONTEND}
    ) as response:
        assert response.headers["access-control-allow-origin"] == FRONTEND


OTHER_ORIGINS = [
    "https://evil.example",
    "http://localhost:3765",
    "http://127.0.0.1:3000",
    "https://127.0.0.1:3765",
    "null",
]


@pytest.mark.parametrize("origin", OTHER_ORIGINS)
def test_another_origin_gets_no_permission(start, origin):
    response = start().get("/api/runs", headers={"Origin": origin})

    assert "access-control-allow-origin" not in response.headers


@pytest.mark.parametrize("origin", OTHER_ORIGINS)
def test_another_origin_fails_the_preflight(start, origin):
    response = start().options(
        "/api/jobs",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )

    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers


def test_a_cross_site_form_post_cannot_start_a_job(start, outputs):
    generator = FakeGenerator()
    client = start(generator)

    # A page on another site can send this without a preflight.
    response = client.post(
        "/api/jobs",
        content=json.dumps(BODY),
        headers={"Origin": "https://evil.example", "Content-Type": "text/plain"},
    )

    assert 400 <= response.status_code < 500
    assert not outputs.exists() or list(outputs.iterdir()) == []
    assert generator.calls == []


# System


def test_system_describes_this_mac(start):
    response = start().get("/api/system")

    assert response.status_code == 200
    system = response.json()
    assert system["ram_gib"] >= 16
    assert system["models_ready"] is True
    expected = config.preset_for_ram(config.total_ram_gib())
    assert system["preset"]["name"] == expected.name
    assert system["preset"]["precision"] == expected.precision
    assert system["seconds_per_image"] == config.SECONDS_PER_IMAGE[expected.precision]


def test_system_follows_the_ram_and_the_models(start, monkeypatch):
    monkeypatch.setattr(config, "total_ram_gib", lambda: 16.0)

    system = start(models_ready=lambda: False).get("/api/system").json()

    assert system["ram_gib"] == 16.0
    assert system["preset"]["name"] == "16 GB"
    assert system["preset"]["min_ram_gib"] == 16
    assert system["preset"]["mps_memory_fraction"] == 0.9
    assert system["seconds_per_image"] == 75.2
    assert system["models_ready"] is False


def test_system_says_when_the_ram_is_too_low(start, monkeypatch):
    monkeypatch.setattr(config, "total_ram_gib", lambda: 8.0)

    response = start().get("/api/system")

    assert response.status_code == 200
    assert response.json()["preset"] is None
    assert response.json()["seconds_per_image"] is None


def test_system_gives_the_form_defaults_and_the_limit(start, monkeypatch):
    monkeypatch.setattr(config, "total_ram_gib", lambda: 8.0)

    system = start().get("/api/system").json()

    assert system["defaults"] == {
        "steps": config.STEPS,
        "guidance_scale": config.GUIDANCE_SCALE,
        "controlnet_scale": config.CONTROLNET_SCALE,
        "negative_prompt": config.NEGATIVE_PROMPT,
        "ec": "H",
    }
    assert system["max_count"] == config.MAX_COUNT


# Setup


def test_setup_with_models_present_ends_at_once_without_downloading(start):
    assert stream(start(), "/api/setup/events") == [{"type": "job_done"}]


def test_setup_streams_the_download_then_ends(start):
    state = {"ready": False}

    def download(on_progress):
        on_progress(1, 4)
        on_progress(4, 4)
        state["ready"] = True

    client = start(models_ready=lambda: state["ready"], download_models=download)

    assert stream(client, "/api/setup/events") == [
        {"type": "download_progress", "downloaded_bytes": 1, "total_bytes": 4},
        {"type": "download_progress", "downloaded_bytes": 4, "total_bytes": 4},
        {"type": "job_done"},
    ]
    assert stream(client, "/api/setup/events") == [{"type": "job_done"}]


def test_a_failed_download_is_reported_and_can_be_retried(start):
    attempts: list[int] = []
    state = {"ready": False}

    def download(on_progress):
        attempts.append(1)
        if len(attempts) == 1:
            raise OSError("network lost")
        state["ready"] = True

    client = start(models_ready=lambda: state["ready"], download_models=download)

    assert stream(client, "/api/setup/events") == [{"type": "job_error", "message": "network lost"}]
    assert stream(client, "/api/setup/events") == [{"type": "job_done"}]
    assert len(attempts) == 2


def test_two_clients_follow_one_download(start):
    release = threading.Event()
    attempts: list[int] = []
    state = {"ready": False}

    def download(on_progress):
        attempts.append(1)
        on_progress(1, 2)
        assert release.wait(WAIT)
        state["ready"] = True

    client = start(models_ready=lambda: state["ready"], download_models=download)
    results: list[list[dict]] = []
    readers = [
        threading.Thread(target=lambda: results.append(stream(client, "/api/setup/events")))
        for _ in range(2)
    ]
    for reader in readers:
        reader.start()
    deadline = time.monotonic() + WAIT
    while not attempts and time.monotonic() < deadline:
        time.sleep(0.01)
    time.sleep(0.2)
    release.set()
    for reader in readers:
        reader.join(WAIT)

    assert len(attempts) == 1
    assert len(results) == 2
    assert all(result[-1] == {"type": "job_done"} for result in results)


# Binding


@pytest.mark.parametrize("host", ["0.0.0.0", "::", "localhost", "192.168.1.10", "", "127.0.0.2"])
def test_the_server_refuses_any_other_address(monkeypatch, host):
    calls: list = []
    monkeypatch.setattr(api.uvicorn, "run", lambda *args, **kwargs: calls.append(kwargs))

    with pytest.raises(ValueError, match="127.0.0.1"):
        api.serve(host=host)

    assert calls == []


def test_the_server_binds_to_the_documented_address(monkeypatch):
    calls: list = []
    monkeypatch.setattr(api.uvicorn, "run", lambda app, **kwargs: calls.append(kwargs))

    api.serve()

    assert calls == [{"host": "127.0.0.1", "port": 8765}]
    assert config.FRONTEND_ORIGIN == FRONTEND
