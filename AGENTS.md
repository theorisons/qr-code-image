# Agent guide

A local tool that generates images hiding a scannable QR code, and scores how well each one scans. It runs on one Apple Silicon Mac. It is a small demo tool, not a research project: prefer the simplest thing that works, and reuse existing code rather than rewriting it.

## Rules

- macOS on Apple Silicon only. Do not add Windows, Linux or NVIDIA paths.
- Backend and frontend bind to `127.0.0.1` only. Never `0.0.0.0`.
- After the first model download, nothing leaves the machine. Telemetry stays off (`NEXT_TELEMETRY_DISABLED`, `HF_HUB_DISABLE_TELEMETRY`).
- Never commit model weights, `outputs/`, `models/`, `.venv`, `node_modules` or `.claude/settings.local.json`.
- One GPU job at a time. Tests marked `gpu` run one after another, never in parallel.
- Code, comments, UI text and repository docs are in English.
- Tell the user before a new heavy download or install.

## Testing

- `uv` installs to `~/.local/bin`. If a shell does not find it, start the command with `export PATH="$HOME/.local/bin:$PATH" &&`.
- Every change adds tests and runs them. Report only what real output shows.
- Never delete, skip or weaken a test to make it pass.
- The score tests are the contract: a classic QR code scores 100, a photo without a QR code scores 0, and a QR code holding other content scores 0.

Run `./install.sh` once first. It needs Node 20.9 or newer, which is enough to build and serve the frontend.

From the repository root:

- Fast tests: `uv run pytest -m "not gpu"`.
- Tests that use the Mac GPU: `uv run pytest -m gpu`. They need the models in `models/`, which the page downloads the first time `./qr start` runs, and they fail without them.

From `frontend/`, with Node 24 or newer, which runs TypeScript directly:

- Tests that need no browser: `npm test`.
- Lint: `npm run lint`.
- Interface tests use Playwright against a fake backend: `npm run test:e2e`, headless. They start their own servers, so ports 3765 and 8766 must be free. They need Chromium once: `npx playwright install chromium`.

## Changing the code

Interfaces shared across the code are in `docs/architecture.md`. A change to one updates that file in the same change.

Contributions go through pull requests, as `CONTRIBUTING.md` explains. The project itself was built phase by phase with the `run-phase` workflow in `.claude/workflows/run-phase.js`, and `docs/how-it-was-built/README.md` explains how.
