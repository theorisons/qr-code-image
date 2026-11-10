# Phase 8: end-to-end check and measurements

## Goal

Prove the whole product works, and produce the numbers for the video.

## Tasks

### 8.1 End-to-end run

With the real backend and real GPU, drive the real interface in Playwright: submit, watch images arrive, confirm the on-screen order matches the scores in `outputs/`, open one, download it, improve it.

Acceptance:
- At least three real images, in score order on screen after each arrival.
- Scores on screen equal the stored `ScoreReport` values.
- A classic QR code and a photo, run through the same scoring, give 100 and 0.

### 8.2 Error correction comparison

Compare levels H and M with at least ten images each, same prompts and seeds, on default settings. Set the default in `config.py`, and record the numbers.

An image takes about 90 s and a foreground command at most 10 minutes. In 8.2 and 8.3, run the images in small batches of at most 4 per command, each batch adding its results to the saved data and skipping images already done, so an interrupted run can continue. Record in `docs/benchmark.md` whether the Mac was on mains power during the timed runs, read from `pmset -g batt`.

Acceptance:
- Results are in `docs/benchmark.md`, and the default matches the conclusion.

### 8.3 Video numbers

Generate 50 images over five varied prompts with default settings. Record seconds per image, the share of images scoring 50 or more, the score distribution, and the same after SR-MPGD on the images below 50. Add a short summary to the README.

Acceptance:
- Every number comes from a run in this task, and the raw per-image data is saved in `docs/benchmark.json`.
- `docs/benchmark.md` says these are computer scores on this one Mac.

## Phase acceptance

- All test suites pass, including `gpu` and Playwright.
- The numbers in `docs/benchmark.md` match `docs/benchmark.json`.

## What the user checks

Read `docs/benchmark.md` for the time per image and the scan rate. Run `./qr start` and generate a few images.
