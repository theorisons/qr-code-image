# Architecture

Shared interfaces. Tasks read the parts they need and keep this file true.

## Layout

```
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
  generation/improve.py     SR-MPGD on an existing image
  generation/third_party/diffqrcoder/   reused code
  feasibility.py            GPU measurements behind docs/feasibility.md
  storage.py                outputs/ folder
  jobs.py                   queue and GPU worker
  api.py                    FastAPI app
  cli.py                    command-line entry points
backend/tests/
frontend/                   Next.js 16, TypeScript, Tailwind
outputs/                    generated runs (git-ignored)
models/                     downloaded weights (git-ignored)
```

Backend: `127.0.0.1:8765`. Frontend: `127.0.0.1:3765`. The backend allows CORS from the frontend origin only.

## QR geometry

`build_qr(content, ec="H", module_px=20) -> QrSpec`, with fields `image` (PIL), `version`, `modules`, `module_px`, `padding`, `canvas`, `ec`.

The code sits on an exact grid of `module_px` pixels, because the SR-MPGD loss samples module by module. `canvas` is a multiple of 8 and `canvas = modules * module_px + 2 * padding`. Padding is at least 3.9 modules. A version 3 code gives a 736 px canvas with 78 px padding. The background of the conditioning image is mid-gray `#808080`.

`module_px` must be even: the module count is odd and the canvas even, so an odd size leaves a margin that cannot be split in two. Content too long for the level raises `QrContentTooLongError`, a `ValueError`. Against the gray background, zxing-cpp misses many codes at `module_px` 4, 6, 8, 16 and 24, so keep the default of 20 unless a size is checked first.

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

## Improvement

`generation/improve.py`, on the SR-MPGD loop of DiffQRCoder:

- `ImprovementParams(iterations, learning_rate, scanning_weight)` is a frozen dataclass. Its defaults come from `config.py`.
- `improve(pipeline, spec, image, params=ImprovementParams(), on_step=None, cancel=None)` returns a PIL image of the same size. It stops early when no module is in error, so `on_step` may end before the total. The result never has more module errors than `image`.
- `on_step` and `cancel` work as in `generate`, and a cancel raises the same `GenerationCancelled`.
- `check_improvement(spec, image, params)` raises `ValueError` on input `improve` would refuse.
- `module_errors(image, spec) -> int` counts the modules too bright or too dark for the code. It runs on the CPU, without the pipeline.
- There is no perceptual term and no VGG16: `docs/feasibility.md` shows that it brought nothing.

## Storage

```
outputs/<YYYYMMDD-HHMMSS>-<id>/
  run.json          content, prompt, count, parameters, created_at
  000.png           full resolution
  000.json          seed, parameters, ScoreReport, duration_seconds
  000-improved.png  optional
  000-improved.json
```

The folder is the only store. History is rebuilt by reading it.

## API

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/jobs` | Start a run: `{content, prompt, count, advanced?}` returns `{job_id, run_id}` |
| GET | `/api/jobs/{job_id}/events` | Server-sent events for a job |
| POST | `/api/jobs/{job_id}/cancel` | Cancel, keeping finished images |
| GET | `/api/runs` | List past runs, newest first |
| GET | `/api/runs/{run_id}` | One run, images sorted by score, best first |
| GET | `/api/runs/{run_id}/images/{image_id}/file` | PNG file, `?download=1` to download |
| POST | `/api/runs/{run_id}/images/{image_id}/improve` | Start an improvement, returns `{job_id}` |
| GET | `/api/system` | RAM, preset, model status, time estimate |
| GET | `/api/setup/events` | Model download progress |

`image_id` is the file stem, such as `000` or `000-improved`.

## Job events

Each event is JSON with a `type`: `job_started {total}`, `progress {image_index, step, total_steps}`, `image_ready {image}`, `job_done`, `job_cancelled`, `job_error {message}`. `image` holds `id`, `run_id`, `url`, `score`, `report`, `seed`, `improved_from`.

The GPU worker is a single thread, so a queued job waits. Scoring runs off the GPU and never blocks generation.
