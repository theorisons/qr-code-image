# Architecture

Shared interfaces. Tasks read the parts they need and keep this file true.

## Layout

```
AGENTS.md                   rules and commands for agents
README.md                   what the project does, install, usage
CONTRIBUTING.md             how to propose a change
NOTICE.md                   licences of code and models
pyproject.toml              uv project, Python 3.12, package in backend/qrimage
qr                          launcher: start, stop, score, try, demo
install.sh                  one-command setup
backend/qrimage/
  config.py                 paths, ports, RAM presets
  qr.py                     QR building and geometry
  scoring/conditions.py     image transforms imitating a phone
  scoring/readers.py        Apple Vision, zxing-cpp, WeChat (OpenCV)
  scoring/score.py          score_image
  generation/models.py      download, load, device, precision
  generation/generate.py    ControlNet generation
  feasibility.py            GPU measurements behind docs/feasibility.md
  benchmark.py              GPU measurements behind docs/benchmark.md
  storage.py                outputs/ folder
  jobs.py                   queue and GPU worker
  api.py                    FastAPI app
  cli.py                    command-line entry points
  launcher.py               ./qr start and ./qr stop
backend/tests/
frontend/                   Next.js 16, TypeScript, Tailwind
  app/                      the page
  components/               React components
  lib/                      API client, events, state apart from React
  fake-backend/server.ts    stands in for the backend in tests
  tests/unit/               tests with no browser
  tests/e2e/                Playwright tests
  tests/real/               Playwright test on the real backend and GPU
docs/how-it-was-built/      how the project was built, one brief per phase
.claude/workflows/run-phase.js   runs one phase
outputs/                    generated runs (git-ignored)
models/                     downloaded weights (git-ignored)
.run/                       lock and process ids of ./qr start (git-ignored)
```

Backend: `127.0.0.1:8765`. Frontend: `127.0.0.1:3765`. The backend allows CORS from the frontend origin only.

## QR geometry

`build_qr(content, ec=config.ERROR_CORRECTION, module_px=20) -> QrSpec`, with fields `image` (PIL), `version`, `modules`, `module_px`, `padding`, `canvas`, `ec`.

The code sits on an exact grid of `module_px` pixels, so each module is a sharp square in the ControlNet condition. `canvas` is a multiple of 8 and `canvas = modules * module_px + 2 * padding`. Padding is at least 3.9 modules, close to the 4-module quiet zone of the QR standard, which fits a version 3 code in 736 px, with 78 px padding. The background of the conditioning image is mid-gray `#808080`.

`module_px` must be even: the module count is odd and the canvas even, so an odd size leaves a margin that cannot be split in two. Content too long for the level raises `QrContentTooLongError`, a `ValueError`. Against the gray background, zxing-cpp misses many codes at `module_px` 4, 6, 8, 16 and 24, so keep the default of 20 unless a size is checked first.

`config.ERROR_CORRECTION` is the default level everywhere, `H`, chosen in `docs/benchmark.md`.

## Score

`score_image(image, expected) -> ScoreReport`, serialised as:

```json
{
  "score": 75,
  "successful_reads": 18,
  "total_reads": 24,
  "expected": "https://example.com",
  "conditions": [
    {
      "name": "full",
      "label": "Full image",
      "passed": 3,
      "total": 3,
      "reads": [
        { "reader": "apple_vision", "status": "ok", "decoded": "https://example.com" }
      ]
    }
  ]
}
```

- `status` is `ok`, `wrong_content` or `not_found`. A reader error counts as `not_found`.
- `decoded` is the expected content when `ok`, the first string read when `wrong_content`, and `null` when `not_found`.
- `ScoreReport.to_dict()` gives this form. `./qr score <image> "<content>"` prints a table, and `--json` prints this form instead.
- `score = round(100 * successful_reads / total_reads)`.
- Condition names: `full`, `half`, `small`, `blur`, `jpeg`, `rotate`, `perspective`, `low_contrast`. `scoring/conditions.py` exposes them, in this order, as `CONDITIONS`: each has `name` and `label`, and calling it on a PIL image returns a new PIL image.
- Reader names: `apple_vision`, `zxing`, `wechat`. `scoring/readers.py` exposes them, in this order, as `READERS`: each has `name`, and calling it on a PIL image returns the list of decoded strings, empty when nothing is found or the reader fails.

