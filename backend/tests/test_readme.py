"""Checks that the README says what it must, and that what it says matches the code."""

import re
import shlex
import subprocess
from pathlib import Path

import pytest

from qrimage import config
from qrimage.cli import build_parser
from qrimage.generation.models import CONTROLNET, PIPELINE
from qrimage.qr import build_qr
from qrimage.scoring.conditions import CONDITIONS
from qrimage.scoring.readers import READERS

ROOT = Path(__file__).resolve().parents[2]
TEXT = (ROOT / "README.md").read_text()
INSTALLER = (ROOT / "install.sh").read_text()
FEASIBILITY = (ROOT / "docs/feasibility.md").read_text()

SECTIONS = ["What it does", "Requirements", "Install", "Usage", "How the score works", "Limits", "Credits"]
QR_SUBCOMMANDS = {"start", "stop", "score", "try", "demo"}
PROGRAMS = {"git", "cd", "./install.sh", "./qr"}
CONTENT_LIMIT_BYTES = 58
IMAGE_PLACEHOLDER = "path/to/image.png"
EXPECTED = "https://example.com"


def commands() -> list[list[str]]:
    blocks = re.findall(r"^```sh\n(.*?)^```$", TEXT, flags=re.MULTILINE | re.DOTALL)
    return [shlex.split(line) for block in blocks for line in block.splitlines() if line.strip()]


def qr_commands() -> list[list[str]]:
    return [command for command in commands() if command[0] == "./qr"]


def local_links() -> list[str]:
    targets = re.findall(r"\]\(([^)]+)\)", TEXT)
    return [target for target in targets if not target.startswith(("http://", "https://"))]


def installer_value(name: str) -> str:
    match = re.search(rf"^{name}=(\S+)$", INSTALLER, flags=re.MULTILINE)
    assert match, f"{name} is not set in install.sh"
    return match.group(1)


def test_every_section_is_there():
    headings = re.findall(r"^## (.+)$", TEXT, flags=re.MULTILINE)
    assert headings == SECTIONS


@pytest.mark.parametrize("citation", ["DiffQRCoder", "WACV 2025", "arXiv:2409.06355", "arxiv.org/abs/2409.06355"])
def test_the_paper_is_cited(citation):
    assert citation in TEXT


def test_says_the_score_is_a_computer_estimate_and_not_a_phone_test():
    assert "computer estimate, not a phone test" in TEXT


def test_states_the_only_tested_machine():
    limits = TEXT.split("## Limits")[1]
    assert re.search(r"Only tested on one Mac.*M1 Max with 64 GB", limits)


def test_commands_use_only_known_programs():
    assert commands()
    assert {command[0] for command in commands()} <= PROGRAMS


def test_covers_every_qr_subcommand():
    assert {command[1] for command in qr_commands()} == QR_SUBCOMMANDS


@pytest.mark.parametrize("command", qr_commands(), ids=" ".join)
def test_qr_command_is_accepted_by_the_parser(command):
    build_parser().parse_args(command[1:])


def test_clone_folder_is_the_folder_cloned_into():
    clone = next(command for command in commands() if command[0] == "git")
    change_directory = next(command for command in commands() if command[0] == "cd")
    assert clone[1] == "clone"
    assert Path(clone[2]).stem == change_directory[1]


def test_installer_is_executable():
    assert (ROOT / "install.sh").stat().st_mode & 0o111


@pytest.mark.parametrize("target", local_links())
def test_local_link_exists(target):
    assert (ROOT / target).exists()


def test_local_links_were_found():
    assert "LICENSE" in local_links()


@pytest.mark.parametrize("command", [c for c in qr_commands() if c[1] == "score"], ids=" ".join)
def test_score_command_gives_100_on_a_classic_code(command, tmp_path):
    assert command[2] == IMAGE_PLACEHOLDER
    assert command[3] == EXPECTED
    image = tmp_path / "image.png"
    build_qr(EXPECTED).image.save(image)

    result = subprocess.run(
        [str(ROOT / "qr"), "score", str(image), *command[3:]],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert result.returncode == 0, result.stderr
    assert re.search(r'Score: 100\b|"score": 100\b', result.stdout), result.stdout


@pytest.mark.parametrize("condition", CONDITIONS, ids=lambda condition: condition.name)
def test_condition_is_in_the_table(condition):
    assert f"| {condition.label} |" in TEXT


def test_table_has_no_other_condition():
    section = TEXT.split("## How the score works")[1].split("## Limits")[0]
    rows = re.findall(r"^\| (.+?) \|", section, flags=re.MULTILINE)
    # The first row is the header. The separator row has no space after its bar.
    assert rows[1:] == [condition.label for condition in CONDITIONS]


def test_read_count_matches_the_scoring():
    total = len(CONDITIONS) * len(READERS)
    assert f"{len(CONDITIONS)} conditions" in TEXT
    assert f"{len(READERS)} QR readers" in TEXT
    assert f"{total} reads" in TEXT
    assert f"successful_reads / {total})" in TEXT


def test_minimums_match_the_installer():
    assert f"At least {installer_value('MIN_RAM_GIB')} GB of RAM" in TEXT
    assert f"At least {installer_value('MIN_DISK_GIB')} GB of free disk" in TEXT
    node = f"{installer_value('MIN_NODE_MAJOR')}.{installer_value('MIN_NODE_MINOR')}"
    assert f"[Node.js](https://nodejs.org) {node} or newer" in TEXT


def test_ram_minimum_matches_the_presets():
    assert config.RAM_PRESETS[0].min_ram_gib == int(installer_value("MIN_RAM_GIB"))


def test_address_matches_the_config():
    assert f"http://{config.HOST}:{config.FRONTEND_PORT}" in TEXT
    assert "0.0.0.0" not in TEXT


def test_speed_is_the_measured_one():
    assert f"about {config.SECONDS_PER_IMAGE[config.PRECISION]:.0f} seconds per image" in TEXT


def test_default_steps_are_right():
    assert f"default {config.STEPS} steps" in TEXT


def test_batch_limit_matches_the_config():
    assert f"{config.MAX_COUNT} images per run" in TEXT


def test_content_limit_matches_the_canvas_limit():
    assert f"{CONTENT_LIMIT_BYTES} bytes" in TEXT
    assert build_qr("a" * CONTENT_LIMIT_BYTES, ec="H").canvas <= config.MAX_CANVAS
    assert build_qr("a" * (CONTENT_LIMIT_BYTES + 1), ec="H").canvas > config.MAX_CANVAS


@pytest.mark.parametrize("measure", ["14.0", "27.6", "22.4", "72.6", "0.2"])
def test_measured_number_is_in_the_feasibility_report(measure):
    limits = TEXT.split("## Limits")[1].split("## Credits")[0]
    assert measure in limits
    assert re.search(rf"\b{re.escape(measure)}\b", FEASIBILITY)


@pytest.mark.parametrize("source", [CONTROLNET, PIPELINE], ids=lambda source: source.folder)
def test_model_links_are_the_models_downloaded(source):
    assert f"https://huggingface.co/{source.repo_id}" in TEXT
