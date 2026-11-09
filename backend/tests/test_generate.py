"""Tests for generation/generate.py and the ./qr try command."""

import json
import threading
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from qrimage import cli, config
from qrimage.generation import models
from qrimage.generation.generate import GenerationCancelled, GenerationParams, check_request, generate
from qrimage.qr import build_qr
from qrimage.scoring import score as score_module

CONTENT = "https://example.com"
PROMPT = "a watercolor painting of a forest"


class FakePipeline:
    """Runs the callback the way the real pipeline does, without a model."""

    def __init__(self):
        self.calls = []
        self.steps_run = 0
        self.progress_config = None
        self.attention_slicing = None
        self.num_timesteps = None

    def set_progress_bar_config(self, **options):
        self.progress_config = options

    def enable_attention_slicing(self, slice_size="auto"):
        self.attention_slicing = slice_size

    def __call__(self, **options):
        self.calls.append(options)
        self.num_timesteps = options["num_inference_steps"]
        for index in range(self.num_timesteps):
            self.steps_run += 1
            outputs = options["callback_on_step_end"](self, index, 999 - index, {"latents": "x"})
            assert outputs == {}
        size = (options["width"], options["height"])
        return SimpleNamespace(images=[Image.new("RGB", size, "white")])


@pytest.fixture
def spec():
    return build_qr(CONTENT)


@pytest.fixture
def pipeline():
    return FakePipeline()


def test_returns_the_pipeline_image_at_canvas_size(pipeline, spec):
    image = generate(pipeline, spec, PROMPT, 1)
    assert image.size == (spec.canvas, spec.canvas)


def test_passes_the_qr_code_and_the_parameters(pipeline, spec):
    params = GenerationParams(steps=7, guidance_scale=5.0, controlnet_scale=1.1, negative_prompt="ugly")
    generate(pipeline, spec, PROMPT, 1, params)
    options = pipeline.calls[0]
    assert options["prompt"] == PROMPT
    assert options["image"] is spec.image
    assert (options["width"], options["height"]) == (spec.canvas, spec.canvas)
    assert options["num_inference_steps"] == 7
    assert options["guidance_scale"] == 5.0
    assert options["controlnet_conditioning_scale"] == 1.1
    assert options["negative_prompt"] == "ugly"


def test_default_parameters_come_from_the_config():
    params = GenerationParams()
    assert params.steps == config.STEPS
    assert params.guidance_scale == config.GUIDANCE_SCALE
    assert params.controlnet_scale == config.CONTROLNET_SCALE
    assert params.negative_prompt == config.NEGATIVE_PROMPT


def test_seed_sets_the_generator(pipeline, spec):
    generate(pipeline, spec, PROMPT, 1234)
    generate(pipeline, spec, PROMPT, 1234)
    generate(pipeline, spec, PROMPT, 1235)
    first, same, other = (call["generator"] for call in pipeline.calls)
    assert first.device.type == "cpu"
    assert first.initial_seed() == same.initial_seed() == 1234
    assert other.initial_seed() == 1235


def test_steps_are_reported_in_order(pipeline, spec):
    seen = []
    generate(pipeline, spec, PROMPT, 1, GenerationParams(steps=5), on_step=lambda *step: seen.append(step))
    assert seen == [(1, 5), (2, 5), (3, 5), (4, 5), (5, 5)]


def test_the_console_progress_bar_is_off(pipeline, spec):
    generate(pipeline, spec, PROMPT, 1)
    assert pipeline.progress_config == {"disable": True}


def test_attention_slicing_is_on_before_generating(pipeline, spec):
    generate(pipeline, spec, PROMPT, 1)
    assert pipeline.attention_slicing == "max"


def test_cancel_stops_at_the_end_of_the_step(pipeline, spec):
    cancel = threading.Event()

    def on_step(step, total):
        if step == 3:
            cancel.set()

    with pytest.raises(GenerationCancelled):
        generate(pipeline, spec, PROMPT, 1, GenerationParams(steps=10), on_step, cancel)
    assert pipeline.steps_run == 3


def test_cancel_set_beforehand_starts_nothing(pipeline, spec):
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(GenerationCancelled):
        generate(pipeline, spec, PROMPT, 1, cancel=cancel)
    assert pipeline.calls == []


def test_an_unset_cancel_changes_nothing(pipeline, spec):
    generate(pipeline, spec, PROMPT, 1, GenerationParams(steps=4), cancel=threading.Event())
    assert pipeline.steps_run == 4


@pytest.mark.parametrize(
    ("prompt", "seed", "params", "message"),
    [
        ("", 1, GenerationParams(), "prompt"),
        ("   ", 1, GenerationParams(), "prompt"),
        ("x", -1, GenerationParams(), "seed"),
        ("x", 2**32, GenerationParams(), "seed"),
        ("x", 1, GenerationParams(steps=0), "steps"),
    ],
)
def test_bad_requests_are_refused(pipeline, spec, prompt, seed, params, message):
    with pytest.raises(ValueError, match=message):
        check_request(prompt, seed, params)
    with pytest.raises(ValueError, match=message):
        generate(pipeline, spec, prompt, seed, params)
    assert pipeline.calls == []


