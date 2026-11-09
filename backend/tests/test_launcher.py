"""`./qr start` and `./qr stop`: against fake servers, then the real ones on their real ports."""

import fcntl
import os
import pty
import re
import signal
import socket
import subprocess
import sys
import termios
import textwrap
import time
import urllib.request
from pathlib import Path

import pytest

from qrimage import config, launcher

ROOT = Path(__file__).resolve().parents[2]
QR = ROOT / "qr"

FAKE_SERVER = """\
import signal, socket, sys, time
port, mode = int(sys.argv[1]), sys.argv[2]
if mode == "crash":
    sys.exit(3)
if mode == "stubborn":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
if mode == "slow":
    time.sleep(1)
if mode != "silent":
    listener = socket.create_server(("127.0.0.1", port))
    listener.listen()
time.sleep(600)
"""

# Runs launcher.start with fake servers, as ./qr start would run it with the real ones.
START_SCRIPT = """\
import sys
from pathlib import Path
from qrimage import launcher
launcher.START_TIMEOUT = float(sys.argv[6])
fake, run_dir, url = sys.argv[1:4]
servers = [
    launcher.Server(f"server{i}", [sys.executable, fake, port, mode], Path(run_dir), int(port))
    for i, (port, mode) in enumerate(zip(sys.argv[4].split(","), sys.argv[5].split(",")))
]
sys.exit(launcher.start(servers, Path(run_dir), url))
"""

STOP_SCRIPT = """\
import sys
from pathlib import Path
from qrimage import launcher
sys.exit(launcher.stop([int(p) for p in sys.argv[2].split(",")], Path(sys.argv[1])))
"""


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def listening(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket() as probe:
        probe.settimeout(1)
        return probe.connect_ex((host, port)) == 0


def wait_until(condition, timeout: float = 15) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.05)
    return False


def pid_alive(pid: int) -> bool:
    return subprocess.run(["ps", "-p", str(pid)], capture_output=True).returncode == 0


def on_a_terminal(command: list[str], env: dict) -> tuple[subprocess.Popen, int]:
    """Run `command` with a new terminal as its controlling terminal and stdio.

    Closing the returned descriptor is what closing the terminal window does: the process
    gets SIGHUP, and writing to its stdout then fails.
    """
    terminal, attached = pty.openpty()

    def take_the_terminal() -> None:
        fcntl.ioctl(0, termios.TIOCSCTTY, 0)

    process = subprocess.Popen(
        command,
        env=env,
        stdin=attached,
        stdout=attached,
        stderr=attached,
        start_new_session=True,
        preexec_fn=take_the_terminal,
    )
    os.close(attached)
    return process, terminal


