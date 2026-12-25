# Phase 0: orchestration smoke test

## Goal

Confirm that task agents can read a brief, change files, run commands, and that a separate agent can test the result. Nothing is committed.

## Tasks

### 0.1 Prove the agent loop works

Create `.smoke-test/hello.py` printing `smoke ok`, and a shell test in the same folder that runs it and fails if the output differs. Run the test. Change nothing else in the repository. The folder is git-ignored.

Acceptance:
- Running `python3 .smoke-test/hello.py` prints exactly `smoke ok`.
- `git status --short` does not list `.smoke-test`.

## Phase acceptance

- `python3 .smoke-test/hello.py` prints `smoke ok`.
- `.claude/workflows/run-phase.js` lists one brief file per phase, and every listed file exists in `docs/how-it-was-built/`.

## What the user checks

Nothing to run. This phase only tests the orchestration.
