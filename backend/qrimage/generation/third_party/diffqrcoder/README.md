# DiffQRCoder (reused code)

These files come from <https://github.com/jwliao1209/DiffQRCoder>, commit `e24ea73ee2e13c7e6e87cb422e8b11784e70ae00`. Its README states the MIT license.

| File here | Upstream file |
|---|---|
| `srpg.py` | `diffqrcoder/srpg.py` |
| `image_processor.py` | `diffqrcoder/image_processor.py` |
| `losses/scanning_robust_loss.py` | `diffqrcoder/losses/scanning_robust_loss.py` |

`losses/__init__.py` is shortened from upstream, since `personalized_code_loss.py` and `perceptual_loss.py` are not kept.

## Changes from upstream

Unneeded imports were removed, and the import in `srpg.py` is relative.

The perceptual term and its VGG16 were removed, marked `Local change` in `srpg.py`, where `ScanningRobustPerceptualGuidance` became `ScanningRobustGuidance`. Upstream, that term wraps its losses in `torch.tensor`, which cuts the gradient, and a version with a gradient brought nothing in `docs/feasibility.md`.

The SR-MPGD loop of `pipeline_diffqrcoder.py` is adapted in `generation/improve.py`.

## Paper

Jia-Wei Liao, Winston Wang, Tzu-Sian Wang, Li-Xuan Peng, Ju-Hsian Weng, Cheng-Fu Chou, Jun-Cheng Chen. *DiffQRCoder: Diffusion-based Aesthetic QR Code Generation with Scanning Robustness Guided Iterative Refinement.* IEEE/CVF Winter Conference on Applications of Computer Vision (WACV), 2025. <https://arxiv.org/abs/2409.06355>
