"""The fake backend of the frontend tests must behave like the real API.

Each test runs the same scenario against the real FastAPI app, with fakes only for
the GPU work, and against frontend/fake-backend/server.ts, then compares the two.
"""

import os
import shutil
import signal
import socket
import subprocess
import threading
import time
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from PIL import Image

from qrimage import config
from qrimage.generation.generate import GenerationCancelled
from qrimage.scoring.conditions import CONDITIONS
from qrimage.scoring.readers import READERS
from qrimage.scoring.score import ConditionReport, Read, ScoreReport
from test_api import outputs, start, stream  # noqa: F401  (pytest fixtures of the real API)

ROOT = Path(__file__).resolve().parents[2]
WAIT = 10
CONTENT = "https://example.com"
FRONTEND = config.FRONTEND_ORIGIN
BODY = {"content": CONTENT, "prompt": "a forest", "count": 2, "advanced": {"steps": 2, "seed": 7}}
UNKNOWN_RUN = "20260101-000000-abcdef"


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture(scope="module")
def fake_url() -> Iterator[str]:
    node = shutil.which("node")
    assert node, "node is needed to run the fake backend"
    port = free_port()
    process = subprocess.Popen(
        [node, "fake-backend/server.ts"],
        cwd=ROOT / "frontend",
        env={"FAKE_BACKEND_PORT": str(port), "PATH": ""},
        stdout=subprocess.DEVNULL,
        # `node` can be a version manager's shim that starts the real one as a child,
        # so the whole group has to be stopped.
        start_new_session=True,
    )
    url = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + WAIT
        while True:
            try:
                httpx.get(f"{url}/__fake/routes", trust_env=False).raise_for_status()
                break
            except httpx.TransportError:
                assert process.poll() is None, "the fake backend stopped"
                assert time.monotonic() < deadline, "the fake backend did not start"
                time.sleep(0.05)
        yield url
    finally:
        os.killpg(process.pid, signal.SIGTERM)
        process.wait(WAIT)


@pytest.fixture
def fake(fake_url: str) -> Iterator[httpx.Client]:
    with httpx.Client(base_url=fake_url, timeout=WAIT, trust_env=False) as client:
        configure(client)
        yield client


def configure(client: httpx.Client, **options) -> None:
    client.post("/__fake/reset", json=options).raise_for_status()


def fake_release(client: httpx.Client, until: str | None = None) -> None:
    client.post("/__fake/release", json={"until": until} if until else {}).raise_for_status()


def real_report(image: Image.Image, expected: str) -> ScoreReport:
    """A report of the real type holding each of the three statuses."""
    statuses = iter(
        (Read("r", "ok", expected), Read("r", "wrong_content", "other"), Read("r", "not_found", None))
        * (len(CONDITIONS) * len(READERS))
    )
    conditions = []
    for condition in CONDITIONS:
        reads = [
            Read(reader.name, read.status, read.decoded)
            for reader, read in zip(READERS, statuses, strict=False)
        ]
        passed = sum(read.status == "ok" for read in reads)
        conditions.append(ConditionReport(condition.name, condition.label, passed, len(reads), reads))
    successful = sum(condition.passed for condition in conditions)
    total = sum(condition.total for condition in conditions)
    return ScoreReport(round(100 * successful / total), successful, total, expected, conditions)


def generator(pipeline, spec, prompt, seed, params, on_step, cancel) -> Image.Image:
    for step in range(1, params.steps + 1):
        on_step(step, params.steps)
    return Image.new("RGB", (spec.canvas, spec.canvas), (seed % 256, 90, 30))


def improver(pipeline, spec, image, params, on_step, cancel) -> Image.Image:
    for step in range(1, params.iterations + 1):
        on_step(step, params.iterations)
    return Image.new("RGB", image.size, (1, 2, 3))


def real_server(start, **changes) -> httpx.Client:  # noqa: F811
    return start(**{"generator": generator, "scorer": real_report, "improver": improver, **changes})


def merge(left, right):
    if isinstance(left, dict) and isinstance(right, dict):
        missing = frozenset({"missing"})
        return {
            key: merge(left.get(key, missing), right.get(key, missing)) for key in {*left, *right}
        }
    if isinstance(left, frozenset) and isinstance(right, frozenset):
        return left | right
    return frozenset({"mixed"})


