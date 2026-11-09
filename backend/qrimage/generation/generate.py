"""Generate one image hiding a QR code, on the stock ControlNet pipeline."""

import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from PIL import Image

from qrimage import config
from qrimage.qr import QrSpec

if TYPE_CHECKING:
    from diffusers import StableDiffusionControlNetPipeline

# Called with (step, total steps) after each step, step going from 1 to the total.
StepCallback = Callable[[int, int], None]

MAX_SEED = 2**32 - 1


class GenerationCancelled(Exception):
    """The cancel signal was set before the image was finished."""


@dataclass(frozen=True)
class GenerationParams:
    steps: int = config.STEPS
    guidance_scale: float = config.GUIDANCE_SCALE
    controlnet_scale: float = config.CONTROLNET_SCALE
    negative_prompt: str = config.NEGATIVE_PROMPT


def check_request(prompt: str, seed: int, params: GenerationParams) -> None:
    """Raise ValueError on input generate() would refuse."""
    if not prompt.strip():
        raise ValueError("The prompt must not be empty")
    if not 0 <= seed <= MAX_SEED:
        raise ValueError(f"The seed must be between 0 and {MAX_SEED}, got {seed}")
    if params.steps < 1:
        raise ValueError(f"The number of steps must be at least 1, got {params.steps}")


def generate(
    pipeline: "StableDiffusionControlNetPipeline",
    spec: QrSpec,
    prompt: str,
    seed: int,
    params: GenerationParams = GenerationParams(),
    on_step: StepCallback | None = None,
    cancel: threading.Event | None = None,
) -> Image.Image:
    """Return one image of spec.canvas pixels per side.

    Raises GenerationCancelled at the end of the step during which `cancel` was
    set, without decoding a partial image.
    """
    check_request(prompt, seed, params)
    if cancel is not None and cancel.is_set():
        raise GenerationCancelled

    import torch

    def after_step(pipe, index: int, timestep, tensors: dict) -> dict:
        if on_step is not None:
            on_step(index + 1, pipe.num_timesteps)
        if cancel is not None and cancel.is_set():
            raise GenerationCancelled
        return {}

    pipeline.set_progress_bar_config(disable=True)
    # Without slicing, a long content (canvas 1456) needs one 65 GiB buffer and mps
    # refuses it. "auto" still reached 63 GB and swapped; "max" peaked at 43 GiB.
    # At canvas 736, "max" gave the same image for about 6% more time.
    pipeline.enable_attention_slicing("max")
    result = pipeline(
        prompt=prompt,
        negative_prompt=params.negative_prompt,
        image=spec.image,
        width=spec.canvas,
        height=spec.canvas,
        num_inference_steps=params.steps,
        guidance_scale=params.guidance_scale,
        controlnet_conditioning_scale=params.controlnet_scale,
        # A CPU generator gives the same noise on every run; the mps one need not.
        generator=torch.Generator("cpu").manual_seed(seed),
        callback_on_step_end=after_step,
    )
    return result.images[0]
