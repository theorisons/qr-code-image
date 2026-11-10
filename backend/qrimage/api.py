"""The local HTTP API. Routes and errors are in docs/architecture.md."""

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import asdict
from typing import Any

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict
from sse_starlette.sse import EventSourceResponse

from qrimage import config, storage
from qrimage.generation import models
from qrimage.generation.generate import GenerationParams
from qrimage.jobs import Job, JobManager, ModelSetup

_POLL_SECONDS = 0.05


class AdvancedOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    steps: int = GenerationParams.steps
    guidance_scale: float = GenerationParams.guidance_scale
    controlnet_scale: float = GenerationParams.controlnet_scale
    negative_prompt: str = GenerationParams.negative_prompt
    seed: int | None = None
    ec: str = config.ERROR_CORRECTION


class JobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: str
    prompt: str
    count: int
    advanced: AdvancedOptions = AdvancedOptions()


async def _event_stream(job: Job) -> AsyncIterator[dict[str, str]]:
    seen = 0
    while True:
        # Read in this order: once `finished` is true, the read holds the last event.
        finished = job.finished
        events = job.read_events(seen, timeout=0)
        for event in events:
            yield {"data": json.dumps(event, ensure_ascii=False)}
        seen += len(events)
        if finished:
            return
        await asyncio.sleep(_POLL_SECONDS)


def _system_status(models_ready: Callable[[], bool]) -> dict[str, Any]:
    ram_gib = config.total_ram_gib()
    try:
        preset = config.preset_for_ram(ram_gib)
    except ValueError:
        preset = None
    return {
        "ram_gib": round(ram_gib, 1),
        "preset": asdict(preset) if preset else None,
        "models_ready": models_ready(),
        "seconds_per_image": config.SECONDS_PER_IMAGE[preset.precision] if preset else None,
        "defaults": {**asdict(GenerationParams()), "ec": AdvancedOptions().ec},
        "max_count": config.MAX_COUNT,
    }


def create_app(
    manager: JobManager | None = None,
    models_ready: Callable[[], bool] = models.models_ready,
    download_models: Callable[..., None] = models.download_models,
) -> FastAPI:
    """Build the app. Tests pass a manager with a fake generator and a fake download."""
    jobs = manager if manager is not None else JobManager()
    setup = ModelSetup(models_ready, download_models)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        jobs.shutdown()

    app = FastAPI(title="QR image", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[config.FRONTEND_ORIGIN],
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )

    @app.exception_handler(RequestValidationError)
    async def malformed_body(request: Request, error: RequestValidationError) -> JSONResponse:
        problems = [
            f"{'.'.join(str(part) for part in item['loc'][1:]) or 'body'}: {item['msg']}"
            for item in error.errors()
        ]
        return JSONResponse({"detail": "; ".join(problems)}, status_code=422)

    @app.exception_handler(storage.InvalidIdError)
    async def invalid_id(request: Request, error: storage.InvalidIdError) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, status_code=400)

    @app.exception_handler(storage.NotFoundError)
    async def not_found(request: Request, error: storage.NotFoundError) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, status_code=404)

    @app.post("/api/jobs")
    def start_job(request: JobRequest) -> dict[str, str]:
        advanced = request.advanced
        params = GenerationParams(
            steps=advanced.steps,
            guidance_scale=advanced.guidance_scale,
            controlnet_scale=advanced.controlnet_scale,
            negative_prompt=advanced.negative_prompt,
        )
        try:
            job = jobs.submit(
                request.content, request.prompt, request.count, params, advanced.seed, advanced.ec
            )
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        return {"job_id": job.id, "run_id": job.run_id}

    @app.get("/api/jobs/{job_id}/events")
    def job_events(job_id: str) -> EventSourceResponse:
        return EventSourceResponse(_event_stream(jobs.get(job_id)))

    @app.post("/api/jobs/{job_id}/cancel")
    def cancel_job(job_id: str) -> dict[str, bool]:
        return {"cancelled": jobs.cancel(job_id)}

    @app.get("/api/runs")
    def list_runs() -> list[dict[str, Any]]:
        return storage.list_runs()

    @app.get("/api/runs/{run_id}")
    def read_run(run_id: str) -> dict[str, Any]:
        return storage.read_run(run_id)

    @app.get("/api/runs/{run_id}/images/{image_id}/file")
    def image_file(run_id: str, image_id: str, download: bool = False) -> FileResponse:
        path = storage.image_path(run_id, image_id)
        filename = f"{run_id}-{image_id}.png" if download else None
        return FileResponse(path, media_type="image/png", filename=filename)

    @app.post("/api/runs/{run_id}/images/{image_id}/improve")
    def improve_image(run_id: str, image_id: str) -> dict[str, str]:
        try:
            job = jobs.submit_improvement(run_id, image_id)
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        return {"job_id": job.id}

    @app.get("/api/system")
    def system() -> dict[str, Any]:
        return _system_status(models_ready)

    @app.get("/api/setup/events")
    def setup_events() -> EventSourceResponse:
        return EventSourceResponse(_event_stream(setup.follow()))

    return app


def serve(host: str = config.HOST, port: int = config.BACKEND_PORT) -> None:
    """Run the server, on this machine only."""
    if host != config.HOST:
        raise ValueError(f"The server only binds to {config.HOST}, not {host}")
    uvicorn.run(create_app(), host=host, port=port)


if __name__ == "__main__":
    serve()
