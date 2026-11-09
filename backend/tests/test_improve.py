"""Tests for generation/improve.py and the reused DiffQRCoder losses."""

import threading
from dataclasses import fields
from types import SimpleNamespace

import numpy as np
import pytest
import torch
from diffusers.image_processor import VaeImageProcessor
from PIL import Image

from qrimage import config, jobs, storage
from qrimage.generation import models
from qrimage.generation.generate import GenerationCancelled, GenerationParams, generate
from qrimage.generation.improve import ImprovementParams, check_improvement, improve, module_errors
from qrimage.generation.third_party.diffqrcoder.losses import ScanningRobustLoss
from qrimage.generation.third_party.diffqrcoder.srpg import GRADIENT_SCALE, ScanningRobustGuidance
from qrimage.qr import build_qr

CONTENT = "A"
MODULE_PX = 4


@pytest.fixture
def spec():
    # 21 modules of 4 pixels: small enough for the CPU.
    return build_qr(CONTENT, module_px=MODULE_PX)


def gray_image(spec, level=128):
    return Image.new("RGB", (spec.canvas, spec.canvas), (level, level, level))


def small_code():
    """A 1x1x20x20 code of 5x5 modules of 4 pixels, half dark and half light."""
    modules = torch.tensor(np.indices((5, 5)).sum(axis=0) % 2, dtype=torch.float32)
    return modules.repeat_interleave(4, 0).repeat_interleave(4, 1)[None, None]


# The reused losses, with small tensors.


def test_scanning_loss_gradient_is_not_zero():
    image = torch.full((1, 3, 20, 20), 0.55, requires_grad=True)
    loss = ScanningRobustLoss(module_size=4)(image, small_code())
    gradient = torch.autograd.grad(loss, image)[0]
    assert gradient.abs().sum() > 0


def test_scanning_loss_gradient_is_zero_without_errors():
    code = small_code()
    image = (code * 0.9 + (1 - code) * 0.1).repeat(1, 3, 1, 1).requires_grad_(True)
    loss = ScanningRobustLoss(module_size=4)(image, code)
    assert torch.autograd.grad(loss, image)[0].abs().sum() == 0


def test_guidance_is_the_weighted_scanning_loss():
    code = small_code()
    image = torch.full((1, 3, 20, 20), 0.55)
    expected = ScanningRobustLoss(module_size=4)(image, code) * 500 * GRADIENT_SCALE
    loss = ScanningRobustGuidance(module_size=4, scanning_robust_guidance_scale=500).compute_loss(image, code)
    assert loss.item() == pytest.approx(expected.item())


def test_guidance_has_a_gradient():
    image = torch.full((1, 3, 20, 20), 0.55, requires_grad=True)
    loss = ScanningRobustGuidance(module_size=4).compute_loss(image, small_code())
    assert torch.autograd.grad(loss, image)[0].abs().sum() > 0


# Counting errors.


def test_a_classic_code_has_no_module_in_error():
    spec = build_qr("https://example.com")
    assert module_errors(spec.image, spec) == 0


def test_a_black_image_counts_every_light_module(spec):
    matrix = np.asarray(spec.image.convert("L"))[spec.padding + 2 :: MODULE_PX, spec.padding + 2 :: MODULE_PX]
    matrix = matrix[: spec.modules, : spec.modules]
    light = int((matrix == 255).sum())
    assert 0 < light < spec.modules**2
    assert module_errors(Image.new("RGB", spec.image.size, "black"), spec) == light


def test_a_white_image_counts_every_dark_module(spec):
    matrix = np.asarray(spec.image.convert("L"))[spec.padding + 2 :: MODULE_PX, spec.padding + 2 :: MODULE_PX]
    matrix = matrix[: spec.modules, : spec.modules]
    assert module_errors(Image.new("RGB", spec.image.size, "white"), spec) == int((matrix == 0).sum())


def test_mid_gray_is_an_error_on_every_module(spec):
    assert module_errors(gray_image(spec, 140), spec) == spec.modules**2


def test_padding_is_not_counted(spec):
    pixels = np.array(spec.image)
    pixels[: spec.padding] = 200
    pixels[-spec.padding :] = 10
    assert module_errors(Image.fromarray(pixels), spec) == 0


# The loop, with a VAE where the latents are the pixels.


class FakeVae:
    device = torch.device("cpu")
    dtype = torch.float32
    config = SimpleNamespace(scaling_factor=0.5)

    def __init__(self):
        self.decoded = []

    def encode(self, tensor):
        return SimpleNamespace(latent_dist=SimpleNamespace(mode=tensor.clone))

    def decode(self, tensor, return_dict=True):
        self.decoded.append(tensor.detach().clone())
        return SimpleNamespace(sample=tensor)


