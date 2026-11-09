# Phase 1: project setup and score

## Goal

A Python project that scores any image honestly, with no model and no GPU.

## Tasks

### 1.1 Project setup

Create the uv project at the root (Python 3.12, package in `backend/qrimage`), following the layout in `docs/architecture.md`. Dependencies: torch, torchvision, diffusers, transformers, accelerate, safetensors, opencv-contrib-python-headless 4.x (for WeChat), zxing-cpp, pyobjc-framework-Vision, qrcode, pillow, numpy, fastapi, uvicorn, sse-starlette, pytest, httpx, and scikit-image as a dev dependency for test photos. `uv` is already installed. Extend `.gitignore` for Python, `outputs/`, `models/`. Create `./qr`, dispatching subcommands to `backend/qrimage/cli.py`. Register the pytest `gpu` marker.

Acceptance:
- `uv sync` succeeds, and `uv.lock` exists.
- `uv run python -c "import torch; print(torch.backends.mps.is_available())"` prints `True`.
- `uv run pytest -m "not gpu"` runs without configuration errors.

### 1.2 QR builder

Implement `backend/qrimage/qr.py` as specified in "QR geometry". Use the smallest QR version that fits. Raise a clear error when the content cannot fit.

Acceptance:
- For several contents and for levels M and H: `canvas` is a multiple of 8, the geometry formula holds, and padding is at least 3.9 modules.
- Every module is exactly on the `module_px` grid, checked on the pixels.
- A version 3 code gives canvas 736 and padding 78.
- zxing-cpp decodes the output back to the exact content.

### 1.3 Phone-like conditions

Implement the eight conditions in `scoring/conditions.py`. Each is a pure function from a PIL image to a PIL image, with a `name` and `label`. `small` resizes to about 200 px.

Acceptance:
- Exactly the eight names of `docs/architecture.md`.
- Each is deterministic: same input, same output.
- Each changes the image, except `full`.
- None modifies its input.

### 1.4 Readers

Implement the three readers in `scoring/readers.py`, behind one interface returning decoded strings. Apple Vision goes through pyobjc. WeChat model files are fetched from `WeChatCV/opencv_3rdparty` (branch `wechat_qrcode`) into `models/wechat/` on first use. A reader error returns nothing and never raises.

Acceptance:
- Each reader decodes a clean QR code to its exact content.
- Each returns nothing on a photo without a QR code.
- Each handles a non-ASCII content correctly.

### 1.5 Score and command line

Implement `score_image` as specified in "Score", and `./qr score <image> "<content>"`, which prints a table of conditions and readers and the final score. Write the trust tests in `backend/tests/test_score_trust.py`. Photos come from `skimage.data`. If a classic QR code fails a condition, soften that condition, and never the test.

Acceptance:
- Classic QR codes, at least five contents, levels M and H: score exactly 100.
- At least three real photos: score exactly 0.
- A QR code holding other content: score exactly 0, and reads are reported as `wrong_content`.
- A QR code progressively covered with noise, on fine levels and several seeds: the score starts at 100, ends at 0, and never rises by more than 15 points from one level to the next. Small rises are expected, because readers are unstable near their failure point.
- The JSON output matches "Score" in `docs/architecture.md`.

## Phase acceptance

- `uv run pytest -m "not gpu"` passes.
- `./qr score` on a classic QR code prints 100, and on a photo prints 0.

## What the user checks

Run `uv run pytest -m "not gpu"`: all tests pass.

Run `./qr score` on the sample files named at the end of the phase: 100 for the QR code, 0 for the photo, with a table of conditions and readers.