def shape(value):
    """Reduce JSON to its form: field names and types, the items of a list merged into one."""
    if isinstance(value, dict):
        return {key: shape(item) for key, item in value.items()}
    if isinstance(value, list):
        merged = None
        for item in value:
            merged = shape(item) if merged is None else merge(merged, shape(item))
        return {"[items]": merged}
    if value is None:
        return frozenset({"null"})
    if isinstance(value, bool):
        return frozenset({"bool"})
    if isinstance(value, int | float):
        return frozenset({"number"})
    return frozenset({type(value).__name__})


def shapes_by_type(events: list[dict]) -> dict:
    grouped: dict = {}
    for event in events:
        current = shape(event)
        grouped[event["type"]] = (
            merge(grouped[event["type"]], current) if event["type"] in grouped else current
        )
    return grouped


def post_job(client: httpx.Client, **changes) -> dict:
    response = client.post("/api/jobs", json={**BODY, **changes})
    assert response.status_code == 200, response.text
    return response.json()


def finished_run(client: httpx.Client) -> tuple[list[dict], dict]:
    job = post_job(client)
    events = stream(client, f"/api/jobs/{job['job_id']}/events")
    return events, client.get(f"/api/runs/{job['run_id']}").json()


def test_same_routes(fake: httpx.Client, start) -> None:  # noqa: F811
    paths = real_server(start).get("/openapi.json").json()["paths"]
    real = {(method.upper(), path) for path, item in paths.items() for method in item}
    served = {(route["method"], route["path"]) for route in fake.get("/__fake/routes").json()}
    assert served == real


def test_same_events_and_run(fake: httpx.Client, start) -> None:  # noqa: F811
    real = real_server(start)
    configure(fake, successfulReads=[12, 12])
    real_events, real_run = finished_run(real)
    fake_events, fake_run = finished_run(fake)

    assert Counter(event["type"] for event in fake_events) == Counter(
        event["type"] for event in real_events
    )
    assert fake_events[0] == real_events[0] == {"type": "job_started", "total": 2}
    assert fake_events[-1] == real_events[-1] == {"type": "job_done"}
    progress = [event for event in real_events if event["type"] == "progress"]
    assert [event for event in fake_events if event["type"] == "progress"] == progress
    assert shapes_by_type(fake_events) == shapes_by_type(real_events)

    assert shape(fake_run) == shape(real_run)
    assert fake_run["parameters"] == real_run["parameters"]
    for field in ("content", "prompt", "count"):
        assert fake_run[field] == real_run[field]

    assert [image["id"] for image in fake_run["images"]] == ["000", "001"]
    real_image = real_run["images"][0]
    fake_image = fake_run["images"][0]
    assert real_image["url"].replace(real_image["run_id"], "R") == fake_image["url"].replace(
        fake_image["run_id"], "R"
    )
    assert fake_image["seed"] == real_image["seed"] == 7

    assert shape(fake.get("/api/runs").json()) == shape(real.get("/api/runs").json())
    assert len(fake.get("/api/runs").json()) == 1


def test_same_report(fake: httpx.Client, start) -> None:  # noqa: F811
    real = real_server(start)
    configure(fake, successfulReads=[8])
    _, real_run = finished_run(real)
    _, fake_run = finished_run(fake)
    real_report_data = real_run["images"][0]["report"]
    fake_report_data = fake_run["images"][0]["report"]

    def names(report: dict) -> list:
        return [
            (condition["name"], condition["label"], [read["reader"] for read in condition["reads"]])
            for condition in report["conditions"]
        ]

    assert names(fake_report_data) == names(real_report_data)
    assert fake_report_data["total_reads"] == real_report_data["total_reads"]
    statuses = {
        read["status"] for condition in fake_report_data["conditions"] for read in condition["reads"]
    }
    assert statuses == {"ok", "wrong_content", "not_found"}