@pytest.mark.parametrize("seed", [0, 2**32 - 1])
def test_seed_limits_are_accepted(seed):
    check_request("x", seed, GenerationParams())


# ./qr try, with a fake pipeline and a fake score.


class FakeReport:
    score = 75
    successful_reads = 18
    total_reads = 24

    def to_dict(self):
        return {"score": self.score}


@pytest.fixture
def try_setup(tmp_path, monkeypatch, pipeline):
    outputs = tmp_path / "outputs"
    scored = []

    def fake_score(image, expected):
        scored.append((image, expected))
        return FakeReport()

    monkeypatch.setattr(config, "OUTPUTS_DIR", outputs)
    monkeypatch.setattr(models, "load_pipeline", lambda: pipeline)
    monkeypatch.setattr(score_module, "score_image", fake_score)
    return SimpleNamespace(outputs=outputs, scored=scored, pipeline=pipeline)


def only_run(outputs):
    runs = list(outputs.iterdir())
    assert len(runs) == 1
    return runs[0]


def test_try_saves_the_image_and_prints_its_result(try_setup, capsys):
    assert cli.main(["try", PROMPT, "--content", CONTENT, "--seed", "42"]) == 0

    run = only_run(try_setup.outputs)
    out = capsys.readouterr().out
    assert f"Image: {run / '000.png'}" in out
    assert "Seed: 42" in out
    assert "Score: 75 (18 of 24 reads)" in out
    assert "Duration: " in out and out.rstrip().endswith(" s")
    with Image.open(run / "000.png") as saved:
        assert saved.size == (build_qr(CONTENT).canvas,) * 2


def test_try_scores_the_generated_image_against_the_content(try_setup):
    cli.main(["try", PROMPT, "--content", CONTENT])
    image, expected = try_setup.scored[0]
    assert isinstance(image, Image.Image)
    assert expected == CONTENT


def test_try_writes_the_run_files(try_setup):
    cli.main(["try", PROMPT, "--content", CONTENT, "--seed", "42"])
    run = only_run(try_setup.outputs)

    details = json.loads((run / "000.json").read_text())
    assert details["seed"] == 42
    assert details["report"] == {"score": 75}
    assert details["duration_seconds"] >= 0
    assert details["parameters"]["steps"] == config.STEPS

    summary = json.loads((run / "run.json").read_text())
    assert summary["content"] == CONTENT
    assert summary["prompt"] == PROMPT
    assert summary["count"] == 1
    assert summary["parameters"] == details["parameters"]
    assert summary["created_at"]


def test_try_folder_name_follows_the_storage_layout(try_setup):
    cli.main(["try", PROMPT, "--content", CONTENT])
    date, time, run_id = only_run(try_setup.outputs).name.split("-")
    assert len(date) == 8 and date.isdigit()
    assert len(time) == 6 and time.isdigit()
    assert run_id


def test_try_reuses_the_given_seed(try_setup):
    cli.main(["try", PROMPT, "--content", CONTENT, "--seed", "42"])
    assert try_setup.pipeline.calls[0]["generator"].initial_seed() == 42


def test_try_picks_a_seed_when_none_is_given(try_setup, capsys):
    cli.main(["try", PROMPT, "--content", CONTENT])
    used = try_setup.pipeline.calls[0]["generator"].initial_seed()
    assert f"Seed: {used}\n" in capsys.readouterr().out


def test_try_needs_a_content(capsys):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["try", PROMPT])
    assert stopped.value.code == 2
    assert "--content" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["try", PROMPT, "--content", "x" * 5000], "does not fit"),
        (["try", PROMPT, "--content", ""], "must not be empty"),
        (["try", "  ", "--content", CONTENT], "prompt"),
        (["try", PROMPT, "--content", CONTENT, "--seed", "-1"], "seed"),
    ],
)
def test_try_refuses_bad_input_before_loading_models(arguments, message, monkeypatch, capsys):
    def no_load():
        raise AssertionError("the models must not load")

    monkeypatch.setattr(models, "load_pipeline", no_load)
    assert cli.main(arguments) == 1
    assert message in capsys.readouterr().err


