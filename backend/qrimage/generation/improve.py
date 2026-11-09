"""Improve the scannability of an existing image with SR-MPGD (DiffQRCoder).

The image is encoded with the VAE, then its latents follow the gradient of the
scanning loss, measured module by module on the decoded image.
"""

import threading
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np
from PIL import Image

from qrimage import config
from qrimage.generation.generate import GenerationCancelled, StepCallback
from qrimage.qr import QrSpec

if TYPE_CHECKING:
    import torch
    from diffusers import StableDiffusionControlNetPipeline


@dataclass(frozen=True)
class ImprovementParams:
    iterations: int = config.SRMPGD_ITERATIONS
    learning_rate: float = config.SRMPGD_LEARNING_RATE
    scanning_weight: float = config.SRMPGD_SCANNING_WEIGHT


def check_improvement(spec: QrSpec, image: Image.Image, params: ImprovementParams) -> None:
    """Raise ValueError on input improve() would refuse."""
    if image.size != (spec.canvas, spec.canvas):
        raise ValueError(f"The image must be {spec.canvas} pixels per side, got {image.size}")
    if params.iterations < 1:
        raise ValueError(f"The number of iterations must be at least 1, got {params.iterations}")
    if params.learning_rate <= 0:
        raise ValueError(f"The learning rate must be positive, got {params.learning_rate}")


def _to_tensor(image: Image.Image) -> "torch.Tensor":
    """Return a 1x3xHxW float tensor with values from 0 to 1, on the CPU."""
    import torch

    pixels = np.asarray(image.convert("RGB"), dtype=np.float32) / 255
    return torch.from_numpy(pixels).permute(2, 0, 1).unsqueeze(0)


def _binary_code(spec: QrSpec) -> "torch.Tensor":
    """Return the code without its padding: 1x1xHxW, 0 for dark and 1 for light."""
    from qrimage.generation.third_party.diffqrcoder.image_processor import crop_padding, image_binarize

    return crop_padding(image_binarize(_to_tensor(spec.image)), spec.padding)


def _count_errors(extractor, cropped_image: "torch.Tensor", code: "torch.Tensor") -> int:
    from qrimage.generation.third_party.diffqrcoder.image_processor import convert_to_gray

    return int(extractor(convert_to_gray(cropped_image.detach()), code).sum().item())


def module_errors(image: Image.Image, spec: QrSpec) -> int:
    """Count the modules of `image` too bright or too dark for the code in `spec`."""
    import torch

    from qrimage.generation.third_party.diffqrcoder.image_processor import crop_padding
    from qrimage.generation.third_party.diffqrcoder.losses.scanning_robust_loss import QRCodeErrorExtractor

    with torch.no_grad():
        cropped = crop_padding(_to_tensor(image), spec.padding)
        return _count_errors(QRCodeErrorExtractor(spec.module_px), cropped, _binary_code(spec))


def improve(
    pipeline: "StableDiffusionControlNetPipeline",
    spec: QrSpec,
    image: Image.Image,
    params: ImprovementParams = ImprovementParams(),
    on_step: StepCallback | None = None,
    cancel: threading.Event | None = None,
) -> Image.Image:
    """Return a copy of `image`, of the same size, with fewer modules in error.

    Stops early once no module is in error, so `on_step` may end before the total.
    The result never has more errors than `image`: if the VAE round trip alone
    would make it worse, `image` comes back unchanged. Raises GenerationCancelled
    at the end of the iteration during which `cancel` was set.
    """
    check_improvement(spec, image, params)
    if cancel is not None and cancel.is_set():
        raise GenerationCancelled

    import torch

    from qrimage.generation.third_party.diffqrcoder.image_processor import crop_padding
    from qrimage.generation.third_party.diffqrcoder.srpg import ScanningRobustGuidance

    vae = pipeline.vae
    device, dtype = vae.device, vae.dtype
    scaling = vae.config.scaling_factor
    denormalize = pipeline.image_processor.denormalize

    guidance = ScanningRobustGuidance(
        module_size=spec.module_px,
        scanning_robust_guidance_scale=params.scanning_weight,
    ).to(device=device, dtype=dtype)
    extractor = guidance.scanning_robust_loss_fn.module_error_extractor

    reference = _to_tensor(image).to(device=device, dtype=dtype)
    code = _binary_code(spec).to(device=device, dtype=dtype)

    def decode(tensor: "torch.Tensor") -> "torch.Tensor":
        return vae.decode(tensor / scaling, return_dict=True).sample

    with torch.no_grad():
        encoded = vae.encode(reference * 2 - 1).latent_dist.mode() * scaling
    latents = encoded.clone().requires_grad_(True)
    optimizer = torch.optim.SGD([latents], lr=params.learning_rate)

    # The errors do not always go down from one iteration to the next.
    best_errors = None
    best_latents = None
    step = 0
    while True:
        cropped = crop_padding(denormalize(decode(latents)), spec.padding)
        errors = _count_errors(extractor, cropped, code)
        if best_errors is None or errors < best_errors:
            best_errors = errors
            best_latents = latents.detach().clone()
        if errors == 0 or step == params.iterations:
            break

        loss = guidance.compute_loss(cropped, code)
        # autograd.grad rather than backward(): .grad stays empty on the VAE weights.
        latents.grad = torch.autograd.grad(loss, latents)[0]
        optimizer.step()

        step += 1
        if on_step is not None:
            on_step(step, params.iterations)
        if cancel is not None and cancel.is_set():
            raise GenerationCancelled

    with torch.no_grad():
        result = pipeline.image_processor.postprocess(decode(best_latents), output_type="pil")[0]
    return result if module_errors(result, spec) <= module_errors(image, spec) else image.copy()