def fake_pipeline(vae=None):
    return SimpleNamespace(vae=vae or FakeVae(), image_processor=VaeImageProcessor(vae_scale_factor=8))


@pytest.fixture
def pipeline():
    return fake_pipeline()


# With pixels as latents, one step at the real rate already clears every error.
SMALL_RATE = 1e-5
FAST = ImprovementParams(iterations=4, learning_rate=SMALL_RATE)


def test_returns_a_pil_image_of_the_same_size(pipeline, spec):
    result = improve(pipeline, spec, gray_image(spec), FAST)
    assert isinstance(result, Image.Image)
    assert result.size == (spec.canvas, spec.canvas)


def test_module_errors_go_down(pipeline, spec):
    image = gray_image(spec)
    result = improve(pipeline, spec, image, ImprovementParams(iterations=30, learning_rate=1e-3))
    assert module_errors(result, spec) < module_errors(image, spec)


def test_the_image_moves_away_from_the_input(pipeline, spec):
    image = gray_image(spec)
    result = improve(pipeline, spec, image, ImprovementParams(iterations=4, learning_rate=1e-3))
    assert not np.array_equal(np.asarray(result), np.asarray(image))


def test_steps_are_reported_in_order(pipeline, spec):
    seen = []
    improve(pipeline, spec, gray_image(spec), FAST, on_step=lambda *step: seen.append(step))
    assert seen == [(1, 4), (2, 4), (3, 4), (4, 4)]


def test_stops_early_when_no_module_is_in_error(pipeline, spec):
    seen = []
    result = improve(pipeline, spec, spec.image, FAST, on_step=lambda *step: seen.append(step))
    assert seen == []
    assert len(pipeline.vae.decoded) == 2  # one check, one final decode
    assert module_errors(result, spec) == 0


def test_stops_as_soon_as_the_errors_are_gone(spec):
    class FixedAfterTwoDecodes(FakeVae):
        def decode(self, tensor, return_dict=True):
            self.decoded.append(tensor.detach().clone())
            if len(self.decoded) >= 3:
                code = torch.from_numpy(np.asarray(spec.image, dtype=np.float32) / 127.5 - 1)
                return SimpleNamespace(sample=code.permute(2, 0, 1)[None] + 0 * tensor)
            return SimpleNamespace(sample=tensor)

    pipeline = fake_pipeline(FixedAfterTwoDecodes())
    seen = []
    params = ImprovementParams(iterations=10, learning_rate=SMALL_RATE)
    improve(pipeline, spec, gray_image(spec), params, on_step=lambda *s: seen.append(s))
    assert seen == [(1, 10), (2, 10)]


def test_returns_the_iteration_with_the_fewest_errors(spec):
    class BestOnSecondDecode(FakeVae):
        """All black, so every light module is wrong, except on the second decode."""

        def decode(self, tensor, return_dict=True):
            self.decoded.append(tensor.detach().clone())
            if len(self.decoded) == 2:
                # The code itself, with one module wrong so that the loop goes on.
                almost = np.array(spec.image, dtype=np.float32) / 127.5 - 1
                start = spec.padding
                almost[start : start + MODULE_PX, start : start + MODULE_PX] *= -1
                scripted = torch.from_numpy(almost).permute(2, 0, 1)[None]
            else:
                scripted = torch.full_like(tensor, -1.0)
            # Stays differentiable, inside the range the image is clamped to.
            return SimpleNamespace(sample=scripted + 1e-3 * (tensor + 2))

    vae = BestOnSecondDecode()
    image = Image.new("RGB", spec.image.size, "black")
    improve(fake_pipeline(vae), spec, image, ImprovementParams(iterations=3))
    assert len(vae.decoded) == 5  # four checks, one final decode
    assert torch.equal(vae.decoded[-1], vae.decoded[1])
    assert not torch.equal(vae.decoded[-1], vae.decoded[0])


def test_never_returns_something_worse_than_the_input(spec):
    class Inverting(FakeVae):
        def decode(self, tensor, return_dict=True):
            return SimpleNamespace(sample=-tensor)

    image = spec.image.copy()
    pixels = np.array(image)
    pixels[spec.padding + 1 : spec.padding + 3, spec.padding + 1 : spec.padding + 3] = 128  # one error
    image = Image.fromarray(pixels)
    before = module_errors(image, spec)
    assert before == 1
    result = improve(fake_pipeline(Inverting()), spec, image, ImprovementParams(iterations=1, learning_rate=1e-9))
    assert np.array_equal(np.asarray(result), np.asarray(image))
    assert result is not image


