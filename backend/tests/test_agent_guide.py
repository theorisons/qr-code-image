"""Checks that AGENTS.md and docs/architecture.md match the repository."""

import json
import os
import re
import shlex
import subprocess
from pathlib import Path

import pytest

from qrimage.cli import build_parser

ROOT = Path(__file__).resolve().parents[2]
AGENTS = (ROOT / "AGENTS.md").read_text()
ARCHITECTURE = (ROOT / "docs/architecture.md").read_text()
GUIDES = {"AGENTS.md": AGENTS, "docs/architecture.md": ARCHITECTURE}
INSTALLER = (ROOT / "install.sh").read_text()
WORKFLOW = (ROOT / ".claude/workflows/run-phase.js").read_text()
BUILD_DIR = ROOT / "docs/how-it-was-built"
BUILD_GUIDE = (BUILD_DIR / "README.md").read_text()
API = (ROOT / "backend/qrimage/api.py").read_text()
PACKAGE = json.loads((ROOT / "frontend/package.json").read_text())
LOCK = json.loads((ROOT / "frontend/package-lock.json").read_text())

# A guide may write a path from the root, from the Python package or from the frontend.
BASES = [ROOT, ROOT / "backend/qrimage", ROOT / "frontend"]
# Created when the tool runs or installs, so a fresh clone does not have them.
GENERATED = (
    "outputs/",
    "models/",
    ".run/",
    "frontend/node_modules/",
    "frontend/.next/",
    ".claude/settings.local.json",
)
# File names of a run folder, described by docs/architecture.md under "Storage".
RUN_FILES = {"run.json"}
FILE_SUFFIX = re.compile(r"\.(py|ts|tsx|js|mjs|md|json|sh|toml|lock)$")


def without_fences(text: str) -> str:
    return re.sub(r"^```.*?^```$", "", text, flags=re.MULTILINE | re.DOTALL)


def inline_code(text: str) -> list[str]:
    return re.findall(r"`([^`\n]+)`", without_fences(text))


def is_path(token: str) -> bool:
    if " " in token or token.startswith(("/", "~")) or token in RUN_FILES:
        return False
    return "/" in token or bool(FILE_SUFFIX.search(token))


def written_paths() -> list[tuple[str, str]]:
    return sorted({(name, token) for name, text in GUIDES.items() for token in inline_code(text) if is_path(token)})


def layout_paths() -> list[str]:
    section = ARCHITECTURE.split("## Layout", 1)[1]
    block = re.search(r"^```\n(.*?)^```$", section, flags=re.MULTILINE | re.DOTALL).group(1)
    paths = []
    parent = ""
    for line in block.splitlines():
        entry = line.split()[0]
        if line.startswith(" "):
            paths.append(parent + entry)
        else:
            parent = entry
            paths.append(entry)
    return paths


def is_generated(path: str) -> bool:
    return path.startswith(GENERATED)


def is_git_ignored(path: str) -> bool:
    return subprocess.run(["git", "check-ignore", "-q", path], cwd=ROOT).returncode == 0


def exists(path: str) -> bool:
    return any((base / path).exists() for base in BASES)


def installer_number(name: str) -> int:
    match = re.search(rf"^{name}=(\d+)$", INSTALLER, flags=re.MULTILINE)
    assert match, f"{name} is not set in install.sh"
    return int(match.group(1))


def node_minimum(spec: str) -> tuple[int, int]:
    match = re.fullmatch(r">=(\d+)\.(\d+)(\.0)?", spec)
    assert match, f"not a plain minimum version: {spec}"
    return int(match.group(1)), int(match.group(2))


def documented(pattern: str) -> list[str]:
    return sorted({found for text in GUIDES.values() for found in re.findall(pattern, without_fences(text))})


def workflow_phases() -> list[tuple[str, str, list[str]]]:
    rows = re.findall(r"^  (\d+): \{ file: '([^']+)',.*tasks: \[([^\]]*)\] \},$", WORKFLOW, flags=re.MULTILINE)
    return [(number, name, re.findall(r"'([^']+)'", tasks)) for number, name, tasks in rows]


@pytest.mark.parametrize(("guide", "path"), written_paths())
def test_every_written_path_exists(guide, path):
    if is_generated(path):
        assert is_git_ignored(path), f"{guide} calls {path} generated, but git would track it"
    else:
        assert exists(path), f"{guide} names {path}, which does not exist"


@pytest.mark.parametrize("path", layout_paths())
def test_every_layout_entry_exists(path):
    if is_generated(path):
        assert is_git_ignored(path), f"{path} is generated, but git would track it"
    else:
        assert (ROOT / path).exists(), f"docs/architecture.md lists {path}, which does not exist"


