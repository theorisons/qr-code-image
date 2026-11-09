# Agent guide

A local tool that generates images hiding a scannable QR code, and scores how well each one scans. It runs on one Apple Silicon Mac. It is a working demo for a video, not a research project: prefer the simplest thing that works, and reuse existing code rather than rewriting it.

## Rules

- macOS on Apple Silicon only. Do not add Windows, Linux or NVIDIA paths.
- Backend and frontend bind to `127.0.0.1` only. Never `0.0.0.0`.
- After the first model download, nothing leaves the machine. Telemetry stays off (`NEXT_TELEMETRY_DISABLED`, `HF_HUB_DISABLE_TELEMETRY`).
- Never commit model weights, `outputs/`, `models/`, `.venv`, `node_modules` or `.claude/settings.local.json`.
- One GPU job at a time. Tests marked `gpu` run one after another, never in parallel.
- Code, comments, UI text and repository docs are in English.
- Reused DiffQRCoder code stays in `backend/qrimage/generation/third_party/diffqrcoder/`, with attribution. The README cites the paper.
- Tell the user before a new heavy download or install. Only the tasks that name one may do it.

## Testing

- `uv` installs to `~/.local/bin`. If a shell does not find it, start the command with `export PATH="$HOME/.local/bin:$PATH" &&`.
- Every task adds tests and runs them. Report only what real output shows.
- Never delete, skip or weaken a test to make it pass.
- The score tests are the contract: a classic QR code scores 100, a photo without a QR code scores 0, and a QR code holding other content scores 0.
- Fast tests: `uv run pytest -m "not gpu"`. Tests that use the Mac GPU: `uv run pytest -m gpu`.
- Interface tests use Playwright against a fake backend, run from `frontend/`: `npm run test:e2e`, headless. They start their own servers, so ports 3765 and 8766 must be free. They need Chromium once: `npx playwright install chromium`.

## How the work is organised

Each phase in `docs/phases/` is one commit and one push on `main`. Run one with the `run-phase` workflow, `{"phase": <number>}`, defined in `.claude/workflows/run-phase.js`.

For each task, a new agent builds it and another new agent tests it without seeing how it was built. A failed test goes to a new fixing agent, at most twice. Then a phase check runs everything, and only then does the commit and push happen. Anything failing stops the phase with no commit.

A task agent works only on its own brief, reads only what the brief needs, and never commits. Only the ship step commits and pushes, never with a force option.

Interfaces shared between tasks are in `docs/architecture.md`. If a task needs to change one, it updates that file in the same task.