def test_cancel_stops_at_the_end_of_the_iteration(pipeline, spec):
    cancel = threading.Event()
    seen = []

    def on_step(step, total):
        seen.append(step)
        if step == 2:
            cancel.set()

    with pytest.raises(GenerationCancelled):
        params = ImprovementParams(iterations=10, learning_rate=SMALL_RATE)
        improve(pipeline, spec, gray_image(spec), params, on_step, cancel)
    assert seen == [1, 2]


def test_cancel_set_beforehand_starts_nothing(pipeline, spec):
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(GenerationCancelled):
        improve(pipeline, spec, gray_image(spec), FAST, cancel=cancel)
    assert pipeline.vae.decoded == []


def test_an_unset_cancel_changes_nothing(pipeline, spec):
    seen = []
    improve(pipeline, spec, gray_image(spec), FAST, lambda *s: seen.append(s), threading.Event())
    assert len(seen) == 4


@pytest.mark.parametrize(
    ("params", "message"),
    [
        (ImprovementParams(iterations=0), "iterations"),
        (ImprovementParams(learning_rate=0), "learning rate"),
    ],
)
def test_bad_parameters_are_refused(pipeline, spec, params, message):
    with pytest.raises(ValueError, match=message):
        check_improvement(spec, gray_image(spec), params)
    with pytest.raises(ValueError, match=message):
        improve(pipeline, spec, gray_image(spec), params)
    assert pipeline.vae.decoded == []


def test_an_image_of_another_size_is_refused(pipeline, spec):
    with pytest.raises(ValueError, match="pixels per side"):
        improve(pipeline, spec, Image.new("RGB", (64, 64)))


def test_default_parameters_come_from_the_config():
    params = ImprovementParams()
    assert params.iterations == config.SRMPGD_ITERATIONS
    assert params.learning_rate == config.SRMPGD_LEARNING_RATE
    assert params.scanning_weight == config.SRMPGD_SCANNING_WEIGHT


# The perceptual term and VGG16 are gone (docs/feasibility.md).


