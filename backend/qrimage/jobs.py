"""The job queue: one GPU worker thread, one scoring thread, one event stream per job.

The events and the interface are in docs/architecture.md. Finished images go to
the scoring thread, so the GPU moves on at once. The scoring thread also ends
each job, which puts the last event after every image of that job.
"""

import queue
import secrets
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass
from typing import Any

from PIL import Image

from qrimage import config, storage
from qrimage.generation.generate import (
    MAX_SEED,
    GenerationCancelled,
    GenerationParams,
    StepCallback,
    check_request,
    generate,
)
from qrimage.generation.improve import ImprovementParams, check_improvement, improve
from qrimage.qr import QrSpec, build_qr

_LAST_EVENTS = {"job_done", "job_cancelled", "job_error"}


def load_limited_pipeline() -> Any:
    """Load the pipeline with the precision and the GPU memory limit of this Mac's preset."""
    import torch

    from qrimage.generation.models import load_pipeline

    preset = config.preset_for_ram(config.total_ram_gib())
    torch.mps.set_per_process_memory_fraction(preset.mps_memory_fraction)
    return load_pipeline(preset.precision)


def _build_spec(content: str, ec: str) -> QrSpec:
    """Build the QR code, or raise ValueError if its canvas would use too much memory."""
    spec = build_qr(content, ec=ec)
    if spec.canvas > config.MAX_CANVAS:
        raise ValueError(
            f"This content needs a {spec.canvas} px QR canvas, above the limit of "
            f"{config.MAX_CANVAS} px. Use shorter content or a lower error correction level."
        )
    return spec


def _score_image(image: Image.Image, expected: str) -> Any:
    # Imported here because the readers are slow to import.
    from qrimage.scoring.score import score_image

    return score_image(image, expected)


@dataclass(frozen=True)
class _ImageWork:
    image_id: str
    seed: int
    parameters: dict[str, Any]
    expected: str
    # Called on the GPU thread with (pipeline, on_step, cancel).
    produce: Callable[[Any, StepCallback, threading.Event], Image.Image]


class Job:
    """One batch and its events. Events are kept, so a late reader misses none."""

    def __init__(self, job_id: str, run_id: str, work: list[_ImageWork]):
        self.id = job_id
        self.run_id = run_id
        self.cancel_requested = threading.Event()
        self._work = work
        self._events: list[dict[str, Any]] = []
        self._changed = threading.Condition()
        self._started = False
        self._finished = False
        self._error: str | None = None

    @property
    def finished(self) -> bool:
        with self._changed:
            return self._finished

    def read_events(self, after: int = 0, timeout: float | None = None) -> list[dict[str, Any]]:
        """Return the events after the first `after`, waiting for one for up to `timeout` seconds.

        An empty list means the wait timed out.
        """
        with self._changed:
            self._changed.wait_for(lambda: len(self._events) > after, timeout)
            return self._events[after:]

    def events(self) -> Iterator[dict[str, Any]]:
        """Yield every event from the first one, blocking, until the job's last event."""
        seen = 0
        while True:
            for event in self.read_events(seen):
                seen += 1
                yield event
                if event["type"] in _LAST_EVENTS:
                    return

    def _emit(self, event: dict[str, Any]) -> None:
        with self._changed:
            self._events.append(event)
            if event["type"] in _LAST_EVENTS:
                self._finished = True
            self._changed.notify_all()

    def _start(self) -> bool:
        """Mark the job as running. False if it was cancelled while it waited."""
        with self._changed:
            if self._finished:
                return False
            self._started = True
            self._emit({"type": "job_started", "total": len(self._work)})
            return True

    def _cancel(self) -> bool:
        """Ask the job to stop. False if it is already over."""
        with self._changed:
            if self._finished:
                return False
            self.cancel_requested.set()
            if not self._started:
                self._emit({"type": "job_cancelled"})
            return True

    def _fail(self, error: Exception) -> None:
        """Record the first error and stop the images still to come."""
        with self._changed:
            if self._error is None:
                self._error = str(error) or type(error).__name__
            self.cancel_requested.set()

    def _end(self) -> None:
        if self._error is not None:
            self._emit({"type": "job_error", "message": self._error})
        elif self.cancel_requested.is_set():
            self._emit({"type": "job_cancelled"})
        else:
            self._emit({"type": "job_done"})


