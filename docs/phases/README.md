# Phases

Each phase is one commit and one push on `main`. Run one with the `run-phase` workflow and `{"phase": <number>}`.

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
