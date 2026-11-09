"""Runs install.sh on a copy of the project, against fake system tools."""

import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
INSTALL = ROOT / "install.sh"

GIB = 1024**3
ENOUGH_RAM = 64 * GIB
ENOUGH_DISK_KIB = 500 * 1024 * 1024

UV_SYNC = "uv sync --frozen"
NPM_CI = "npm ci --no-audit --no-fund"
NPM_BUILD = "npm run build"


class FakeMac:
    """A project copy and a PATH whose tools report a healthy Mac until told otherwise."""

    def __init__(self, tmp_path: Path):
        # The space is on purpose: every path in the script must be quoted.
        self.project = tmp_path / "my project"
        self.home = tmp_path / "home"
        self.bin = tmp_path / "stubs"
        self.uv = self.home / ".local/bin/uv"
        self.log = tmp_path / "calls.log"
        self.fake_uv = tmp_path / "fake-uv"

        for folder in (self.project / "frontend/app", self.uv.parent, self.bin):
            folder.mkdir(parents=True)
        shutil.copy2(INSTALL, self.project / "install.sh")
        (self.project / "uv.lock").write_text("lock\n")
        (self.project / "frontend/package-lock.json").write_text("{}\n")
        (self.project / "frontend/app/page.tsx").write_text("export default 1\n")

        self.fake_uv.write_text(
            '#!/bin/sh\necho "uv $*" >> "$STUB_LOG"\n'
            '[ -z "$FAIL_UV" ] || exit 7\n'
            "mkdir -p .venv\n[ -e .venv/marker ] || echo installed > .venv/marker\n"
        )
        self.fake_uv.chmod(0o755)
        shutil.copy2(self.fake_uv, self.uv)

        self.uname("Darwin", "arm64")
        self.ram(str(ENOUGH_RAM))
        self.disk(str(ENOUGH_DISK_KIB))
        self.node("v24.11.0")
        self.stub(
            "npm",
            'echo "npm $*" >> "$STUB_LOG"\n'
            'if [ "$1" = ci ]; then\n'
            '  [ -z "$FAIL_NPM_CI" ] || exit 8\n'
            "  rm -rf node_modules\n  mkdir -p node_modules/.bin\n"
            "else\n"
            "  mkdir -p .next\n"
            '  [ -z "$FAIL_BUILD" ] || exit 9\n'
            "  echo built > .next/BUILD_ID\n  echo generated > next-env.d.ts\n"
            "fi\n",
        )
        self.stub("brew", 'echo "brew $*" >> "$STUB_LOG"\n')
        self.curl()

    def stub(self, name: str, body: str) -> None:
        path = self.bin / name
        path.write_text("#!/bin/sh\n" + body)
        path.chmod(0o755)

    def remove_stub(self, name: str) -> None:
        (self.bin / name).unlink()

    def uname(self, system: str, machine: str) -> None:
        self.stub("uname", f'case "$1" in -s) echo {system};; -m) echo {machine};; esac\n')

    def ram(self, value: str) -> None:
        self.stub("sysctl", f'[ "$2" = hw.memsize ] && echo "{value}"\n')

    def disk(self, available_kib: str) -> None:
        self.stub(
            "df",
            "echo 'Filesystem 1024-blocks Used Available Capacity Mounted on'\n"
            f"echo '/dev/disk3s5 999999999 1 {available_kib} 1% /'\n",
        )

    def node(self, version: str) -> None:
        self.stub("node", f'echo "{version}"\n')

    def curl(self, exit_code: int = 0, installs_uv: bool = True) -> None:
        install_line = 'cp "$FAKE_UV" "$UV_INSTALL_DIR/uv"' if installs_uv else ":"
        self.stub(
            "curl",
            'echo "curl $*" >> "$STUB_LOG"\n'
            f"[ {exit_code} -eq 0 ] || exit {exit_code}\n"
            'while [ "$#" -gt 0 ]; do\n'
            '  if [ "$1" = -o ]; then out="$2"; fi\n  shift\ndone\n'
            """cat > "$out" <<'INSTALLER'\n"""
            'echo "sh NO_MODIFY=$INSTALLER_NO_MODIFY_PATH" >> "$STUB_LOG"\n'
            f"{install_line}\n"
            "INSTALLER\n",
        )

    def run(self, cwd: Path | None = None, **extra_env: str) -> subprocess.CompletedProcess[str]:
        env = {
            "PATH": f"{self.bin}:/usr/bin:/bin",
            "HOME": str(self.home),
            "STUB_LOG": str(self.log),
            "FAKE_UV": str(self.fake_uv),
            **extra_env,
        }
        return subprocess.run(
            [str(self.project / "install.sh")],
            cwd=cwd or self.project,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def take_calls(self) -> list[str]:
        """Returns the commands that change something since the last call, in order."""
        calls = self.log.read_text().splitlines() if self.log.exists() else []
        self.log.unlink(missing_ok=True)
        return calls

    def snapshot(self) -> dict[str, tuple[int, bytes]]:
        return {
            str(path.relative_to(self.project)): (path.stat().st_mtime_ns, path.read_bytes())
            for path in sorted(self.project.rglob("*"))
            if path.is_file()
        }


@pytest.fixture
def mac(tmp_path: Path) -> FakeMac:
    return FakeMac(tmp_path)


def assert_refused(mac: FakeMac, *expected: str) -> None:
    before = mac.snapshot()
    result = mac.run()
    assert result.returncode != 0, result.stdout
    assert "What to do:" in result.stderr
    for text in expected:
        assert text in result.stderr
    assert mac.take_calls() == []
    assert mac.snapshot() == before


def test_script_is_executable_and_valid_bash():
    assert os.stat(INSTALL).st_mode & stat.S_IXUSR
    result = subprocess.run(["/bin/bash", "-n", str(INSTALL)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_healthy_mac_installs_everything_in_order(mac):
    result = mac.run()
    assert result.returncode == 0, result.stderr
    assert mac.take_calls() == [UV_SYNC, NPM_CI, NPM_BUILD]
    assert (mac.project / "frontend/.next/BUILD_ID").is_file()
    assert "./qr start" in result.stdout


def test_works_from_another_directory(mac, tmp_path):
    result = mac.run(cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    assert (mac.project / ".venv/marker").is_file()
    assert (mac.project / "frontend/.next/BUILD_ID").is_file()


# Forced failures of each check.


def test_refuses_another_system(mac):
    mac.uname("Linux", "arm64")
    assert_refused(mac, "macOS")


def test_refuses_intel(mac):
    mac.uname("Darwin", "x86_64")
    assert_refused(mac, "Apple Silicon")


@pytest.mark.parametrize("ram", [8 * GIB, 16 * GIB - 1])
def test_refuses_too_little_ram(mac, ram):
    mac.ram(str(ram))
    assert_refused(mac, "16 GB")


def test_refuses_unreadable_ram(mac):
    mac.ram("unknown")
    assert_refused(mac, "RAM")


def test_refuses_too_little_disk(mac):
    mac.disk(str(10 * 1024 * 1024 - 1))
    assert_refused(mac, "10 GB", "Free up disk space")


def test_refuses_unreadable_disk(mac):
    mac.disk("-")
    assert_refused(mac, "disk")


def test_refuses_missing_node(mac):
    mac.remove_stub("node")
    assert_refused(mac, "Node.js is not installed", "https://nodejs.org")


@pytest.mark.parametrize("version", ["v20.8.1", "v18.20.4", "v8.17.0"])
def test_refuses_old_node(mac, version):
    mac.node(version)
    assert_refused(mac, version, "20.9", "https://nodejs.org")


def test_refuses_unreadable_node_version(mac):
    mac.node("oops")
    assert_refused(mac, "oops", "https://nodejs.org")


def test_refuses_missing_npm(mac):
    mac.remove_stub("npm")
    assert_refused(mac, "npm is not installed", "https://nodejs.org")


# Values just inside the limits.


def test_accepts_exactly_16_gb(mac):
    mac.ram(str(16 * GIB))
    assert mac.run().returncode == 0


def test_accepts_exactly_the_needed_disk(mac):
    mac.disk(str(10 * 1024 * 1024))
    assert mac.run().returncode == 0


@pytest.mark.parametrize("version", ["v20.9.0", "v20.10.0", "v21.0.0", "v24.11.0", "v100.1.0"])
def test_accepts_recent_node(mac, version):
    mac.node(version)
    result = mac.run()
    assert result.returncode == 0, result.stderr


# uv.


def test_existing_uv_is_kept(mac):
    assert mac.run().returncode == 0
    assert not any(call.startswith("curl") for call in mac.take_calls())


def test_missing_uv_is_installed_without_homebrew(mac):
    mac.uv.unlink()
    result = mac.run()
    assert result.returncode == 0, result.stderr
    calls = mac.take_calls()
    assert calls[0].startswith("curl ")
    assert "https://astral.sh/uv/" in calls[0]
    # INSTALLER_NO_MODIFY_PATH: the user's shell profiles are left alone.
    assert calls[1:] == ["sh NO_MODIFY=1", UV_SYNC, NPM_CI, NPM_BUILD]
    assert mac.uv.is_file()


def test_failed_uv_download_stops_with_an_instruction(mac):
    mac.uv.unlink()
    mac.curl(exit_code=22)
    result = mac.run()
    assert result.returncode != 0
    assert "could not install uv" in result.stderr
    assert "What to do:" in result.stderr
    assert UV_SYNC not in mac.take_calls()


def test_uv_installer_that_leaves_no_uv_stops(mac):
    mac.uv.unlink()
    mac.curl(installs_uv=False)
    result = mac.run()
    assert result.returncode != 0
    assert "What to do:" in result.stderr
    assert UV_SYNC not in mac.take_calls()


# Running again.


def test_second_run_changes_nothing_and_succeeds(mac):
    assert mac.run().returncode == 0
    mac.take_calls()
    before = mac.snapshot()

    result = mac.run()

    assert result.returncode == 0, result.stderr
    assert mac.snapshot() == before
    assert mac.take_calls() == [UV_SYNC]


def test_generated_frontend_files_do_not_trigger_a_rebuild(mac):
    assert mac.run().returncode == 0
    mac.take_calls()
    frontend = mac.project / "frontend"
    (frontend / "next-env.d.ts").write_text("changed by next\n")
    (frontend / "tsconfig.tsbuildinfo").write_text("changed by tsc\n")
    (frontend / "test-results").mkdir()
    (frontend / "test-results/run.json").write_text("{}\n")

    assert mac.run().returncode == 0
    assert mac.take_calls() == [UV_SYNC]


def test_changed_source_rebuilds_only(mac):
    assert mac.run().returncode == 0
    mac.take_calls()
    (mac.project / "frontend/app/page.tsx").write_text("export default 2\n")

    assert mac.run().returncode == 0
    assert mac.take_calls() == [UV_SYNC, NPM_BUILD]


def test_new_source_file_rebuilds(mac):
    assert mac.run().returncode == 0
    mac.take_calls()
    (mac.project / "frontend/app/other.tsx").write_text("export default 3\n")

    assert mac.run().returncode == 0
    assert mac.take_calls() == [UV_SYNC, NPM_BUILD]


def test_changed_lockfile_reinstalls_and_rebuilds(mac):
    assert mac.run().returncode == 0
    mac.take_calls()
    (mac.project / "frontend/package-lock.json").write_text('{"changed": true}\n')

    assert mac.run().returncode == 0
    assert mac.take_calls() == [UV_SYNC, NPM_CI, NPM_BUILD]


def test_deleted_node_modules_are_restored(mac):
    assert mac.run().returncode == 0
    mac.take_calls()
    shutil.rmtree(mac.project / "frontend/node_modules")

    assert mac.run().returncode == 0
    assert NPM_CI in mac.take_calls()


def test_deleted_build_is_redone(mac):
    assert mac.run().returncode == 0
    mac.take_calls()
    shutil.rmtree(mac.project / "frontend/.next")

    assert mac.run().returncode == 0
    assert mac.take_calls() == [UV_SYNC, NPM_BUILD]


# Failing steps.


def test_failed_uv_sync_stops_before_the_frontend(mac):
    result = mac.run(FAIL_UV="1")
    assert result.returncode != 0
    assert "What to do:" in result.stderr
    assert mac.take_calls() == [UV_SYNC]


def test_failed_npm_install_is_retried_on_the_next_run(mac):
    result = mac.run(FAIL_NPM_CI="1")
    assert result.returncode != 0
    assert "What to do:" in result.stderr
    assert mac.take_calls() == [UV_SYNC, NPM_CI]

    assert mac.run().returncode == 0
    assert mac.take_calls() == [UV_SYNC, NPM_CI, NPM_BUILD]


def test_failed_build_is_retried_on_the_next_run(mac):
    result = mac.run(FAIL_BUILD="1")
    assert result.returncode != 0
    assert "What to do:" in result.stderr
    assert mac.take_calls() == [UV_SYNC, NPM_CI, NPM_BUILD]

    assert mac.run().returncode == 0
    assert mac.take_calls() == [UV_SYNC, NPM_BUILD]


def test_build_failing_after_a_good_build_is_not_taken_for_done(mac):
    assert mac.run().returncode == 0
    (mac.project / "frontend/app/page.tsx").write_text("export default 2\n")
    assert mac.run(FAIL_BUILD="1").returncode != 0
    (mac.project / "frontend/app/page.tsx").write_text("export default 1\n")
    mac.take_calls()

    assert mac.run().returncode == 0
    assert mac.take_calls() == [UV_SYNC, NPM_BUILD]
