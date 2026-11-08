# Phase 4: web interface

## Goal

The interface in English: start a run, watch images arrive sorted by score, open one, find past runs.

## Tasks

### 4.1 Frontend setup

Create `frontend/` with Next.js 16, TypeScript and Tailwind, bound to `127.0.0.1:3765`, telemetry off. Add typed API client and SSE helper matching `docs/architecture.md`, and a fake backend for tests.

Acceptance:
- `npm run build` and `npm run lint` pass.
- The fake backend serves the same routes and event shapes as the real one.

### 4.2 Run form

Content, prompt, number of images, Generate and Cancel. A closed "Advanced" section: Discreet to Readable slider (ControlNet strength 1.1 to 1.5), error correction, steps, guidance, negative prompt, seed. A hint that prompts work best in English, and a warning when the content is too long to hide well.

Acceptance:
- Empty content or prompt blocks submission with a message.
- Advanced is closed by default, and its defaults come from the backend.

### 4.3 Live gallery

Progress, and a grid where each image appears when ready, always sorted by score, best first.

Acceptance:
- With fake events: images appear one at a time without waiting for the end.
- The order is right after every new image.
- Cancelling keeps the images already shown.

### 4.4 Image details

Clicking opens a large view with the score, a table of conditions and readers, and a full-resolution download.

Acceptance:
- The table shows each condition and reader, and `wrong_content` is distinct from `not_found`.
- The download returns the original PNG.

### 4.5 History

A simple view listing past runs and reopening one.

Acceptance:
- Runs appear newest first, and reopening shows images sorted by score.
- An empty history shows a clear message.

### 4.6 Browser tests

Install Playwright and its Chromium (about 170 MB). Write end-to-end tests against the fake backend covering 4.2 to 4.5, and add the command to `AGENTS.md`.

Acceptance:
- The tests pass headless, and they fail when sorting is deliberately broken.

## Phase acceptance

- Build, lint and Playwright tests pass.
- With the real backend, the page loads and a one-image run appears with its score.

## What the user checks

Run the start command named at the end of the phase, open `http://127.0.0.1:3765`, and generate two images: they appear one by one, sorted by score, and one can be opened and downloaded.