class Fakes:
    """Starts launcher.start in its own process, with a fake `open` that records the URL."""

    def __init__(self, tmp_path: Path):
        self.tmp_path = tmp_path
        self.run_dir = tmp_path / "run"
        self.run_dir.mkdir()
        self.fake_server = tmp_path / "fake_server.py"
        self.fake_server.write_text(FAKE_SERVER)
        self.opened = tmp_path / "opened.log"
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        (bin_dir / "open").write_text(f'#!/bin/sh\necho "$1" >> "{self.opened}"\n')
        (bin_dir / "open").chmod(0o755)
        self.env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"}
        self.ports = [free_port(), free_port()]
        self.url = f"http://127.0.0.1:{self.ports[1]}"
        self.started: list[subprocess.Popen] = []

    def start_command(self, modes: str, timeout: float) -> list[str]:
        ports = ",".join(map(str, self.ports))
        return [sys.executable, "-c", START_SCRIPT, str(self.fake_server), str(self.run_dir),
                self.url, ports, modes, str(timeout)]

    def start(self, modes: str = "normal,normal", timeout: float = 15) -> subprocess.Popen:
        process = subprocess.Popen(
            self.start_command(modes, timeout),
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        self.started.append(process)
        return process

    def start_on_a_terminal(self) -> tuple[subprocess.Popen, int]:
        process, terminal = on_a_terminal(self.start_command("normal,normal", 15), self.env)
        self.started.append(process)
        return process, terminal

    def stop(self) -> subprocess.CompletedProcess[str]:
        ports = ",".join(map(str, self.ports))
        return subprocess.run(
            [sys.executable, "-c", STOP_SCRIPT, str(self.run_dir), ports],
            env=self.env, capture_output=True, text=True, timeout=60,
        )

    def wait_ready(self, process: subprocess.Popen) -> None:
        assert wait_until(lambda: self.opened.exists()), "the page was never opened"
        assert process.poll() is None

    def state(self) -> dict:
        return launcher._read_state(self.run_dir)

    def server_pids(self) -> list[int]:
        return [record["pid"] for record in self.state()["servers"]]

    def ports_closed(self) -> bool:
        return not any(listening(port) for port in self.ports)

    def cleanup(self) -> None:
        # The servers go first: they hold the pipe that communicate() reads to its end.
        state = launcher._read_state(self.run_dir)
        for process in self.started:
            if process.poll() is None:
                process.kill()
        for record in state["servers"] if state else []:
            launcher._signal_group(record["pid"], signal.SIGKILL)
        for process in self.started:
            process.communicate(timeout=10)


@pytest.fixture
def fakes(tmp_path):
    instance = Fakes(tmp_path)
    yield instance
    instance.cleanup()


def test_start_waits_for_both_ports_then_opens_the_page(fakes):
    process = fakes.start("slow,slow")
    time.sleep(0.5)
    assert not fakes.opened.exists()
    fakes.wait_ready(process)
    assert all(listening(port) for port in fakes.ports)
    assert fakes.opened.read_text().split() == [fakes.url]


def test_stop_stops_both_and_exits_start_cleanly(fakes):
    process = fakes.start()
    fakes.wait_ready(process)
    pids = fakes.server_pids()

    result = fakes.stop()

    assert result.returncode == 0, result.stdout + result.stderr
    assert "Stopped" in result.stdout
    assert fakes.ports_closed()
    assert not any(pid_alive(pid) for pid in pids)
    process.wait(timeout=10)
    assert process.returncode == 0
    assert fakes.state() is None


def test_ctrl_c_stops_both(fakes):
    process = fakes.start()
    fakes.wait_ready(process)
    pids = fakes.server_pids()

    process.send_signal(signal.SIGINT)

    assert process.wait(timeout=15) == 0
    assert fakes.ports_closed()
    assert not any(pid_alive(pid) for pid in pids)
    assert fakes.state() is None


def test_repeated_ctrl_c_still_stops_both(fakes):
    process = fakes.start()
    fakes.wait_ready(process)
    pids = fakes.server_pids()

    for _ in range(3):
        process.send_signal(signal.SIGINT)
        time.sleep(0.02)

    assert process.wait(timeout=15) == 0
    assert fakes.ports_closed()
    assert not any(pid_alive(pid) for pid in pids)


def test_closing_the_terminal_stops_both(fakes):
    process, terminal = fakes.start_on_a_terminal()
    fakes.wait_ready(process)
    pids = fakes.server_pids()

    os.close(terminal)

    process.wait(timeout=15)
    assert fakes.ports_closed()
    assert not any(pid_alive(pid) for pid in pids)
    assert fakes.state() is None


def test_a_closed_stdout_does_not_stop_the_servers_from_running_or_stopping(fakes):
    process = fakes.start("slow,slow")
    # Closed before "Running at", so the launcher fails to print every message it has.
    process.stdout.close()
    process.stdout = None

    fakes.wait_ready(process)
    pids = fakes.server_pids()
    assert all(listening(port) for port in fakes.ports)

    process.send_signal(signal.SIGTERM)

    process.wait(timeout=15)
    assert fakes.ports_closed()
    assert not any(pid_alive(pid) for pid in pids)
    assert fakes.state() is None


def test_second_start_is_refused_and_leaves_the_first_running(fakes):
    first = fakes.start()
    fakes.wait_ready(first)
    pids = fakes.server_pids()

    second = fakes.start()
    output, _ = second.communicate(timeout=15)

    assert second.returncode == 1
    assert "already running" in output
    assert first.poll() is None
    assert all(listening(port) for port in fakes.ports)
    assert fakes.server_pids() == pids


def test_stop_when_nothing_runs_says_so(fakes):
    result = fakes.stop()
    assert result.returncode == 0
    assert "Not running" in result.stdout


def test_stop_leaves_another_program_on_the_port_alone(fakes):
    with socket.create_server(("127.0.0.1", fakes.ports[0])):
        result = fakes.stop()
        assert "Not running" in result.stdout
        assert listening(fakes.ports[0])


def test_start_refuses_a_port_held_by_another_program(fakes):
    with socket.create_server(("127.0.0.1", fakes.ports[0])):
        process = fakes.start()
        output, _ = process.communicate(timeout=15)
        assert process.returncode == 1
        assert f"port {fakes.ports[0]} is used by another program" in output
        assert listening(fakes.ports[0])
    assert not fakes.opened.exists()


def test_a_server_ignoring_sigterm_is_killed(fakes):
    process = fakes.start("stubborn,normal")
    fakes.wait_ready(process)
    pids = fakes.server_pids()

    result = fakes.stop()

    assert result.returncode == 0, result.stdout + result.stderr
    assert fakes.ports_closed()
    assert not any(pid_alive(pid) for pid in pids)


def test_a_crashing_server_stops_the_other(fakes):
    process = fakes.start("normal,crash")
    output, _ = process.communicate(timeout=15)
    assert process.returncode == 1
    assert "server1 exited with code 3" in output
    assert fakes.ports_closed()
    assert not fakes.opened.exists()
    assert fakes.state() is None


def test_start_gives_up_when_a_server_never_listens(fakes):
    process = fakes.start("normal,silent", timeout=1)
    output, _ = process.communicate(timeout=20)
    assert process.returncode == 1
    assert "not ready" in output
    assert fakes.ports_closed()


def test_stop_cleans_up_after_a_killed_start(fakes):
    process = fakes.start()
    fakes.wait_ready(process)
    pids = fakes.server_pids()

    process.kill()
    process.wait()
    assert all(listening(port) for port in fakes.ports), "the servers should have outlived start"

    result = fakes.stop()

    assert result.returncode == 0, result.stdout + result.stderr
    assert fakes.ports_closed()
    assert not any(pid_alive(pid) for pid in pids)


def test_start_after_a_killed_start_replaces_the_leftover_servers(fakes):
    first = fakes.start()
    fakes.wait_ready(first)
    old_pids = fakes.server_pids()
    first.kill()
    first.wait()
    fakes.opened.unlink()

    second = fakes.start()
    fakes.wait_ready(second)

    assert not any(pid_alive(pid) for pid in old_pids)
    assert set(fakes.server_pids()).isdisjoint(old_pids)


def test_stop_never_signals_a_recycled_process_id(fakes):
    bystander = subprocess.Popen(["sleep", "60"], start_new_session=True)
    try:
        # A state file left behind, whose id now belongs to an unrelated process.
        launcher._write_state(
            fakes.run_dir,
            {"pid": 1, "started": "long ago"},
            [{"pid": bystander.pid, "started": "long ago"}],
        )
        result = fakes.stop()
        assert result.returncode == 0, result.stdout + result.stderr
        assert bystander.poll() is None
        assert fakes.state() is None
    finally:
        bystander.kill()
        bystander.wait()


def test_stop_reports_a_port_that_stays_open(fakes):
    leftover = subprocess.Popen(["sleep", "60"], start_new_session=True)
    try:
        launcher._write_state(
            fakes.run_dir,
            {"pid": 1, "started": "long ago"},
            [launcher._record(leftover.pid)],
        )
        with socket.create_server(("127.0.0.1", fakes.ports[0])):
            result = fakes.stop()
        assert result.returncode == 1
        assert f"still listens on port {fakes.ports[0]}" in result.stderr
    finally:
        leftover.kill()
        leftover.wait()


def test_each_default_server_binds_to_loopback_only():
    servers = launcher.default_servers()
    assert [server.port for server in servers] == [config.BACKEND_PORT, config.FRONTEND_PORT]
    frontend = servers[1].command
    assert frontend[frontend.index("-H") + 1] == "127.0.0.1"
    assert "0.0.0.0" not in " ".join(servers[0].command + frontend)
    assert config.HOST == "127.0.0.1"


def test_servers_run_with_telemetry_off():
    environment = launcher._child_environment()
    assert environment["NEXT_TELEMETRY_DISABLED"] == "1"
    assert environment["HF_HUB_DISABLE_TELEMETRY"] == "1"


def test_start_explains_when_the_frontend_is_not_built(fakes, tmp_path):
    script = textwrap.dedent(
        f"""\
        import sys
        from pathlib import Path
        from qrimage import launcher
        server = launcher.Server("frontend", ["true"], Path("."), {fakes.ports[0]},
                                 requires=Path("{tmp_path}/missing"))
        sys.exit(launcher.start([server], Path("{fakes.run_dir}"), "http://x"))
        """
    )
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=30)
    assert result.returncode == 1
    assert "./install.sh" in result.stderr