def test_scores_round_like_the_real_score(fake: httpx.Client) -> None:
    configure(
        fake,
        runs=[{"created_at": "2026-01-01T10:00:00.000000", "successfulReads": list(range(25))}],
    )
    images = fake.get("/api/runs").json()[0]["images"]
    assert len(images) == 25
    for image in images:
        assert image["score"] == round(100 * image["report"]["successful_reads"] / 24)
    scores = [image["score"] for image in images]
    assert scores == sorted(scores, reverse=True)


def test_same_image_file(fake: httpx.Client, start) -> None:  # noqa: F811
    for client in (real_server(start), fake):
        job = post_job(client, count=1)
        stream(client, f"/api/jobs/{job['job_id']}/events")
        url = client.get(f"/api/runs/{job['run_id']}").json()["images"][0]["url"]

        shown = client.get(url)
        assert shown.status_code == 200
        assert shown.headers["content-type"] == "image/png"
        assert "content-disposition" not in shown.headers
        assert shown.content.startswith(b"\x89PNG\r\n\x1a\n")

        downloaded = client.get(url, params={"download": 1})
        assert downloaded.headers["content-disposition"] == (
            f'attachment; filename="{job["run_id"]}-000.png"'
        )
        assert downloaded.content == shown.content


def test_same_improvement(fake: httpx.Client, start) -> None:  # noqa: F811
    results = []
    for client in (real_server(start), fake):
        job = post_job(client, count=1)
        stream(client, f"/api/jobs/{job['job_id']}/events")
        path = f"/api/runs/{job['run_id']}/images"

        started = client.post(f"{path}/000/improve")
        assert started.status_code == 200
        assert set(started.json()) == {"job_id"}
        events = stream(client, f"/api/jobs/{started.json()['job_id']}/events")
        run = client.get(f"/api/runs/{job['run_id']}").json()
        improved = next(image for image in run["images"] if image["id"] == "000-improved")

        assert client.post(f"{path}/000-improved/improve").status_code == 400
        results.append((events, improved))

    (real_events, real_improved), (fake_events, fake_improved) = results
    assert [event["type"] for event in fake_events] == [event["type"] for event in real_events]
    assert shapes_by_type(fake_events) == shapes_by_type(real_events)
    assert shape(fake_improved) == shape(real_improved)
    assert fake_improved["improved_from"] == real_improved["improved_from"] == "000"
    assert fake_improved["parameters"] == real_improved["parameters"]


def blocked_generator(reached: threading.Event):
    """Finish the first image, then stay on the first step of the next until cancelled."""
    calls = []

    def run(pipeline, spec, prompt, seed, params, on_step, cancel) -> Image.Image:
        calls.append(seed)
        if len(calls) == 1:
            return generator(pipeline, spec, prompt, seed, params, on_step, cancel)
        on_step(1, params.steps)
        reached.set()
        assert cancel.wait(WAIT)
        raise GenerationCancelled

    return run


def test_same_cancel(fake: httpx.Client, start) -> None:  # noqa: F811
    reached = threading.Event()
    real = real_server(start, generator=blocked_generator(reached))
    real_job = post_job(real)
    assert reached.wait(WAIT)

    configure(fake, hold=True)
    fake_job = post_job(fake)
    fake_release(fake, "image_ready")
    deadline = time.monotonic() + WAIT
    while not fake.get(f"/api/runs/{fake_job['run_id']}").json()["images"]:
        assert time.monotonic() < deadline, "the fake job did not reach its first image"
        time.sleep(0.01)

    results = []
    for client, job in ((real, real_job), (fake, fake_job)):
        assert client.post(f"/api/jobs/{job['job_id']}/cancel").json() == {"cancelled": True}
        events = stream(client, f"/api/jobs/{job['job_id']}/events")
        assert client.post(f"/api/jobs/{job['job_id']}/cancel").json() == {"cancelled": False}
        images = client.get(f"/api/runs/{job['run_id']}").json()["images"]
        results.append((Counter(event["type"] for event in events), events[-1], len(images)))
    assert results[0] == results[1]
    assert results[0][1] == {"type": "job_cancelled"}
    assert results[0][2] == 1


