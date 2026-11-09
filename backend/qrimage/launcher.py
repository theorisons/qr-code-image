"""`./qr start` and `./qr stop`: run the backend and the frontend together.

`start` stays in the foreground and supervises both servers. It holds a file lock for as
long as it lives, so a second start is refused and a crash releases the lock by itself.
"""

import fcntl
import json
import os
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from types import FrameType
from typing import TextIO

from qrimage import config

START_TIMEOUT = 120
# Past this, a server that has not exited on SIGTERM is killed.
TERM_TIMEOUT = 8
# How long `stop` waits for a running `start` to finish, a little over TERM_TIMEOUT.
STOP_TIMEOUT = TERM_TIMEOUT + 7
_POLL_SECONDS = 0.1
_PORT_CLOSE_SECONDS = 3

FRONTEND_URL = f"http://{config.HOST}:{config.FRONTEND_PORT}"
_FRONTEND = config.ROOT / "frontend"
_NEXT = _FRONTEND / "node_modules/.bin/next"


@dataclass(frozen=True)
class Server:
    name: str
    command: list[str]
    cwd: Path
    port: int
    # A file that exists only once the server is installed.
    requires: Path | None = None


def default_servers() -> list[Server]:
    backend = Server(
        "backend", [sys.executable, "-P", "-m", "qrimage.api"], config.ROOT, config.BACKEND_PORT
    )
    frontend = Server(
        "frontend",
        [str(_NEXT), "start", "-H", config.HOST, "-p", str(config.FRONTEND_PORT)],
        _FRONTEND,
        config.FRONTEND_PORT,
        requires=_FRONTEND / ".next/BUILD_ID",
    )
    return [backend, frontend]


def _write(message: str, stream: TextIO) -> None:
    # A closed terminal or pipe makes printing fail. That must never abort a shutdown.
    try:
        print(message, file=stream, flush=True)
    except OSError:
        pass


def _say(message: str) -> None:
    _write(message, sys.stdout)


def _complain(command: str, message: str) -> None:
    _write(f"qr {command}: {message}", sys.stderr)


def _try_lock(run_dir: Path) -> int | None:
    """Return a descriptor holding the lock, or None when a `start` already holds it."""
    run_dir.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(run_dir / "start.lock", os.O_CREAT | os.O_RDWR, 0o644)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(descriptor)
        return None
    return descriptor


def _wait_for_unlock(run_dir: Path, timeout: float) -> int | None:
    deadline = time.monotonic() + timeout
    while (descriptor := _try_lock(run_dir)) is None and time.monotonic() < deadline:
        time.sleep(_POLL_SECONDS)
    return descriptor


def _process_start_time(pid: int) -> str:
    """Return when `pid` started, which tells it apart from a later process given the same id."""
    result = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True)
    return result.stdout.strip()


def _record(pid: int) -> dict[str, int | str]:
    return {"pid": pid, "started": _process_start_time(pid)}


def _is_alive(record: dict) -> bool:
    return bool(record["started"]) and _process_start_time(record["pid"]) == record["started"]


def _state_path(run_dir: Path) -> Path:
    return run_dir / "servers.json"


def _write_state(run_dir: Path, supervisor: dict, servers: list[dict]) -> None:
    temporary = run_dir / "servers.json.tmp"
    temporary.write_text(json.dumps({"supervisor": supervisor, "servers": servers}))
    os.replace(temporary, _state_path(run_dir))


def _read_state(run_dir: Path) -> dict | None:
    try:
        return json.loads(_state_path(run_dir).read_text())
    except (OSError, ValueError):
        return None


def _clear_state(run_dir: Path) -> None:
    _state_path(run_dir).unlink(missing_ok=True)


def _signal_group(pid: int, signum: int) -> None:
    try:
        os.killpg(pid, signum)
    except (ProcessLookupError, PermissionError):
        pass


def _group_exists(pid: int) -> bool:
    try:
        os.killpg(pid, 0)
    except (ProcessLookupError, PermissionError):
        return False
    return True


def _is_listening(port: int) -> bool:
    with socket.socket() as probe:
        probe.settimeout(0.5)
        return probe.connect_ex((config.HOST, port)) == 0


def _wait_for_groups(pids: list[int], timeout: float, reap: Sequence[subprocess.Popen]) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for process in reap:
            process.poll()
        if not any(_group_exists(pid) for pid in pids):
            return
        time.sleep(_POLL_SECONDS)


def _stop_groups(pids: list[int], reap: Sequence[subprocess.Popen] = ()) -> None:
    """Ask each process group to exit, and kill what is left after TERM_TIMEOUT."""
    for pid in pids:
        _signal_group(pid, signal.SIGTERM)
    _wait_for_groups(pids, TERM_TIMEOUT, reap)
    for pid in pids:
        _signal_group(pid, signal.SIGKILL)
    _wait_for_groups(pids, 2, reap)
    for process in reap:
        process.wait()


