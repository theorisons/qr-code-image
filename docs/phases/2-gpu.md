# Phase 2: generation on the Mac GPU

## Goal

Show that generation works on Apple's GPU, and set defaults from real measurements. This phase downloads about 3.3 GB of models.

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

### 2.3 Feasibility measurements

Write `docs/feasibility.md` from real runs on this Mac: seconds per image and peak memory at float32 and float16, and whether black images appear. Set the defaults in `config.py` from these results. Measurements already recorded in `docs/feasibility-results.json` stay valid, so only run what is missing.

Acceptance:
- Every number in the file comes from a run in this task.
- Defaults in `config.py` match the conclusion written in the file.

## Phase acceptance

- `uv run pytest -m "not gpu"` and `uv run pytest -m gpu` pass.
- `./qr try "a watercolor painting of a forest" --content "https://example.com"` saves a non-black image and prints a score and a duration.

## What the user checks

Run `./qr try "a watercolor painting of a forest" --content "https://example.com"`: an image is saved, and its score and duration are printed. Open `docs/feasibility.md` for the measurements.