def test_the_run_folder_is_ignored_by_git():
    result = subprocess.run(["git", "check-ignore", "-q", ".run/start.lock"], cwd=ROOT)
    assert result.returncode == 0


# The real launcher, servers and ports.


def non_loopback_addresses() -> list[str]:
    output = subprocess.run(["ifconfig"], capture_output=True, text=True, check=True).stdout
    addresses = re.findall(r"inet (\d+\.\d+\.\d+\.\d+)", output)
    return [address for address in addresses if not address.startswith("127.")]


def listen_addresses(port: int) -> list[str]:
    output = subprocess.run(
        ["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-Fn"], capture_output=True, text=True
    ).stdout
    return [line[1:] for line in output.splitlines() if line.startswith("n")]


def run_qr(command: str, env: dict) -> subprocess.CompletedProcess[str]:
    return subprocess.run([str(QR), command], env=env, capture_output=True, text=True, timeout=90)


@pytest.fixture
def real_environment(tmp_path):
    for port in (config.BACKEND_PORT, config.FRONTEND_PORT):
        assert not listening(port), f"port {port} is in use: stop what runs there before this test"
    assert (ROOT / "frontend/.next/BUILD_ID").exists(), "run ./install.sh before this test"

    opened = tmp_path / "opened.log"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "open").write_text(f'#!/bin/sh\necho "$1" >> "{opened}"\n')
    (bin_dir / "open").chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"}
    log = (tmp_path / "start.log").open("w+")

    def begin() -> subprocess.Popen:
        return subprocess.Popen(
            [str(QR), "start"], env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True
        )

    yield begin, env, opened, log

    run_qr("stop", env)