def _stop_leftovers(run_dir: Path, ports: list[int]) -> None:
    """Stop the servers of a `start` that died without stopping them. Needs the lock."""
    state = _read_state(run_dir)
    leftovers = [record["pid"] for record in state["servers"] if _is_alive(record)] if state else []
    if leftovers:
        _stop_groups(leftovers)
        # macOS reports a process group as gone just before its sockets close.
        deadline = time.monotonic() + _PORT_CLOSE_SECONDS
        while any(_is_listening(port) for port in ports) and time.monotonic() < deadline:
            time.sleep(_POLL_SECONDS)
    _clear_state(run_dir)


def _open_browser(url: str) -> None:
    try:
        subprocess.run(["open", url], check=True, capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as error:
        _complain("start", f"could not open the browser ({error}), go to {url}")


def _child_environment() -> dict[str, str]:
    return {**os.environ, "NEXT_TELEMETRY_DISABLED": "1", "HF_HUB_DISABLE_TELEMETRY": "1"}


def _supervise(
    servers: list[Server], processes: list[subprocess.Popen], url: str, should_stop: list[int]
) -> int:
    """Wait for the servers, open the page, then wait for a signal. Return the exit code."""
    deadline = time.monotonic() + START_TIMEOUT
    ready = False
    while not should_stop:
        for server, process in zip(servers, processes):
            if process.poll() is not None:
                _complain("start", f"the {server.name} exited with code {process.returncode}")
                return 1
        if not ready:
            if all(_is_listening(server.port) for server in servers):
                ready = True
                _say(f"Running at {url}. Press Ctrl-C or run ./qr stop to stop.")
                _open_browser(url)
            elif time.monotonic() > deadline:
                _complain("start", f"the servers were not ready after {START_TIMEOUT} seconds")
                return 1
        time.sleep(_POLL_SECONDS)
    return 0


def start(
    servers: list[Server] | None = None,
    run_dir: Path = config.RUN_DIR,
    url: str = FRONTEND_URL,
) -> int:
    servers = default_servers() if servers is None else servers

    # Held until this process ends. Children do not inherit it: Python opens files non-inheritable.
    lock = _try_lock(run_dir)
    if lock is None:
        _complain("start", f"already running at {url}. Stop it with ./qr stop.")
        return 1

    should_stop: list[int] = []

    def request_stop(signum: int, _frame: FrameType | None) -> None:
        should_stop.append(signum)

    for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, request_stop)

    _stop_leftovers(run_dir, [server.port for server in servers])

    for server in servers:
        if server.requires is not None and not server.requires.exists():
            _complain("start", f"the {server.name} is not built. Run ./install.sh first.")
            return 1
    for server in servers:
        if _is_listening(server.port):
            _complain("start", f"port {server.port} is used by another program. Close it and try again.")
            return 1

    supervisor = _record(os.getpid())
    records: list[dict] = []
    _write_state(run_dir, supervisor, records)
    processes: list[subprocess.Popen] = []
    try:
        for server in servers:
            # Each server gets its own process group, so that stopping one reaches its children.
            process = subprocess.Popen(
                server.command,
                cwd=server.cwd,
                env=_child_environment(),
                stdin=subprocess.DEVNULL,
                start_new_session=True,
            )
            processes.append(process)
            records.append(_record(process.pid))
            _write_state(run_dir, supervisor, records)
        code = _supervise(servers, processes, url, should_stop)
    except OSError as error:
        _complain("start", f"could not start the servers: {error}")
        code = 1
    finally:
        _say("Stopping...")
        _stop_groups([process.pid for process in processes], processes)
        _clear_state(run_dir)
    _say("Stopped.")
    return code


def _running_supervisor(run_dir: Path) -> dict | None:
    """Return the record of the `start` holding the lock, which may have only just taken it."""
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        state = _read_state(run_dir)
        if state is not None and _is_alive(state["supervisor"]):
            return state["supervisor"]
        time.sleep(_POLL_SECONDS)
    return None


def stop(ports: list[int] | None = None, run_dir: Path = config.RUN_DIR) -> int:
    ports = [config.BACKEND_PORT, config.FRONTEND_PORT] if ports is None else ports

    lock = _try_lock(run_dir)
    if lock is None:
        supervisor = _running_supervisor(run_dir)
        if supervisor is None:
            _complain("stop", "a start is in progress but could not be found. Try again.")
            return 1
        os.kill(supervisor["pid"], signal.SIGTERM)
        lock = _wait_for_unlock(run_dir, STOP_TIMEOUT)
        if lock is None:
            os.kill(supervisor["pid"], signal.SIGKILL)
            lock = _wait_for_unlock(run_dir, 2)
        if lock is None:
            _complain("stop", "the running start did not exit.")
            return 1
    elif _read_state(run_dir) is None:
        os.close(lock)
        _say("Not running.")
        return 0

    _stop_leftovers(run_dir, ports)
    os.close(lock)

    still_open = [port for port in ports if _is_listening(port)]
    if still_open:
        _complain("stop", f"something still listens on port {still_open[0]}.")
        return 1
    _say("Stopped.")
    return 0