## Models

`generation/models.py`:

- `download_models(on_progress=None)` fetches what is missing into `models/`, and makes no network call when nothing is. `on_progress(downloaded_bytes, total_bytes)` covers the files still to fetch.
- `models_ready() -> bool` checks the files on disk only.
- `load_pipeline(precision=None)` returns a `StableDiffusionControlNetPipeline` on `mps`, with no safety checker, reading `models/` only. It raises `ModelsMissingError` rather than downloading. `precision` is `float32` or `float16`, and defaults to `config.PRECISION`.

## Generation

`generation/generate.py`:

- `GenerationParams(steps, guidance_scale, controlnet_scale, negative_prompt)` is a frozen dataclass. Its defaults come from `config.py`.
- `generate(pipeline, spec, prompt, seed, params=GenerationParams(), on_step=None, cancel=None)` returns a PIL image of `spec.canvas` pixels per side. The same seed and parameters give the same image.
- `on_step(step, total_steps)` is called after each step, with `step` going from 1 to `total_steps`.
- `cancel` is a `threading.Event`. Once it is set, the current step finishes and `generate` raises `GenerationCancelled`.
- `check_request(prompt, seed, params)` raises `ValueError` on input `generate` would refuse, without needing the pipeline.

`./qr try "<prompt>" --content "<text>" [--seed N]` saves a run of one image in `outputs/` and prints its path, seed, score and duration. The duration covers generation only, not the model load or the scoring.

## Storage

```
outputs/<YYYYMMDD-HHMMSS>-<id>/
  run.json          content, prompt, count, parameters, created_at
  000.png           full resolution
  000.json          seed, parameters, ScoreReport, duration_seconds
```

The folder is the only store. History is rebuilt by reading it.

`storage.py`, which reads `config.OUTPUTS_DIR` at each call:

- `create_run(content, prompt, count, parameters) -> run_id` makes the folder and its `run.json`.
- `save_image(run_id, image_id, image, seed, parameters, report, duration_seconds) -> image` stores `report` as `ScoreReport.to_dict()` gives it, under the key `report` of the image JSON.
- `read_run(run_id) -> run` gives the fields of `run.json`, `id`, and `images` sorted by score, best first, then by id.
- `list_runs() -> [run]` gives the same form, newest first, for every run with at least one readable image.
- `image_path(run_id, image_id) -> Path` is the PNG of a readable image.
- An `image` holds the fields of "Job events", plus `parameters` and `duration_seconds`.
- A malformed id raises `InvalidIdError`, a `ValueError`, before any path is built. A missing or unreadable run or image raises `NotFoundError`, a `LookupError`.

A run is unreadable when its `run.json` is missing, corrupt or lacks a field. An image is unreadable when its JSON or its PNG is. Reading ignores what is unreadable: an unreadable image leaves the other images of its run, so finished work survives a crash. `read_run` accepts a run with no image yet, so a job can be followed from its start. `list_runs` leaves such a run out.