def test_same_cancel_while_queued(fake: httpx.Client, start) -> None:  # noqa: F811
    reached = threading.Event()
    real = real_server(start, generator=blocked_generator(reached))
    post_job(real)
    configure(fake, hold=True)
    post_job(fake)

    for client in (real, fake):
        queued = post_job(client)
        assert client.post(f"/api/jobs/{queued['job_id']}/cancel").json() == {"cancelled": True}
        assert stream(client, f"/api/jobs/{queued['job_id']}/events") == [{"type": "job_cancelled"}]


def test_same_job_error(fake: httpx.Client, start) -> None:  # noqa: F811
    calls = []

    def failing(pipeline, spec, prompt, seed, params, on_step, cancel) -> Image.Image:
        calls.append(seed)
        if len(calls) == 2:
            raise RuntimeError("Out of memory")
        return generator(pipeline, spec, prompt, seed, params, on_step, cancel)

    real = real_server(start, generator=failing)
    configure(fake, failAfterImages=1, errorMessage="Out of memory")
    real_events, real_run = finished_run(real)
    fake_events, fake_run = finished_run(fake)

    assert Counter(event["type"] for event in fake_events) == Counter(
        event["type"] for event in real_events
    )
    assert fake_events[-1] == real_events[-1] == {"type": "job_error", "message": "Out of memory"}
    assert len(fake_run["images"]) == len(real_run["images"]) == 1


def test_same_system(fake: httpx.Client, start) -> None:  # noqa: F811
    assert shape(fake.get("/api/system").json()) == shape(
        real_server(start).get("/api/system").json()
    )


def test_same_form_defaults(fake: httpx.Client, start) -> None:  # noqa: F811
    real = real_server(start).get("/api/system").json()
    served = fake.get("/api/system").json()
    assert served["defaults"] == real["defaults"]
    assert served["max_count"] == real["max_count"]


def test_same_setup_when_ready(fake: httpx.Client, start) -> None:  # noqa: F811
    real = real_server(start)
    assert stream(fake, "/api/setup/events") == stream(real, "/api/setup/events")
    assert stream(fake, "/api/setup/events") == [{"type": "job_done"}]


def test_same_setup_download(fake: httpx.Client, start) -> None:  # noqa: F811
    state = {"ready": False}

    def download(on_progress=None) -> None:
        on_progress(1, 4)
        on_progress(4, 4)
        state["ready"] = True

    real = real_server(start, models_ready=lambda: state["ready"], download_models=download)
    configure(fake, modelsReady=False)

    assert fake.get("/api/system").json()["models_ready"] is False
    real_events = stream(real, "/api/setup/events")
    fake_events = stream(fake, "/api/setup/events")
    assert shapes_by_type(fake_events) == shapes_by_type(real_events)
    assert fake_events[-1] == real_events[-1] == {"type": "job_done"}
    assert fake.get("/api/system").json()["models_ready"] is True
    assert real.get("/api/system").json()["models_ready"] is True


def test_same_setup_error_then_retry(fake: httpx.Client, start) -> None:  # noqa: F811
    attempts = []

    def download(on_progress=None) -> None:
        attempts.append(1)
        on_progress(1, 4)
        if len(attempts) == 1:
            raise OSError("No network")
        on_progress(4, 4)

    real = real_server(start, models_ready=lambda: False, download_models=download)
    configure(fake, modelsReady=False, setupError="No network")

    for client in (real, fake):
        assert stream(client, "/api/setup/events")[-1] == {
            "type": "job_error",
            "message": "No network",
        }
        assert stream(client, "/api/setup/events")[-1] == {"type": "job_done"}


REFUSED_BODIES = [
    ({"content": CONTENT, "prompt": "a"}, 422),
    ({"content": CONTENT, "prompt": "a", "count": "many"}, 422),
    ({"content": 1, "prompt": "a", "count": 1}, 422),
    ({**BODY, "extra": 1}, 422),
    ({**BODY, "advanced": {"unknown": 1}}, 422),
    ({**BODY, "advanced": {"steps": "x"}}, 422),
    ({**BODY, "advanced": None}, 422),
    ({**BODY, "count": 0}, 400),
    ({**BODY, "count": config.MAX_COUNT + 1}, 400),
    ({**BODY, "prompt": "   "}, 400),
    ({**BODY, "content": ""}, 400),
    ({**BODY, "advanced": {"ec": "X"}}, 400),
    ({**BODY, "advanced": {"seed": -1}}, 400),
    ({**BODY, "advanced": {"steps": 0}}, 400),
    ({**BODY, "advanced": {"seed": 2**32}}, 400),
]