def real_ports_ready(opened: Path) -> None:
    assert wait_until(opened.exists, timeout=120), "the page was never opened"


def test_real_servers_start_refuse_a_second_start_and_stop(real_environment):
    begin, env, opened, log = real_environment
    process = begin()
    real_ports_ready(opened)
    ports = (config.BACKEND_PORT, config.FRONTEND_PORT)

    assert opened.read_text().split() == ["http://127.0.0.1:3765"]
    for port in ports:
        addresses = listen_addresses(port)
        assert addresses, f"nothing listens on {port}"
        assert all(address == f"127.0.0.1:{port}" for address in addresses), addresses
        for address in non_loopback_addresses():
            assert not listening(port, address), f"{port} answers on {address}"

    with urllib.request.urlopen("http://127.0.0.1:3765/", timeout=30) as page:
        assert page.status == 200
        assert "<html" in page.read().decode().lower()
    with urllib.request.urlopen("http://127.0.0.1:8765/api/system", timeout=30) as system:
        assert system.status == 200

    second = run_qr("start", env)
    assert second.returncode == 1
    assert "already running" in second.stderr
    assert process.poll() is None

    stopped = run_qr("stop", env)
    assert stopped.returncode == 0, stopped.stdout + stopped.stderr

    process.wait(timeout=15)
    for port in ports:
        assert listen_addresses(port) == []
        assert not listening(port)


def test_real_servers_stop_on_ctrl_c(real_environment):
    begin, env, opened, log = real_environment
    process = begin()
    real_ports_ready(opened)

    # A terminal sends Ctrl-C to the whole foreground process group.
    os.killpg(process.pid, signal.SIGINT)

    assert process.wait(timeout=20) == 0
    for port in (config.BACKEND_PORT, config.FRONTEND_PORT):
        assert listen_addresses(port) == []


def test_real_servers_stop_when_the_terminal_closes(real_environment):
    _begin, env, opened, _log = real_environment
    process, terminal = on_a_terminal([str(QR), "start"], env)
    real_ports_ready(opened)
    ports = (config.BACKEND_PORT, config.FRONTEND_PORT)
    assert all(listen_addresses(port) for port in ports)

    os.close(terminal)

    process.wait(timeout=20)
    for port in ports:
        assert wait_until(lambda: listen_addresses(port) == [], timeout=5), f"{port} still listens"
    assert not (config.RUN_DIR / "servers.json").exists()
