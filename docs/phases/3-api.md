# Phase 3: local API

## Goal

A backend that runs batches on the GPU, streams results, and keeps everything in `outputs/`.

## Tasks

### 3.1 Storage

Implement `storage.py` as specified in "Storage".

Acceptance:
- Saving then reading a run returns the same data.
- Images in a run are sorted by score, best first.
- A half-written or corrupt run folder is skipped without crashing the list.

### 3.2 Jobs

Implement `jobs.py`: a single GPU worker thread, a queue, cancellation, and an event stream per job. Scoring runs off the GPU thread. Add RAM presets in `config.py` (16 GB minimum, memory limit on MPS). Generator and scorer are injectable so tests need no GPU.

Acceptance:
- With a fake generator: two jobs never run at the same time.
- Cancelling keeps finished images and sends `job_cancelled`.
- An error in one image sends `job_error` and leaves the worker alive.
- Events follow "Job events".

### 3.3 API

Implement `api.py` as specified in "API", on `127.0.0.1:8765`, with CORS for the frontend origin only. The `content` limit protects memory: refuse content whose QR canvas would exceed `MAX_CANVAS` in `config.py`, default 1024 px. A 1456 px canvas peaked at 42.8 GiB and nearly filled the swap.

Acceptance:
- All routes work with a fake generator through `httpx`.
- A path traversal attempt on a run or image id is refused.
- `count` and `content` limits return a clear 4xx.
- A request with another `Origin` gets no CORS permission.
- The server refuses to bind to anything other than `127.0.0.1`.

### 3.4 Demo command

Add `./qr demo --count 2`, which starts a real batch against the running code and prints events as they come.

Acceptance:
- A `gpu` test runs it end to end: two images appear in `outputs/`, each with a `ScoreReport`.

## Phase acceptance

- All backend tests pass, including `gpu`.
- `./qr demo --count 2` prints events in order and leaves a complete run in `outputs/`.

## What the user checks

Run `./qr demo --count 2`: events scroll by, and a new folder in `outputs/` holds two images and their JSON files.
