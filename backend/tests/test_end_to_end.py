"""The whole product: the real interface on the real GPU, and the score it relies on."""

import subprocess
from pathlib import Path

import pytest
from PIL import Image
from skimage import data

from qrimage import config, jobs, storage
from qrimage.generation import models

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
CONTENT = "https://example.com"
CLASSIC_SEED = 0
PHOTO_SEED = 1
# Above the global timeout of playwright.real.config.ts, which stops both servers.
PLAYWRIGHT_SECONDS = 570


def classic_qr_then_photo(pipeline, spec, prompt, seed, params, on_step, cancel) -> Image.Image:
    return spec.image if seed == CLASSIC_SEED else Image.fromarray(data.astronaut())


def test_classic_qr_and_photo_go_through_the_scoring_of_a_real_job(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "OUTPUTS_DIR", tmp_path / "outputs")
    # Only the generation is replaced: scoring and storage are those of a real run.
    manager = jobs.JobManager(generator=classic_qr_then_photo, pipeline_loader=object)
    try:
        job = manager.submit(CONTENT, "unused", 2, seed=CLASSIC_SEED)
        events = list(job.events())
    finally:
        manager.shutdown()

    assert events[-1]["type"] == "job_done", events[-1]
    images = storage.read_run(job.run_id)["images"]
    assert [(image["id"], image["seed"], image["score"]) for image in images] == [
        ("000", CLASSIC_SEED, 100),
        ("001", PHOTO_SEED, 0),
    ]
    classic, photo = (image["report"] for image in images)
    assert classic["successful_reads"] == classic["total_reads"] == 24
    assert photo["successful_reads"] == 0
    assert photo["total_reads"] == 24


@pytest.mark.gpu
def test_gpu_real_interface_from_the_form_to_a_downloaded_image():
    """Takes about 4 minutes. Its run stays in outputs/, like any other run."""
    assert models.models_ready(), f"Weights missing from {config.MODELS_DIR}: run ./qr start once"

    result = subprocess.run(
        ["npx", "playwright", "test", "-c", "playwright.real.config.ts"],
        cwd=FRONTEND,
        capture_output=True,
        text=True,
        timeout=PLAYWRIGHT_SECONDS,
    )

    print(result.stdout)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "1 passed" in result.stdout