def test_the_path_search_finds_the_paths_it_should():
    paths = {path for _, path in written_paths()}
    assert {
        ".claude/workflows/run-phase.js",
        "docs/how-it-was-built/README.md",
        "generation/models.py",
        "components/Studio.tsx",
        "docs/architecture.md",
    } <= paths
    assert not is_path("/api/runs")
    assert not is_path("run.json")
    assert not exists("generation/no_such_file.py")


@pytest.mark.parametrize("command", documented(r"`(\./qr [^`]+)`"))
def test_every_qr_command_is_accepted_by_the_parser(command):
    filled = re.sub(r"\[(.*?)\]", r"\1", command).replace(" N", " 1")
    arguments = shlex.split(filled)[1:]
    assert build_parser().parse_args(arguments).run


def test_qr_commands_are_found():
    assert len(documented(r"`(\./qr [^`]+)`")) >= 3


@pytest.mark.parametrize("script", documented(r"`npm run ([\w:-]+)`"))
def test_every_npm_script_exists(script):
    assert script in PACKAGE["scripts"]


@pytest.mark.parametrize(
    "command",
    [
        "./install.sh",
        'uv run pytest -m "not gpu"',
        "uv run pytest -m gpu",
        "npm test",
        "npm run lint",
        "npm run test:e2e",
        "npx playwright install chromium",
    ],
)
def test_agents_gives_every_test_command(command):
    assert f"`{command}`" in AGENTS


def test_npm_test_is_a_script():
    assert "test" in PACKAGE["scripts"]


def test_agents_says_where_tests_run_from():
    testing = AGENTS.split("## Testing", 1)[1].split("\n## ", 1)[0]
    assert "repository root" in testing
    assert "`frontend/`" in testing
    assert "Node 24" in testing


def test_agents_points_to_the_build_guide_and_to_contributing():
    assert "`run-phase`" in AGENTS
    assert "`.claude/workflows/run-phase.js`" in AGENTS
    assert "`docs/how-it-was-built/README.md`" in AGENTS
    assert "`CONTRIBUTING.md`" in AGENTS
    assert (ROOT / "CONTRIBUTING.md").is_file()


def test_the_build_guide_says_how_to_run_a_phase():
    assert '`{"phase": <number>}`' in BUILD_GUIDE
    assert "`run-phase`" in BUILD_GUIDE
    assert "`.claude/workflows/run-phase.js`" in BUILD_GUIDE


def test_the_workflow_reads_its_briefs_from_the_build_guide_folder():
    assert "`docs/how-it-was-built/${current.file}`" in WORKFLOW
    assert "docs/phases" not in WORKFLOW


def test_the_restart_option_in_the_build_guide_is_read_by_the_workflow():
    assert '`{"phase": 6, "from": "6.3"}`' in BUILD_GUIDE
    assert "args.from" in WORKFLOW


@pytest.mark.parametrize("script", ["install.sh", "qr"])
def test_the_commands_at_the_root_can_be_run(script):
    assert os.access(ROOT / script, os.X_OK)


def test_every_phase_of_the_workflow_has_its_brief_and_tasks():
    phases = workflow_phases()
    assert len(phases) == len(list(BUILD_DIR.glob("[0-9]*.md")))
    for number, name, tasks in phases:
        brief = (BUILD_DIR / name).read_text()
        assert name.startswith(f"{number}-")
        assert re.findall(r"^### (\d+\.\d+)", brief, flags=re.MULTILINE) == tasks


def test_the_phase_without_a_commit_is_stated():
    assert re.search(r"^  0: \{ file: '0-smoke\.md', commit: null,", WORKFLOW, flags=re.MULTILINE)
    assert "phase 0" in BUILD_GUIDE.lower()


def test_node_engine_matches_the_installer():
    minimum = (installer_number("MIN_NODE_MAJOR"), installer_number("MIN_NODE_MINOR"))
    assert minimum == (20, 9)
    assert node_minimum(PACKAGE["engines"]["node"]) == minimum


def test_the_lockfile_has_the_same_node_engine():
    assert LOCK["packages"][""]["engines"] == PACKAGE["engines"]


def test_the_api_table_matches_the_routes():
    written = re.findall(r"^\| (GET|POST) \| `(/api/[^`]+)` \|", ARCHITECTURE, flags=re.MULTILINE)
    served = re.findall(r'@app\.(get|post)\("(/api/[^"]+)"', API)
    assert sorted(written) == sorted((method.upper(), path) for method, path in served)