def test_try_explains_missing_models(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(config, "MODELS_DIR", tmp_path)
    monkeypatch.setattr(config, "OUTPUTS_DIR", tmp_path / "outputs")
    assert cli.main(["try", PROMPT, "--content", CONTENT]) == 1
    assert "download_models" in capsys.readouterr().err
    assert not (tmp_path / "outputs").exists()


# On the Mac GPU. Few steps keep them short; the image only has to be real.

GPU_PARAMS = GenerationParams(steps=8)
GPU_SEED = 1234


@pytest.fixture(scope="module")
def gpu_pipeline():
    assert models.models_ready(), f"Run download_models() first: weights missing from {config.MODELS_DIR}"
    return models.load_pipeline()


@pytest.fixture(scope="module")
def gpu_spec():
    return build_qr(CONTENT)


@pytest.fixture(scope="module")
def first_run(gpu_pipeline, gpu_spec):
    steps = []
    image = generate(
        gpu_pipeline,
        gpu_spec,
        PROMPT,
        GPU_SEED,
        GPU_PARAMS,
        on_step=lambda step, total: steps.append((step, total)),
    )
    return SimpleNamespace(image=image, steps=steps)


@pytest.mark.gpu
def test_gpu_produces_a_non_black_image_of_canvas_size(first_run, gpu_spec):
    assert first_run.image.size == (gpu_spec.canvas, gpu_spec.canvas)
    pixels = np.asarray(first_run.image.convert("RGB"), dtype=float)
    assert pixels.mean() > 20, f"mean {pixels.mean()}"
    assert pixels.std() > 10, f"standard deviation {pixels.std()}"


@pytest.mark.gpu
def test_gpu_long_content_on_a_large_canvas(gpu_pipeline):
    # Without attention slicing, this canvas fails with "Invalid buffer size: 65.40 GiB".
    long_spec = build_qr("https://example.org/a/longer/path?with=parameters&" + "x" * 100)
    assert long_spec.canvas >= 1400
    image = generate(gpu_pipeline, long_spec, PROMPT, GPU_SEED, GenerationParams(steps=1))
    assert image.size == (long_spec.canvas, long_spec.canvas)
    assert np.asarray(image.convert("RGB"), dtype=float).std() > 5


@pytest.mark.gpu
def test_gpu_runs_without_a_safety_checker(gpu_pipeline):
    assert gpu_pipeline.safety_checker is None


@pytest.mark.gpu
def test_gpu_steps_arrive_in_order(first_run):
    assert first_run.steps == [(step, GPU_PARAMS.steps) for step in range(1, GPU_PARAMS.steps + 1)]


@pytest.mark.gpu
def test_gpu_same_seed_gives_the_same_image(first_run, gpu_pipeline, gpu_spec):
    again = generate(gpu_pipeline, gpu_spec, PROMPT, GPU_SEED, GPU_PARAMS)
    assert np.array_equal(np.asarray(first_run.image), np.asarray(again))


@pytest.mark.gpu
def test_gpu_another_seed_gives_another_image(first_run, gpu_pipeline, gpu_spec):
    other = generate(gpu_pipeline, gpu_spec, PROMPT, GPU_SEED + 1, GPU_PARAMS)
    assert not np.array_equal(np.asarray(first_run.image), np.asarray(other))


@pytest.mark.gpu
def test_gpu_cancel_from_another_thread_stops_within_two_steps(first_run, gpu_pipeline, gpu_spec):
    params = GenerationParams(steps=20)
    cancel = threading.Event()
    reached = threading.Event()
    steps = []
    steps_when_cancelled = []

    def on_step(step, total):
        steps.append(step)
        if step == 3:
            reached.set()

    def canceller():
        reached.wait(timeout=300)
        steps_when_cancelled.append(steps[-1])
        cancel.set()

    thread = threading.Thread(target=canceller)
    thread.start()
    try:
        with pytest.raises(GenerationCancelled):
            generate(gpu_pipeline, gpu_spec, PROMPT, GPU_SEED, params, on_step, cancel)
    finally:
        reached.set()
        thread.join()

    assert steps_when_cancelled, "the cancel signal was never sent"
    assert steps[-1] - steps_when_cancelled[0] <= 2, steps
    assert steps == list(range(1, steps[-1] + 1))

    # A cancelled run leaves the pipeline usable, and unchanged.
    after = generate(gpu_pipeline, gpu_spec, PROMPT, GPU_SEED, GPU_PARAMS)
    assert np.array_equal(np.asarray(first_run.image), np.asarray(after))


@pytest.mark.gpu
def test_gpu_try_command_end_to_end(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(config, "OUTPUTS_DIR", tmp_path / "outputs")
    assert cli.main(["try", PROMPT, "--content", CONTENT, "--seed", "7"]) == 0

    run = only_run(tmp_path / "outputs")
    with Image.open(run / "000.png") as saved:
        assert saved.size == (build_qr(CONTENT).canvas,) * 2
        assert np.asarray(saved.convert("RGB"), dtype=float).mean() > 20

    details = json.loads((run / "000.json").read_text())
    out = capsys.readouterr().out
    assert details["duration_seconds"] > 0
    assert f"Score: {details['report']['score']} (" in out
    assert "Duration: " in out
    assert details["report"]["total_reads"] == 24
