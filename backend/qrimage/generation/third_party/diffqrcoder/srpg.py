import torch
from torch import nn

from .losses import ScanningRobustLoss


GRADIENT_SCALE = 100


# Local change: the perceptual term and its VGG16 are removed. Upstream, that term
# has no gradient. See docs/feasibility.md.
class ScanningRobustGuidance(nn.Module):
    def __init__(
        self,
        module_size: int = 20,
        scanning_robust_guidance_scale: int = 500,
    ):
        super().__init__()
        self.module_size = module_size
        self.scanning_robust_guidance_scale = scanning_robust_guidance_scale
        self.scanning_robust_loss_fn = ScanningRobustLoss(module_size=module_size)

    def compute_loss(self, image: torch.Tensor, qrcode: torch.Tensor) -> torch.Tensor:
        return self.scanning_robust_guidance_scale * self.scanning_robust_loss_fn(image, qrcode) * GRADIENT_SCALE

    def compute_score(self, latents: torch.Tensor, image: torch.Tensor, qrcode: torch.Tensor) -> torch.Tensor:
        loss = self.compute_loss(image, qrcode)
        return torch.autograd.grad(loss, latents)[0] / GRADIENT_SCALE
