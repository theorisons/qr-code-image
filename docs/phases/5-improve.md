# Phase 5: improve from the interface

## Goal

One click runs SR-MPGD on an image and shows the result next to the original.

## Tasks

### 5.1 Improve job

Connect `generation/improve.py` to `/api/runs/{run_id}/images/{image_id}/improve` through the job queue. Save the result as `<id>-improved.png` with its own score and `improved_from`.

Acceptance:
- The original file is unchanged.
- The result has its own `ScoreReport`, and the run lists both.
- Improving twice is refused with a clear message or overwrites predictably, as documented in `docs/architecture.md`.

### 5.2 Improve button

Add "Improve" to the details view, with progress, cancel, and a before and after comparison of images and scores. Extend the Playwright tests.

Acceptance:
- With fake events: the improved image appears and the gallery re-sorts.
- Before and after scores are both shown.

## Phase acceptance

- All backend, frontend and Playwright tests pass.
- With the real backend, improving one image produces a new scored version.

## What the user checks

Open an image in the interface and click "Improve": a new version appears next to the original, with both scores.