@dataclass(frozen=True)
class _FinishedImage:
    job: Job
    work: _ImageWork
    image: Image.Image
    duration_seconds: float


class JobManager:
    """Runs jobs one at a time, in the order they were submitted.

    `generator`, `scorer` and `pipeline_loader` default to the real ones, and
    tests replace them. `generator` takes the arguments of `generate`, all
    positional, `scorer` is called like `score_image` and returns an object with
    `to_dict()`, and `pipeline_loader` takes no argument. It runs once, on the
    GPU thread, when the first job starts, and again only if it failed.
    `improver` takes the arguments of `improve`, all positional.
    """

    def __init__(
        self,
        generator: Callable[..., Image.Image] = generate,
        scorer: Callable[[Image.Image, str], Any] = _score_image,
        pipeline_loader: Callable[[], Any] = load_limited_pipeline,
        improver: Callable[..., Image.Image] = improve,
    ):
        self._generator = generator
        self._scorer = scorer
        self._pipeline_loader = pipeline_loader
        self._improver = improver
        self._pipeline: Any = None
        self._jobs: dict[str, Job] = {}
        self._gpu_queue: queue.Queue[Job | None] = queue.Queue()
        self._scoring_queue: queue.Queue[_FinishedImage | Job | None] = queue.Queue()
        self._stopped = False
        self._gpu_thread = threading.Thread(target=self._gpu_loop, name="qr-gpu", daemon=True)
        self._scoring_thread = threading.Thread(
            target=self._scoring_loop, name="qr-scoring", daemon=True
        )
        self._gpu_thread.start()
        self._scoring_thread.start()

    def submit(
        self,
        content: str,
        prompt: str,
        count: int,
        params: GenerationParams = GenerationParams(),
        seed: int | None = None,
        ec: str = config.ERROR_CORRECTION,
    ) -> Job:
        """Create a run and queue its generation. Raises ValueError on bad input.

        The images use the seeds `seed`, `seed + 1`, and so on, from a random
        start when `seed` is None.
        """
        if self._stopped:
            raise RuntimeError("The job manager has been shut down")
        if not 1 <= count <= config.MAX_COUNT:
            raise ValueError(
                f"The number of images must be between 1 and {config.MAX_COUNT}, got {count}"
            )
        first_seed = secrets.randbelow(MAX_SEED + 1) if seed is None else seed
        check_request(prompt, first_seed, params)
        spec = _build_spec(content, ec)

        parameters = {**asdict(params), "ec": ec}
        run_id = storage.create_run(content, prompt, count, parameters)
        work = [
            self._generation_work(
                index, spec, content, prompt, (first_seed + index) % (MAX_SEED + 1), params, parameters
            )
            for index in range(count)
        ]
        return self._enqueue(run_id, work)

    def submit_improvement(
        self, run_id: str, image_id: str, params: ImprovementParams = ImprovementParams()
    ) -> Job:
        """Queue an improvement of one image, saved as `<image_id>-improved`.

        Raises storage.NotFoundError on an unknown image, and ValueError on a
        malformed id, an image that is already an improved version, or input
        `improve` would refuse, before anything is queued.
        """
        if self._stopped:
            raise RuntimeError("The job manager has been shut down")
        path = storage.image_path(run_id, image_id)
        if image_id.endswith("-improved"):
            raise ValueError("This image is already an improved version: improve its original")
        run = storage.read_run(run_id)
        source = next(image for image in run["images"] if image["id"] == image_id)
        spec = _build_spec(run["content"], source["parameters"].get("ec", "H"))
        with Image.open(path) as opened:
            original = opened.convert("RGB")
        check_improvement(spec, original, params)

        def produce(pipeline: Any, on_step: StepCallback, cancel: threading.Event) -> Image.Image:
            return self._improver(pipeline, spec, original, params, on_step, cancel)

        parameters = {**source["parameters"], "improvement": asdict(params)}
        work = _ImageWork(f"{image_id}-improved", source["seed"], parameters, run["content"], produce)
        return self._enqueue(run_id, [work])

    def _enqueue(self, run_id: str, work: list[_ImageWork]) -> Job:
        job = Job(secrets.token_hex(8), run_id, work)
        self._jobs[job.id] = job
        self._gpu_queue.put(job)
        return job

    def _generation_work(
        self,
        index: int,
        spec: QrSpec,
        content: str,
        prompt: str,
        seed: int,
        params: GenerationParams,
        parameters: dict[str, Any],
    ) -> _ImageWork:
        def produce(pipeline: Any, on_step: StepCallback, cancel: threading.Event) -> Image.Image:
            return self._generator(pipeline, spec, prompt, seed, params, on_step, cancel)

        return _ImageWork(f"{index:03d}", seed, parameters, content, produce)

    def get(self, job_id: str) -> Job:
        """Return a job, or raise storage.NotFoundError."""
        try:
            return self._jobs[job_id]
        except KeyError:
            raise storage.NotFoundError(f"no such job: {job_id}") from None

    def cancel(self, job_id: str) -> bool:
        """Stop a job, keeping its finished images. False if it is already over."""
        return self.get(job_id)._cancel()

    def shutdown(self, timeout: float = 30) -> None:
        """Cancel every job and stop both threads."""
        self._stopped = True
        for job in list(self._jobs.values()):
            job._cancel()
        self._gpu_queue.put(None)
        self._gpu_thread.join(timeout)
        self._scoring_thread.join(timeout)

    def _gpu_loop(self) -> None:
        while (job := self._gpu_queue.get()) is not None:
            if job._start():
                self._run_job(job)
                self._scoring_queue.put(job)
        self._scoring_queue.put(None)

    def _run_job(self, job: Job) -> None:
        try:
            if self._pipeline is None:
                self._pipeline = self._pipeline_loader()
            for index, work in enumerate(job._work):
                if job.cancel_requested.is_set():
                    return
                self._produce_image(job, index, work)
        except GenerationCancelled:
            pass
        except Exception as error:
            job._fail(error)

    def _produce_image(self, job: Job, index: int, work: _ImageWork) -> None:
        def on_step(step: int, total_steps: int) -> None:
            job._emit(
                {"type": "progress", "image_index": index, "step": step, "total_steps": total_steps}
            )

        started = time.perf_counter()
        image = work.produce(self._pipeline, on_step, job.cancel_requested)
        duration = time.perf_counter() - started
        self._scoring_queue.put(_FinishedImage(job, work, image, duration))

    def _scoring_loop(self) -> None:
        while (item := self._scoring_queue.get()) is not None:
            if isinstance(item, Job):
                item._end()
            else:
                self._score_and_save(item)

    def _score_and_save(self, item: _FinishedImage) -> None:
        try:
            report = self._scorer(item.image, item.work.expected)
            saved = storage.save_image(
                item.job.run_id,
                item.work.image_id,
                item.image,
                item.work.seed,
                item.work.parameters,
                report.to_dict(),
                item.duration_seconds,
            )
        except Exception as error:
            item.job._fail(error)
        else:
            item.job._emit({"type": "image_ready", "image": saved})


class ModelSetup:
    """The model download: one at a time, and every client follows the same one."""

    def __init__(self, models_ready: Callable[[], bool], download_models: Callable[..., None]):
        self._models_ready = models_ready
        self._download_models = download_models
        self._current: Job | None = None
        self._lock = threading.Lock()

    def follow(self) -> Job:
        """Return the running download, starting one if models are missing.

        The result streams `download_progress` events, then `job_done` or
        `job_error`. After an error, the next call tries again.
        """
        with self._lock:
            if self._current is not None and not self._current.finished:
                return self._current
            job = Job("setup", "", [])
            if self._models_ready():
                job._emit({"type": "job_done"})
                return job
            self._current = job
            threading.Thread(target=self._download, args=(job,), name="qr-download", daemon=True).start()
            return job

    def _download(self, job: Job) -> None:
        def report(downloaded_bytes: int, total_bytes: int) -> None:
            job._emit(
                {
                    "type": "download_progress",
                    "downloaded_bytes": downloaded_bytes,
                    "total_bytes": total_bytes,
                }
            )

        try:
            self._download_models(report)
        except Exception as error:
            job._emit({"type": "job_error", "message": str(error) or type(error).__name__})
        else:
            job._emit({"type": "job_done"})
