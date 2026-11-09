# Phase 7: documentation

## Goal

A repository ready to publish, with honest licence information.

## Tasks

### 7.1 README

An English README: what the project does, requirements, install, usage, how the score works and that it is a computer estimate rather than a phone test, limits (only tested on an M1 Max 64 GB), and credits.

Acceptance:
- Every command in the README was run and works.
- The paper is cited: DiffQRCoder, WACV 2025, arXiv 2409.06355.

### 7.2 Licences

Add `NOTICE.md` listing code and models: this project (MIT, existing `LICENSE`), DiffQRCoder (MIT according to its README), QR Code Monster v2 (OpenRAIL++), DreamShaper 8 (CreativeML OpenRAIL-M, with its use restrictions), libraries, and VGG16 weights if still used, with their licence confirmed from the source. Mention that "QR Code" is a registered trademark of Denso Wave.

Acceptance:
- Every dependency in `pyproject.toml` and `frontend/package.json` direct dependencies is listed with a licence checked from its source.
- No model weights are in the repository history.

### 7.3 Agent guide

Bring `AGENTS.md` and `docs/architecture.md` in line with the final code.

Acceptance:
- Every command and path in these files exists.
- A reader can run tests and a phase from `AGENTS.md` alone.
- `engines.node` in `frontend/package.json` matches the minimum in `install.sh`: 20.9 or newer.

## Phase acceptance

- All tests pass, and `git log --all -- '*.safetensors' '*.ckpt'` is empty.

## What the user checks

Read `README.md` and `NOTICE.md`.
