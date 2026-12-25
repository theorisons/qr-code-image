# Contributing

Thank you for helping. This is a small local tool: a change is welcome when it keeps it simple, local and honest about how well its images scan.

## Before you start

- The tool runs only on macOS with Apple Silicon. Changes that add Windows, Linux or NVIDIA support will not be merged.
- Both servers listen on `127.0.0.1` only, and nothing leaves the machine after the first model download. Keep it that way: no telemetry, no remote calls.
- For a larger change, open an issue first to agree on the approach.

## Set up

```sh
git clone https://github.com/theorisons/qr-code-image.git
cd qr-code-image
./install.sh
```

## Run the tests

From the repository root:

```sh
uv run pytest -m "not gpu"
```

Tests marked `gpu` need the models, which `./qr start` downloads the first time, and run on the Mac GPU:

```sh
uv run pytest -m gpu
```

From `frontend/`, with Node 24 or newer:

```sh
npm test
npm run lint
npm run test:e2e
```

The interface tests need Chromium once: `npx playwright install chromium`.

## Propose a change

1. Fork the repository and create a branch from `main`.
2. Add tests for what you change, and run the suites above.
3. Never delete, skip or weaken a test to make it pass. The score tests are the contract: a classic QR code scores 100, a photo without a QR code scores 0, and a QR code holding other content scores 0.
4. Never commit model weights, `outputs/`, `models/`, `.venv` or `node_modules`.
5. Open a pull request that says what changes and how you checked it.

Code, comments, interface text and docs are in English. [`AGENTS.md`](AGENTS.md) lists the same rules for coding agents, and [`docs/architecture.md`](docs/architecture.md) describes the shared interfaces: a change to one of them updates that file too.

By contributing, you agree that your contribution is released under the [MIT license](LICENSE) of this project.
