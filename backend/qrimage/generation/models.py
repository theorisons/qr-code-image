"""Download the diffusion models into models/ and load them on the Mac GPU."""

import os
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from qrimage import config

# huggingface_hub reads this once, when it is first imported.
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"

if TYPE_CHECKING:
    from diffusers import StableDiffusionControlNetPipeline

DEVICE = "mps"
PRECISIONS = ("float32", "float16")
PIPELINE_VARIANT = "fp16"
CONTROLNET_SUBFOLDER = "v2"

# Called with (bytes downloaded so far, total bytes to download).
ProgressCallback = Callable[[int, int], None]


class ModelsMissingError(RuntimeError):
    """The weights are not in models/ yet: download_models() has to run first."""


@dataclass(frozen=True)
class ModelSource:
    repo_id: str
    revision: str
    folder: str
    files: tuple[str, ...]

    @property
    def path(self) -> Path:
        return config.MODELS_DIR / self.folder

    def is_present(self) -> bool:
        # huggingface_hub renames a file into place only once it is complete.
        return all((self.path / name).is_file() for name in self.files)


CONTROLNET = ModelSource(
    repo_id="monster-labs/control_v1p_sd15_qrcode_monster",
    revision="560fb7b15d0badb409f8cd578a2bfe63bd4b8046",
    folder="control_v1p_sd15_qrcode_monster",
    files=(
        f"{CONTROLNET_SUBFOLDER}/config.json",
        f"{CONTROLNET_SUBFOLDER}/diffusion_pytorch_model.safetensors",
    ),
)

# The safety checker is left out on purpose: generation does not use it.
PIPELINE = ModelSource(
    repo_id="Lykon/dreamshaper-8",
    revision="a7e52b98680b1ba8ff7bce97c7f9f2e2e5337917",
    folder="dreamshaper-8",
    files=(
        "model_index.json",
        "feature_extractor/preprocessor_config.json",
        "scheduler/scheduler_config.json",
        "text_encoder/config.json",
        f"text_encoder/model.{PIPELINE_VARIANT}.safetensors",
        "tokenizer/merges.txt",
        "tokenizer/special_tokens_map.json",
        "tokenizer/tokenizer_config.json",
        "tokenizer/vocab.json",
        "unet/config.json",
        f"unet/diffusion_pytorch_model.{PIPELINE_VARIANT}.safetensors",
        "vae/config.json",
        f"vae/diffusion_pytorch_model.{PIPELINE_VARIANT}.safetensors",
    ),
)

SOURCES = (CONTROLNET, PIPELINE)


def models_ready() -> bool:
    """Whether every model file is on disk. Never touches the network."""
    return all(source.is_present() for source in SOURCES)


def _silent_byte_bar(report: Callable[[int], None], sink) -> type:
    """A tqdm class for snapshot_download that prints nothing and reports bytes.

    snapshot_download opens three bars: files done, bytes received and bytes
    written to disk. Only the last one always moves and matches the file sizes.
    """
    from tqdm.auto import tqdm

    class ByteBar(tqdm):
        def __init__(self, *args, **kwargs):
            self._reports_bytes = (kwargs.get("desc") or "").startswith("Reconstructing")
            super().__init__(*args, **{**kwargs, "file": sink})

        def update(self, n=1):
            displayed = super().update(n)
            if self._reports_bytes and n:
                report(int(n))
            return displayed

    return ByteBar


def download_models(on_progress: ProgressCallback | None = None) -> None:
    """Download whatever is missing. Makes no network call when nothing is."""
    missing = [source for source in SOURCES if not source.is_present()]
    if not missing:
        return

    from huggingface_hub import snapshot_download

    def fetch(source: ModelSource, **options):
        return snapshot_download(
            source.repo_id,
            revision=source.revision,
            local_dir=source.path,
            allow_patterns=list(source.files),
            **options,
        )

    total = 0
    downloaded = 0
    lock = threading.Lock()

    def report(count: int) -> None:
        nonlocal downloaded
        # Files arrive on several threads; the lock keeps the reports in order.
        with lock:
            downloaded = min(downloaded + count, total)
            if on_progress is not None:
                on_progress(downloaded, total)

    with open(os.devnull, "w") as sink:
        bar = _silent_byte_bar(report, sink)
        silent_bar = _silent_byte_bar(lambda count: None, sink)
        total = sum(
            entry.file_size or 0
            for source in missing
            for entry in fetch(source, dry_run=True, tqdm_class=silent_bar)
            if entry.will_download
        )
        for source in missing:
            fetch(source, tqdm_class=bar)

    if on_progress is not None and downloaded < total:
        on_progress(total, total)


def load_pipeline(precision: str | None = None) -> "StableDiffusionControlNetPipeline":
    """Load the ControlNet pipeline on the GPU, from models/ only."""
    precision = precision or config.PRECISION
    if precision not in PRECISIONS:
        raise ValueError(f"precision must be one of {PRECISIONS}, not {precision!r}")
    if not models_ready():
        raise ModelsMissingError(f"Models missing from {config.MODELS_DIR}: run download_models().")

    import torch
    from diffusers import ControlNetModel, StableDiffusionControlNetPipeline

    if not torch.backends.mps.is_available():
        raise RuntimeError("The Apple GPU (mps) is not available.")

    dtype = getattr(torch, precision)
    controlnet = ControlNetModel.from_pretrained(
        CONTROLNET.path / CONTROLNET_SUBFOLDER,
        torch_dtype=dtype,
        local_files_only=True,
    )
    pipeline = StableDiffusionControlNetPipeline.from_pretrained(
        PIPELINE.path,
        controlnet=controlnet,
        variant=PIPELINE_VARIANT,
        torch_dtype=dtype,
        safety_checker=None,
        requires_safety_checker=False,
        local_files_only=True,
    )
    return pipeline.to(DEVICE)