@pytest.mark.parametrize(("body", "status"), REFUSED_BODIES)
def test_same_refused_bodies(fake: httpx.Client, start, body: dict, status: int) -> None:  # noqa: F811
    real = real_server(start)
    for client in (real, fake):
        response = client.post("/api/jobs", json=body)
        assert response.status_code == status, response.text
        assert isinstance(response.json()["detail"], str)


def test_same_malformed_json(fake: httpx.Client, start) -> None:  # noqa: F811
    for client in (real_server(start), fake):
        response = client.post(
            "/api/jobs", content=b"{", headers={"content-type": "application/json"}
        )
        assert response.status_code == 422
        assert isinstance(response.json()["detail"], str)


@pytest.mark.parametrize(
    ("ec", "largest"), [("L", 134), ("M", 106), ("Q", 74), ("H", 58)]
)
def test_same_content_limit(fake: httpx.Client, start, ec: str, largest: int) -> None:  # noqa: F811
    real = real_server(start)
    advanced = {"steps": 1, "ec": ec}
    for client in (real, fake):
        fits = client.post(
            "/api/jobs", json={**BODY, "content": "a" * largest, "advanced": advanced}
        )
        assert fits.status_code == 200, fits.text
        too_long = client.post(
            "/api/jobs", json={**BODY, "content": "a" * (largest + 1), "advanced": advanced}
        )
        assert too_long.status_code == 400, too_long.text


REFUSED_PATHS = [
    ("GET", "/api/jobs/unknown/events", 404),
    ("POST", "/api/jobs/unknown/cancel", 404),
    ("GET", "/api/runs/nope", 400),
    ("GET", f"/api/runs/{UNKNOWN_RUN}", 404),
    ("GET", "/api/runs/nope/images/000/file", 400),
    ("GET", f"/api/runs/{UNKNOWN_RUN}/images/nope/file", 400),
    ("GET", f"/api/runs/{UNKNOWN_RUN}/images/000/file", 404),
    ("POST", "/api/runs/nope/images/000/improve", 400),
    ("POST", f"/api/runs/{UNKNOWN_RUN}/images/nope/improve", 400),
    ("POST", f"/api/runs/{UNKNOWN_RUN}/images/000/improve", 404),
    ("GET", "/api/unknown", 404),
    ("DELETE", "/api/runs", 405),
    ("GET", "/api/jobs", 405),
]


@pytest.mark.parametrize(("method", "path", "status"), REFUSED_PATHS)
def test_same_refused_paths(
    fake: httpx.Client, start, method: str, path: str, status: int  # noqa: F811
) -> None:
    for client in (real_server(start), fake):
        response = client.request(method, path)
        assert response.status_code == status, response.text
        assert isinstance(response.json()["detail"], str)


def test_same_cors(fake: httpx.Client, start) -> None:  # noqa: F811
    allow = "access-control-allow-origin"
    preflight = {"Access-Control-Request-Method": "POST"}
    for client in (real_server(start), fake):
        assert client.get("/api/runs", headers={"Origin": FRONTEND}).headers[allow] == FRONTEND
        assert allow not in client.get("/api/runs", headers={"Origin": "http://evil.test"}).headers

        accepted = client.options(
            "/api/jobs",
            headers={
                "Origin": FRONTEND,
                **preflight,
                "Access-Control-Request-Headers": "content-type",
            },
        )
        assert accepted.status_code == 200
        assert accepted.headers[allow] == FRONTEND

        other_origin = client.options(
            "/api/jobs", headers={"Origin": "http://evil.test", **preflight}
        )
        assert other_origin.status_code == 400
        assert allow not in other_origin.headers

        other_method = client.options(
            "/api/jobs", headers={"Origin": FRONTEND, "Access-Control-Request-Method": "DELETE"}
        )
        assert other_method.status_code == 400
