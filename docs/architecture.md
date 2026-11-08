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
- `score = round(100 * successful_reads / total_reads)`.
- Condition names: `full`, `half`, `small`, `blur`, `jpeg`, `rotate`, `perspective`, `low_contrast`.
- Reader names: `apple_vision`, `zxing`, `wechat`.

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
