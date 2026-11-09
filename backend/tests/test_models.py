"""Tests for the model download and loading in generation/models.py."""

import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from qrimage import config
from qrimage.generation import models

ROOT = Path(__file__).resolve().parents[2]
WEIGHT_SUFFIXES = (".safetensors", ".ckpt", ".bin", ".pt", ".pth", ".caffemodel")


def fill(source: models.ModelSource, names=None) -> None:
    for name in names if names is not None else source.files:
        path = source.path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")


@pytest.fixture
def models_dir(tmp_path, monkeypatch) -> Path:
    monkeypatch.setattr(config, "MODELS_DIR", tmp_path)
    return tmp_path


class FakeHub:
    """Stands in for snapshot_download and opens the bars the real one opens."""

    def __init__(self, file_size=1000):
        self.file_size = file_size
        self.real_calls = []

    def __call__(self, repo_id, *, revision, local_dir, allow_patterns, dry_run=False, tqdm_class=None):
        if dry_run:
            return [
                SimpleNamespace(
                    file_size=self.file_size,
                    filename=name,
                    will_download=not (Path(local_dir) / name).is_file(),
                )
                for name in allow_patterns
            ]

        self.real_calls.append((repo_id, revision, Path(local_dir), tuple(allow_patterns)))
        byte_options = {"total": 0, "initial": 0, "unit": "B", "unit_scale": True}
        received = tqdm_class(desc="Downloading bytes", **byte_options)
        written = tqdm_class(desc="Reconstructing (incomplete total...)", **byte_options)
        files = tqdm_class(desc=f"Fetching {len(allow_patterns)} files", total=len(allow_patterns))
        todo = [name for name in allow_patterns if not (Path(local_dir) / name).is_file()]

        def write(name):
            # Network bytes differ from file sizes and must not be counted.
            received.update(self.file_size // 3)
            for _ in range(4):
                written.update(self.file_size // 4)
            path = Path(local_dir) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"x")
            files.update(1)

        workers = [threading.Thread(target=write, args=(name,)) for name in todo]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join()
        return str(local_dir)


@pytest.fixture
def fake_hub(monkeypatch) -> FakeHub:
    import huggingface_hub

    hub = FakeHub()
    monkeypatch.setattr(huggingface_hub, "snapshot_download", hub)
    return hub


def expected_total(hub: FakeHub, sources=models.SOURCES) -> int:
    return sum(len(source.files) for source in sources) * hub.file_size


def test_sources_are_the_requested_models():
    assert models.CONTROLNET.repo_id == "monster-labs/control_v1p_sd15_qrcode_monster"
    assert all(name.startswith("v2/") for name in models.CONTROLNET.files)
    assert models.PIPELINE.repo_id == "Lykon/dreamshaper-8"


def test_only_fp16_pipeline_weights_are_downloaded():
    weights = [name for name in models.PIPELINE.files if name.endswith(".safetensors")]
    assert {name.split("/")[0] for name in weights} == {"text_encoder", "unet", "vae"}
    assert all(".fp16." in name for name in weights)


def test_sources_are_pinned_to_a_commit():
    for source in models.SOURCES:
        assert len(source.revision) == 40


def test_sources_land_in_the_models_folder():
    for source in models.SOURCES:
        assert source.path.parent == ROOT / "models"


def test_models_ready_needs_every_file(models_dir):
    assert not models.models_ready()
    fill(models.CONTROLNET)
    assert not models.models_ready()
    fill(models.PIPELINE, models.PIPELINE.files[:-1])
    assert not models.models_ready()
    fill(models.PIPELINE)
    assert models.models_ready()


def test_download_uses_the_exact_file_lists(models_dir, fake_hub):
    models.download_models()
    assert fake_hub.real_calls == [
        (source.repo_id, source.revision, source.path, source.files) for source in models.SOURCES
    ]
    assert models.models_ready()


def test_progress_reports_bytes_written(models_dir, fake_hub):
    reports = []
    models.download_models(lambda done, total: reports.append((done, total)))

    total = expected_total(fake_hub)
    assert reports, "the callback was never called"
    assert {report[1] for report in reports} == {total}
    assert reports[0][0] == fake_hub.file_size // 4
    assert reports[-1] == (total, total)
    # One report per write, so the network bar and the file count were left out.
    assert len(reports) == 4 * sum(len(source.files) for source in models.SOURCES)


def test_progress_only_goes_up_with_concurrent_files(models_dir, fake_hub):
    reports = []
    models.download_models(lambda done, total: reports.append(done))
    assert reports == sorted(reports)


def test_progress_counts_only_what_is_missing(models_dir, fake_hub):
    fill(models.CONTROLNET)
    fill(models.PIPELINE, models.PIPELINE.files[:2])
    reports = []
    models.download_models(lambda done, total: reports.append((done, total)))

    total = (len(models.PIPELINE.files) - 2) * fake_hub.file_size
    assert reports[-1] == (total, total)
    assert [call[0] for call in fake_hub.real_calls] == [models.PIPELINE.repo_id]


def test_progress_ends_at_the_total_when_bars_fall_short(models_dir, fake_hub):
    # File sizes that do not divide by four leave the last report under the total.
    fake_hub.file_size = 1003
    reports = []
    models.download_models(lambda done, total: reports.append((done, total)))
    total = expected_total(fake_hub)
    assert reports[-1] == (total, total)


def test_download_does_nothing_when_models_are_present(models_dir, monkeypatch):
    import huggingface_hub

    def no_network(*args, **kwargs):
        raise AssertionError("snapshot_download must not be called")

    monkeypatch.setattr(huggingface_hub, "snapshot_download", no_network)
    for source in models.SOURCES:
        fill(source)

    reports = []
    models.download_models(lambda done, total: reports.append((done, total)))
    assert reports == []


def test_load_refuses_when_models_are_missing(models_dir):
    with pytest.raises(models.ModelsMissingError):
        models.load_pipeline()


def test_load_refuses_an_unknown_precision(models_dir):
    with pytest.raises(ValueError, match="precision"):
        models.load_pipeline("float8")


class FakeLoaded:
    def __init__(self, **options):
        self.options = options
        self.device = None

    def to(self, device):
        self.device = device
        return self


@pytest.fixture
def fake_diffusers(models_dir, monkeypatch):
    import diffusers
    import torch

    for source in models.SOURCES:
        fill(source)

    calls = {}

    def recorder(name):
        def from_pretrained(path, **options):
            calls[name] = (Path(path), options)
            return FakeLoaded(**options)

        return SimpleNamespace(from_pretrained=from_pretrained)

    monkeypatch.setattr(diffusers, "ControlNetModel", recorder("controlnet"))
    monkeypatch.setattr(diffusers, "StableDiffusionControlNetPipeline", recorder("pipeline"))
    monkeypatch.setattr(torch.backends.mps, "is_available", lambda: True)
    return calls


def test_load_defaults_to_float32_from_config(fake_diffusers):
    import torch

    pipeline = models.load_pipeline()
    assert pipeline.device == "mps"
    assert fake_diffusers["controlnet"][1]["torch_dtype"] is torch.float32
    assert fake_diffusers["pipeline"][1]["torch_dtype"] is torch.float32


def test_precision_is_one_setting(fake_diffusers, monkeypatch):
    import torch

    monkeypatch.setattr(config, "PRECISION", "float16")
    models.load_pipeline()
    assert fake_diffusers["controlnet"][1]["torch_dtype"] is torch.float16
    assert fake_diffusers["pipeline"][1]["torch_dtype"] is torch.float16


def test_explicit_precision_overrides_the_setting(fake_diffusers):
    import torch

    models.load_pipeline("float16")
    assert fake_diffusers["pipeline"][1]["torch_dtype"] is torch.float16


def test_load_reads_local_files_without_a_safety_checker(fake_diffusers):
    models.load_pipeline()
    controlnet_path, controlnet_options = fake_diffusers["controlnet"]
    pipeline_path, pipeline_options = fake_diffusers["pipeline"]

    assert controlnet_path == models.CONTROLNET.path / "v2"
    assert controlnet_options["local_files_only"] is True
    assert pipeline_path == models.PIPELINE.path
    assert pipeline_options["local_files_only"] is True
    assert pipeline_options["variant"] == "fp16"
    assert pipeline_options["safety_checker"] is None
    assert isinstance(pipeline_options["controlnet"], FakeLoaded)


def test_telemetry_is_off_after_import():
    env = {key: value for key, value in os.environ.items() if key != "HF_HUB_DISABLE_TELEMETRY"}
    script = (
        "import os, qrimage.generation.models\n"
        "import huggingface_hub.constants as c\n"
        "print(os.environ['HF_HUB_DISABLE_TELEMETRY'], c.HF_HUB_DISABLE_TELEMETRY)\n"
    )
    result = subprocess.run(
        [sys.executable, "-P", "-c", script], env=env, capture_output=True, text=True, timeout=120
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == ["1", "True"]


def test_no_weights_are_tracked_by_git():
    tracked = subprocess.run(
        ["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.splitlines()
    assert [name for name in tracked if name.startswith("models/")] == []
    assert [name for name in tracked if name.endswith(WEIGHT_SUFFIXES)] == []


@pytest.mark.parametrize("source", models.SOURCES, ids=lambda source: source.folder)
def test_model_files_are_ignored_by_git(source):
    for name in source.files:
        relative = source.path.relative_to(ROOT) / name
        result = subprocess.run(["git", "check-ignore", "-q", str(relative)], cwd=ROOT)
        assert result.returncode == 0, f"{relative} is not ignored"


# Records every attempt to reach the network, then blocks it.
LOAD_WITHOUT_NETWORK = """
import json, socket, sys

attempts = []
real_connect = socket.socket.connect

def blocked_lookup(host, *args, **kwargs):
    attempts.append(f"lookup {host}")
    raise OSError("network blocked by the test")

def guarded_connect(self, address):
    if self.family == socket.AF_UNIX:
        return real_connect(self, address)
    attempts.append(f"connect {address}")
    raise OSError("network blocked by the test")

socket.getaddrinfo = blocked_lookup
socket.socket.connect = guarded_connect
socket.socket.connect_ex = guarded_connect

import torch
from qrimage.generation.models import load_pipeline

pipeline = load_pipeline(sys.argv[1])
print("RESULT " + json.dumps({
    "attempts": attempts,
    "devices": sorted({
        part.device.type
        for part in (pipeline.unet, pipeline.controlnet, pipeline.vae, pipeline.text_encoder)
    }),
    "dtype": str(pipeline.unet.dtype),
    "controlnet_dtype": str(pipeline.controlnet.dtype),
    "safety_checker": pipeline.safety_checker is None,
    "pipeline": type(pipeline).__name__,
}))
"""


def load_in_clean_process(precision: str, offline: bool) -> dict:
    assert models.models_ready(), f"Run download_models() first: weights missing from {config.MODELS_DIR}"
    env = {key: value for key, value in os.environ.items() if key != "HF_HUB_OFFLINE"}
    if offline:
        env["HF_HUB_OFFLINE"] = "1"
    result = subprocess.run(
        [sys.executable, "-P", "-c", LOAD_WITHOUT_NETWORK, precision],
        env=env,
        capture_output=True,
        text=True,
        timeout=420,
    )
    assert result.returncode == 0, result.stderr[-4000:]
    line = next(line for line in result.stdout.splitlines() if line.startswith("RESULT "))
    return json.loads(line.removeprefix("RESULT "))


@pytest.mark.gpu
@pytest.mark.parametrize("offline", [True, False], ids=["offline-env", "default-env"])
def test_second_load_makes_no_network_call(offline):
    loaded = load_in_clean_process("float32", offline)
    assert loaded["attempts"] == []
    assert loaded["devices"] == ["mps"]
    assert loaded["dtype"] == "torch.float32"
    assert loaded["controlnet_dtype"] == "torch.float32"
    assert loaded["safety_checker"] is True
    assert loaded["pipeline"] == "StableDiffusionControlNetPipeline"


@pytest.mark.gpu
def test_float16_loads_on_the_gpu():
    loaded = load_in_clean_process("float16", offline=True)
    assert loaded["attempts"] == []
    assert loaded["devices"] == ["mps"]
    assert loaded["dtype"] == "torch.float16"
    assert loaded["controlnet_dtype"] == "torch.float16"


@pytest.mark.gpu
def test_weights_on_disk_are_not_tracked_by_git():
    assert models.models_ready()
    tracked = subprocess.run(
        ["git", "ls-files", "--", "models"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout
    assert tracked == ""
