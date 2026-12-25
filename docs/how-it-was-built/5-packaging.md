# Phase 5: install and launch

## Goal

One command installs, one starts both servers, one stops them.

## Tasks

### 5.1 Installer

`install.sh` checks macOS, Apple Silicon, RAM of at least 16 GB, free disk, and Node 20.9 or newer, and says what to do when one is missing. It installs `uv` if absent, without Homebrew, then Python dependencies and frontend dependencies, and builds the frontend. It can be run again safely.

Acceptance:
- Each check, forced to fail, prints a clear instruction and exits non-zero.
- A second run changes nothing and succeeds.

### 5.2 Start and stop

`./qr start` starts backend and frontend on `127.0.0.1` and opens the browser. `./qr stop` stops both. Ctrl-C also stops both. Refuses to start twice.

Acceptance:
- After stop, no process listens on either port.
- Neither port is reachable from a non-loopback address.
- A second start reports that it is already running.

### 5.3 First-run setup

When models are missing, the interface shows a download progress bar and unlocks when done, using `/api/setup/events`.

Acceptance:
- With a fake download: the bar progresses and the form unlocks.
- An interrupted download shows an error and can be retried.

### 5.4 Load warnings

Estimate the run duration from measured times, and warn in the form when a setting would slow the Mac too much (large batch, many steps, low RAM preset).

Acceptance:
- The estimate updates with the count and steps.
- The warning appears above the documented thresholds.

## Phase acceptance

- All tests pass.
- From a fresh clone in a temporary folder, using the existing `models/` through a symlink, `./install.sh` and `./qr start` serve a working page, and `./qr stop` leaves no process.

## What the user checks

Run `./install.sh`, then `./qr start`: the page opens. Run `./qr stop`: both servers stop.
