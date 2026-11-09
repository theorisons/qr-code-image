# Phase 2: generation on the Mac GPU

## Goal

Show that generation and SR-MPGD work on Apple's GPU, and set defaults from real measurements. This phase downloads about 4.2 GB of models.

## Tasks

### 2.1 Models

Implement `generation/models.py`: download `monster-labs/control_v1p_sd15_qrcode_monster` (subfolder `v2`) and `Lykon/dreamshaper-8` (fp16 variant) into `models/`, with progress. Load them for the `mps` device. Precision is one setting, default float32.

Acceptance:
- A second load makes no network call (`HF_HUB_OFFLINE=1` works).
- No weights are tracked by git.
- A progress callback reports bytes downloaded.

### 2.2 Generation

Implement `generation/generate.py` on the stock `StableDiffusionControlNetPipeline`: takes a `QrSpec`, prompt, seed and parameters, reports each step through a callback, and stops on a cancel signal. Add `./qr try "<prompt>" --content "<text>"`, which generates one image, saves it and prints its score and duration. No safety checker.

Acceptance:
- A `gpu` test produces one non-black image of `canvas` size.
- The same seed and parameters give the same image.
- Cancelling mid-generation stops within two steps.
- Step callbacks arrive in order.

### 2.3 SR-MPGD

Copy from `github.com/jwliao1209/DiffQRCoder` (commit `e24ea73`) into `generation/third_party/diffqrcoder/`: `srpg.py`, `image_processor.py`, `losses/scanning_robust_loss.py`, `losses/perceptual_loss.py`, with a note of origin and paper citation. Remove the imports that are not needed. Implement `generation/improve.py`: encode the image with the VAE, run the SR-MPGD loop from their `pipeline_diffqrcoder.py`, stop early when no module is in error, decode. Make the perceptual term switchable between the original and a fixed version using `torch.stack` (the original wraps the losses in `torch.tensor`, which cuts the gradient).

Acceptance:
- On CPU with small tensors: the scanning loss gradient is non-zero, and the fixed perceptual term gives a non-zero gradient where the original gives zero.
- A `gpu` test: improving a generated image returns the same size and does not lower the module error count.
- Progress and cancel work as in 2.2.

### 2.4 Feasibility measurements

Write `docs/feasibility.md` from real runs on this Mac: seconds per image and peak memory at float32 and float16, whether black images appear, seconds per SR-MPGD iteration, score before and after, original and fixed perceptual term on at least five images. Set the defaults in `config.py` from these results. If the fixed perceptual term brings nothing, remove it and VGG16.

This task downloads the VGG16 weights if they are absent (about 0.53 GB, part of the download the user approved for this phase): `https://download.pytorch.org/models/vgg16-397923af.pth` into `models/torch/checkpoints/`. Measurements already recorded in `docs/feasibility-results.json` stay valid, so only run what is missing.

Acceptance:
- Every number in the file comes from a run in this task.
- Defaults in `config.py` match the conclusion written in the file.

## Phase acceptance

- `uv run pytest -m "not gpu"` and `uv run pytest -m gpu` pass.
- `./qr try "a watercolor painting of a forest" --content "https://example.com"` saves a non-black image and prints a score and a duration.

## What the user checks

Run `./qr try "a watercolor painting of a forest" --content "https://example.com"`: an image is saved, and its score and duration are printed. Open `docs/feasibility.md` for the measurements.