def test_improving_downloads_nothing(pipeline, spec, monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("no download is allowed")

    monkeypatch.setattr(torch.hub, "load_state_dict_from_url", refuse)
    monkeypatch.setattr("torch.hub.download_url_to_file", refuse)
    assert improve(pipeline, spec, gray_image(spec), ImprovementParams(iterations=1)).size == (spec.canvas, spec.canvas)


def test_nothing_in_the_backend_uses_vgg_or_a_perceptual_term():
    package = config.ROOT / "backend" / "qrimage"
    allowed = {package / "feasibility.py", package / "generation" / "third_party" / "diffqrcoder" / "srpg.py"}
    for path in package.rglob("*.py"):
        if path not in allowed:
            text = path.read_text().lower()
            assert "vgg" not in text and "perceptual" not in text, path


def test_the_perceptual_settings_are_gone():
    assert not hasattr(config, "SRMPGD_PERCEPTUAL")
    assert not hasattr(config, "SRMPGD_PERCEPTUAL_WEIGHT")
    assert {field.name for field in fields(ImprovementParams)} == {"iterations", "learning_rate", "scanning_weight"}


# On the Mac GPU.

GPU_CONTENT = "https://example.com"
GPU_PROMPT = "a watercolor painting of a forest"
GPU_ITERATIONS = 5


@pytest.fixture(scope="module")
def gpu_pipeline():
    assert models.models_ready(), f"Run download_models() first: weights missing from {config.MODELS_DIR}"
    return models.load_pipeline()


@pytest.fixture(scope="module")
def gpu_spec():
    return build_qr(GPU_CONTENT)


@pytest.fixture(scope="module")
def gpu_image(gpu_pipeline, gpu_spec):
    return generate(gpu_pipeline, gpu_spec, GPU_PROMPT, 1234, GenerationParams(steps=8))


@pytest.fixture(scope="module")
def gpu_result(gpu_pipeline, gpu_spec, gpu_image):
    steps = []
    image = improve(
        gpu_pipeline,
        gpu_spec,
        gpu_image,
        ImprovementParams(iterations=GPU_ITERATIONS),
        on_step=lambda step, total: steps.append((step, total)),
    )
    return SimpleNamespace(image=image, steps=steps)


@pytest.mark.gpu
def test_gpu_improving_keeps_the_size(gpu_result, gpu_spec):
    assert gpu_result.image.size == (gpu_spec.canvas, gpu_spec.canvas)


@pytest.mark.gpu
def test_gpu_improving_does_not_add_module_errors(gpu_result, gpu_spec, gpu_image):
    before = module_errors(gpu_image, gpu_spec)
    after = module_errors(gpu_result.image, gpu_spec)
    print(f"module errors: {before} -> {after} of {gpu_spec.modules ** 2}")
    assert after <= before


@pytest.mark.gpu
def test_gpu_improving_changes_the_image(gpu_result, gpu_image):
    assert not np.array_equal(np.asarray(gpu_result.image), np.asarray(gpu_image))


@pytest.mark.gpu
def test_gpu_steps_arrive_in_order(gpu_result, gpu_spec):
    count = len(gpu_result.steps)
    assert 1 <= count <= GPU_ITERATIONS
    assert gpu_result.steps == [(step, GPU_ITERATIONS) for step in range(1, count + 1)]
    # Ending before the total is only allowed when the early stop was reached.
    if count < GPU_ITERATIONS:
        assert module_errors(gpu_result.image, gpu_spec) == 0


@pytest.mark.gpu
def test_gpu_every_iteration_runs_while_errors_remain(gpu_pipeline, gpu_spec):
    # Mid-gray puts every module in error, and three steps cannot clear them all.
    steps = []
    image = Image.new("RGB", (gpu_spec.canvas, gpu_spec.canvas), (128, 128, 128))
    improve(gpu_pipeline, gpu_spec, image, ImprovementParams(iterations=3), lambda *step: steps.append(step))
    assert steps == [(1, 3), (2, 3), (3, 3)]


@pytest.mark.gpu
def test_gpu_leaves_no_gradient_on_the_vae(gpu_result, gpu_pipeline):
    assert all(parameter.grad is None for parameter in gpu_pipeline.vae.parameters())


@pytest.mark.gpu
def test_gpu_cancel_from_another_thread_stops_within_two_iterations(gpu_pipeline, gpu_spec):
    # Mid-gray, so that the early stop cannot end the loop before the cancel.
    image = Image.new("RGB", (gpu_spec.canvas, gpu_spec.canvas), (128, 128, 128))
    cancel = threading.Event()
    reached = threading.Event()
    steps = []
    steps_when_cancelled = []

    def on_step(step, total):
        steps.append(step)
        if step == 2:
            reached.set()

    def canceller():
        reached.wait(timeout=300)
        steps_when_cancelled.append(steps[-1])
        cancel.set()

    thread = threading.Thread(target=canceller)
    thread.start()
    try:
        with pytest.raises(GenerationCancelled):
            improve(gpu_pipeline, gpu_spec, image, ImprovementParams(iterations=20), on_step, cancel)
    finally:
        reached.set()
        thread.join()

    assert steps_when_cancelled, "the cancel signal was never sent"
    assert steps[-1] - steps_when_cancelled[0] <= 2, steps
    assert steps == list(range(1, steps[-1] + 1))


@pytest.mark.gpu
def test_gpu_an_improvement_job_saves_a_new_scored_version(
    gpu_pipeline, gpu_spec, gpu_image, tmp_path, monkeypatch
):
    monkeypatch.setattr(config, "OUTPUTS_DIR", tmp_path / "outputs")
    before = jobs._score_image(gpu_image, GPU_CONTENT)
    run_id = storage.create_run(GPU_CONTENT, GPU_PROMPT, 1, {"ec": "H"})
    storage.save_image(run_id, "000", gpu_image, 1234, {"ec": "H"}, before.to_dict(), 1.0)
    original = storage.image_path(run_id, "000")
    original_bytes = original.read_bytes()

    # The real improver and scorer, on the worker threads the server uses.
    manager = jobs.JobManager(pipeline_loader=lambda: gpu_pipeline)
    try:
        job = manager.submit_improvement(
            run_id, "000", ImprovementParams(iterations=GPU_ITERATIONS)
        )
        events = list(job.events())
    finally:
        manager.shutdown()

    assert events[-1] == {"type": "job_done"}, events[-1]
    improved = next(event["image"] for event in events if event["type"] == "image_ready")
    assert improved["id"] == "000-improved"
    assert improved["improved_from"] == "000"
    assert improved["report"]["total_reads"] == 24
    assert improved["report"]["expected"] == GPU_CONTENT
    assert improved["score"] == improved["report"]["score"]
    print(f"score: {before.score} -> {improved['score']}")

    assert original.read_bytes() == original_bytes
    run = storage.read_run(run_id)
    assert {image["id"] for image in run["images"]} == {"000", "000-improved"}
    with Image.open(storage.image_path(run_id, "000-improved")) as stored:
        result = stored.convert("RGB")
    assert result.size == (gpu_spec.canvas, gpu_spec.canvas)
    assert module_errors(result, gpu_spec) <= module_errors(gpu_image, gpu_spec)