## API

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/jobs` | Start a run: `{content, prompt, count, advanced?}` returns `{job_id, run_id}` |
| GET | `/api/jobs/{job_id}/events` | Server-sent events for a job |
| POST | `/api/jobs/{job_id}/cancel` | Cancel, keeping finished images |
| GET | `/api/runs` | List past runs, newest first |
| GET | `/api/runs/{run_id}` | One run, images sorted by score, best first |
| GET | `/api/runs/{run_id}/images/{image_id}/file` | PNG file, `?download=1` to download |
| GET | `/api/system` | RAM, preset, model status, time estimate |
| GET | `/api/setup/events` | Model download progress |

`image_id` is the file stem, such as `000`.

`api.py`:

- `create_app(manager=None, models_ready=models.models_ready, download_models=models.download_models) -> FastAPI` serves these routes. `manager` defaults to a real `JobManager`, and is shut down with the server. `serve(host="127.0.0.1", port=8765)` runs the server, and raises `ValueError` on any other host.
- `advanced` may hold `steps`, `guidance_scale`, `controlnet_scale`, `negative_prompt`, `seed` and `ec`. Each has the default of `submit`.
- `POST /api/jobs/{job_id}/cancel` returns `{cancelled}`, `false` when the job is already over. `GET /api/runs` returns the list of `list_runs`, `GET /api/runs/{run_id}` the run of `read_run`.
- `GET /api/system` returns `{ram_gib, preset, models_ready, seconds_per_image, defaults, max_count}`. `preset` holds the fields of `RamPreset`. `preset` and `seconds_per_image` are `null` below the minimum RAM. `defaults` holds the values of `advanced` other than the seed, and `max_count` is `config.MAX_COUNT`.
- `GET /api/setup/events` starts the download if models are missing, and is followed like a job: `download_progress {downloaded_bytes, total_bytes}`, then `job_done` or `job_error {message}`. Only `job_done` is sent if nothing is missing. After an error, connecting again retries.
- Each server-sent event is one unnamed `data:` line holding the JSON of the event, so `EventSource.onmessage` receives it.
- Every error has a string in `detail`. A malformed body is 422, a refused value or a malformed id is 400, and an unknown job, run or image is 404.
- `config.MAX_COUNT` (20) limits `count`, and `config.MAX_CANVAS` (1024 px) the QR canvas, which `submit` checks. At level H and 20 px modules, that is 58 bytes of content.

## Frontend

`./install.sh` asks for Node 20.9 or later, which is enough to build and serve the frontend, and `engines.node` in `frontend/package.json` says the same. It records what it did in `frontend/node_modules/.install-stamp` and `frontend/.next/.install-stamp`, and skips those steps until `frontend/` changes. It needs 10 GB free.

Working on `frontend/` needs Node 24 or later, which runs TypeScript directly. From there: `npm run dev`, `npm run build`, `npm run start`, `npm run lint`, `npm test` for the tests that need no browser, and `npm run test:e2e` for the browser tests in `tests/e2e/`. Those need `npx playwright install chromium` once, run headless one at a time, and start the fake backend on 8766 and `npm run dev` on 3765 pointed at it. They refuse to reuse a server already on those ports.

`backend/tests/test_end_to_end.py`, a `gpu` test, runs `frontend/playwright.real.config.ts`: the real backend on 8765 and `npm run dev` on 3765, with `tests/real/end-to-end.spec.ts` comparing the page with `outputs/`. Both ports must be free. Its run stays in `outputs/`.

- `lib/api.ts` holds the types of this file and `createApiClient(baseUrl = API_URL)`, whose calls throw `ApiError` with `status` and the `detail` of the backend. `status` is 0 when the backend cannot be reached. `api` is the default client. `API_URL` is `NEXT_PUBLIC_API_URL`, by default the backend above.
- `image.url` is relative: use `api.imageUrl(image)` and `api.downloadUrl(image)`.
- `lib/events.ts` has `followJob(jobId, {onEvent, onConnectionError})` and `followSetup(...)`, which return a function that stops following. They end by themselves on the last event, and skip what was already delivered when the connection comes back.
- `fake-backend/server.ts` stands in for the backend in tests: `npm run fake-backend`, on `127.0.0.1:8766` or `FAKE_BACKEND_PORT`, or `new FakeBackend().listen(port)`. It uses no GPU and no dependency. `backend/tests/test_fake_backend.py` compares it with the real API, so a change to a route or an event must be made in both.
- Every view has its own URL, so it can be shared, reloaded and reached with the browser's back and forward buttons. `lib/routes.ts` builds and reads them, apart from React: `NEW_RUN_PATH`, `HISTORY_PATH`, `runPath(runId)`, `imagePath(runId, imageId)`, `viewOf(pathname)`, `isNotFound(error)` and `imageOf(run, imageId)`.

  | URL | View |
  |---|---|
  | `/` | The new-run form and the live gallery of the current job |
  | `/history` | The list of past runs |
  | `/history/[runId]` | One run and its images |
  | `/history/[runId]/[imageId]` | That run, with the image open in `ImageDetails` |

- `app/layout.tsx` renders `components/Studio.tsx` on every URL, with the page of the URL as its `children`, so the job, its gallery and the filled form live through every navigation. `app/page.tsx` is empty: `Studio` shows the form on `/` and only hides it elsewhere. Its nav holds the "New run" and "History" links, Next.js `Link` components, with `aria-current="page"` from `viewOf(usePathname())`: "History" is current on every URL under `/history`.
- `components/Studio.tsx` loads `GET /api/system`, runs a job and hands its state to `components/RunForm.tsx`. The form's rules are in `lib/run-form.ts`, apart from React.
- `RunForm` takes `machine`, the `ram_gib`, `preset` and `seconds_per_image` of `GET /api/system`, and shows the generation time in `data-testid="run-estimate"`: `count * seconds_per_image * steps / defaults.steps`, since `seconds_per_image` was measured at the default steps. It leaves out the model load, and is hidden while the count or the steps are invalid or `seconds_per_image` is `null`. Each warning is a `data-testid="load-warning"` and never blocks a run. `LOAD_THRESHOLDS` of `lib/run-form.ts` holds the thresholds: a warning above 8 images, above 50 steps, and on a preset whose `min_ram_gib` is under 32 (the 16 GB preset) or with no preset at all, whatever the count and the steps.
- When `GET /api/system` says models are missing, `Studio` follows `GET /api/setup/events` through `components/useModelSetup.ts` and shows `components/ModelSetup.tsx` (`data-testid="setup"`, with `setup-status` and `setup-bar`) above `RunForm`, whose `locked` prop disables every field and button until `job_done`. On `job_error` or a lost connection it shows `setup-error` and "Try again", which connects again and so retries the download, or joins it if it is still running. `lib/setup.ts` holds its state, apart from React.
- `components/Gallery.tsx` shows the progress and images of the job. `lib/gallery.ts` holds its state, apart from React: `applyJobEvent(gallery, event)` returns the next state, with `images` always in the order of `read_run`. A lost connection counts as a `job_error`.
- `Gallery` takes `onOpen(image)`, called when an image is clicked, which goes to `imagePath(image.run_id, image.id)`, from the live gallery too. `components/ImageDetails.tsx`, with `image` and `onClose`, is the modal large view: score, table of conditions and readers, download of the original PNG. Its cells carry `data-condition`, `data-reader` and `data-status`, and `wrong_content` also shows what was read.
- `components/History.tsx` holds the history views. `History`, the page of `/history`, loads `GET /api/runs` on each visit and shows `RunList`, with `runs`, whose rows link to `runPath(run.id)`. Rows carry `data-testid="history-run"` and `data-run-id`, an empty list `data-testid="history-empty"`.
- `RunView`, rendered by `app/history/[runId]/layout.tsx`, reads `runId` and `imageId` with `useParams()` and loads `GET /api/runs/{run_id}`. Being in the layout, it does not load the run again when an image opens or closes. It shows `ReopenedRun`, with `run` and `onOpen`: a "Back to history" link and the images through `Gallery`, using `galleryFromRun(run)` of `lib/gallery.ts`, with `data-testid="history-reopened"` and `data-run-id`. With an `imageId` it also shows `ImageDetails`, and closing it goes to `runPath(runId)`. The pages of both URLs are empty.
- An unknown or malformed run id (404 or 400) and an image id the run does not have show `NotFound` (`data-testid="not-found"`), a message with a "Back to history" link to `/history`. Another failure shows the error and "Try again".
- Routes under `/__fake/` exist only on the fake. `POST /__fake/reset` clears it and takes `FakeOptions`, such as `hold`, `successfulReads`, `failAfterImages`, `modelsReady` and `runs`. With `hold`, a job or a model download waits for `POST /__fake/release`, where `{"until": "image_ready"}` plays it up to and including its next event of that type and `{}` plays the rest. A score is set through its successful reads out of 24.

## Job events

Each event is JSON with a `type`: `job_started {total}`, `progress {image_index, step, total_steps}`, `image_ready {image}`, `job_done`, `job_cancelled`, `job_error {message}`. `image` holds `id`, `run_id`, `url`, `score`, `report`, `seed`.

The GPU worker is a single thread, so a queued job waits. Scoring runs off the GPU and never blocks generation.

Every job ends with exactly one of `job_done`, `job_cancelled` or `job_error`, sent after the `image_ready` of each finished image. An image is scored while the next one generates, so `progress` of one image can come before `image_ready` of the previous one. `image_ready` events keep the order of the images. A job stops at its first error, and its finished images stay. A job cancelled while queued sends only `job_cancelled`.

## Jobs

`jobs.py`:

- `JobManager(generator=generate, scorer=score_image, pipeline_loader=load_limited_pipeline)` starts the GPU and scoring threads. The `generator` is called positionally with the arguments of `generate`, the `scorer` like `score_image`, returning an object with `to_dict()`. `pipeline_loader()` runs on the GPU thread when the first job starts, and again only if it failed.
- `submit(content, prompt, count, params=GenerationParams(), seed=None, ec=config.ERROR_CORRECTION) -> Job` creates the run and queues the job. It raises `ValueError` on bad input, before creating anything. Image `n` uses `seed + n`, from a random start when `seed` is `None`.
- `get(job_id) -> Job` raises `storage.NotFoundError` on an unknown id. `cancel(job_id) -> bool` is `False` when the job is already over. `shutdown()` cancels every job and stops the threads.
- A `Job` has `id`, `run_id` and `finished`. `events()` yields every event from the first, blocking, until the last. `read_events(after=0, timeout=None)` returns the events after the first `after`, and an empty list if `timeout` seconds pass without one.

`./qr demo [--count N]` runs a real batch of `N` images, 2 by default, in its own process, without the server. It prints the run folder, then one line per event as it comes, and exits with 0 only after `job_done`.

## Benchmark

`python -m qrimage.benchmark error-correction [--limit N]` measures the next images of the comparison of levels H and M, at most `MAX_BATCH` (4) per command, adding each to `docs/benchmark.json` as soon as it is done, so run it again until no image is left. `python -m qrimage.benchmark main [--limit N]` does the same for the 50 images of the main benchmark, on default settings. `python -m qrimage.benchmark report` rewrites the sections between the `error-correction` and `main` markers of `docs/benchmark.md` and between the `measured-results` markers of `README.md`, and leaves the rest of those files alone. `docs/benchmark.json` holds one key per measurement. The `images` of `error_correction` give per image `level`, `prompt`, `seed`, `version`, `canvas`, `seconds`, `score`, `successful_reads`, `total_reads` and `power`, the source named by `pmset -g batt`. The `images` of `main` give the same without `level`, which is on the section. Images are saved in `outputs/benchmark/`.

## Start and stop

`./qr start` stays in the foreground. It starts both servers on `127.0.0.1`, each in its own process group, waits until both ports answer, then opens the page. Ctrl-C, `./qr stop` or a closed terminal stop both: SIGTERM, then SIGKILL after 8 seconds. If one server exits, the other is stopped and `start` exits with 1.

`start` holds a lock on `.run/start.lock` for as long as it lives, and keeps the process ids in `.run/servers.json`. A second `start` exits with 1 and says it is already running. `start` also exits with 1 when the frontend is not built or another program holds a port, and it never touches that program. If `start` dies without stopping its servers, the next `start` or `stop` stops them. `stop` when nothing runs prints `Not running.` and exits with 0.

## RAM presets

`config.preset_for_ram(ram_gib) -> RamPreset` gives the largest of `config.RAM_PRESETS` that fits, and raises `ValueError` below 16 GB. `config.total_ram_gib()` reads this Mac's RAM. A `RamPreset` has `name`, `min_ram_gib`, `precision` and `mps_memory_fraction`, the share of Metal's recommended working set the GPU may use. `jobs.load_limited_pipeline()` applies both before loading the models. Going over the limit raises an out-of-memory error, which ends the job with `job_error`.
