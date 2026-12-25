# How this project was built

This project was written by AI agents in Claude Code, one phase at a time, from the briefs in this folder. You do not need any of this to use the tool or to contribute to it: see [`CONTRIBUTING.md`](../../CONTRIBUTING.md) for that.

## The phases

Each phase is one commit and one push on `main`. Phase 0 only checks the orchestration and commits nothing.

| # | File | Result |
|---|---|---|
| 0 | [0-smoke.md](0-smoke.md) | Checks the orchestration itself, no commit |
| 1 | [1-score.md](1-score.md) | Project setup and a trustworthy score |
| 2 | [2-gpu.md](2-gpu.md) | Real generation on the Mac GPU |
| 3 | [3-api.md](3-api.md) | Local API, job queue, storage |
| 4 | [4-ui.md](4-ui.md) | Web interface |
| 5 | [5-packaging.md](5-packaging.md) | One-command install, start and stop |
| 6 | [6-docs.md](6-docs.md) | README, licences, agent guide |
| 7 | [7-benchmark.md](7-benchmark.md) | End-to-end check and measurements |

The task lists are also written in `.claude/workflows/run-phase.js`. Change both together. Phase 2 may change what later phases need: review the briefs after it.

## Running a phase

Open Claude Code at the repository root, on `main`, and ask it to run the `run-phase` workflow with the arguments `{"phase": <number>}`, for example `{"phase": 6}`. The workflow is defined in `.claude/workflows/run-phase.js`. To restart a phase at one of its tasks and keep the work of the earlier ones, add the task: `{"phase": 6, "from": "6.3"}`.

For each task, a new agent builds it and another new agent tests it without seeing how it was built. A failed test goes to a new fixing agent, at most twice. Then a phase check runs everything, and only then does the commit and push happen. Anything failing stops the phase with no commit.

A task agent works only on its own brief, reads only what the brief needs, and never commits. Only the ship step commits and pushes, never with a force option.

Interfaces shared between tasks are in `docs/architecture.md`. If a task needs to change one, it updates that file in the same task.
