"""Checks that NOTICE.md lists every dependency and model, and matches what is installed."""

import importlib.metadata
import json
import re
import subprocess
import tomllib
from pathlib import Path

import pytest

from qrimage.generation.models import CONTROLNET, PIPELINE
from qrimage.scoring.readers import _WECHAT_URL

ROOT = Path(__file__).resolve().parents[2]
TEXT = (ROOT / "NOTICE.md").read_text()
PYPROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text())
PACKAGE = json.loads((ROOT / "frontend/package.json").read_text())
LOCK = json.loads((ROOT / "frontend/package-lock.json").read_text())["packages"]
DIFFQRCODER_README = (ROOT / "backend/qrimage/generation/third_party/diffqrcoder/README.md").read_text()

# What the metadata of a Python package says for each licence named in NOTICE.md.
METADATA_WORDING = {
    "Apache-2.0": "Apache",
    "BSD-3-Clause": "BSD",
    "MIT": "MIT",
    "MIT-CMU": "MIT-CMU",
}
WEIGHT_SUFFIXES = (".safetensors", ".ckpt", ".bin", ".pth", ".pt", ".caffemodel", ".onnx")
RESTRICTIONS = [
    "breaks any applicable law",
    "exploit or harm minors",
    "verifiably false information",
    "personal information",
    "defame, disparage or harass",
    "fully automated decisions",
    "discriminate",
    "vulnerabilities of a group",
    "medical advice",
    "immigration and asylum",
]


def section(heading: str) -> str:
    match = re.search(rf"^## {heading}\n(.*?)(?=^## |\Z)", TEXT, flags=re.MULTILINE | re.DOTALL)
    assert match, f"NOTICE.md has no section {heading}"
    return match.group(1)


def rows(heading: str) -> dict[str, dict[str, str]]:
    """The library table of a section, by library name, without "(development)" and the like."""
    table = {}
    for line in section(heading).splitlines():
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if not line.startswith("|") or cells[0] == "Library" or set(cells[0]) == {"-"}:
            continue
        name = cells[0].split(" (")[0]
        table[name] = {"version": cells[1], "licence": cells[2], "checked_from": cells[3]}
    return table


PYTHON = rows("Python libraries")
FRONTEND = rows("Frontend libraries")


def requirement_name(requirement: str) -> str:
    return re.match(r"[A-Za-z0-9._-]+", requirement).group(0)


PYTHON_INSTALLED = [
    requirement_name(item)
    for item in PYPROJECT["project"]["dependencies"] + PYPROJECT["dependency-groups"]["dev"]
]
PYTHON_BUILD = [requirement_name(item) for item in PYPROJECT["build-system"]["requires"]]
FRONTEND_DIRECT = [*PACKAGE["dependencies"], *PACKAGE["devDependencies"]]


def declared_licence(name: str) -> str:
    metadata = importlib.metadata.distribution(name).metadata
    classifiers = [item for item in metadata.get_all("Classifier", []) if "License" in item]
    return " ".join([metadata.get("License-Expression") or "", metadata.get("License") or "", *classifiers])


def git_lines(*arguments: str) -> list[str]:
    result = subprocess.run(["git", *arguments], cwd=ROOT, capture_output=True, text=True, check=True)
    return result.stdout.splitlines()


def test_python_table_lists_exactly_the_dependencies():
    assert set(PYTHON) == set(PYTHON_INSTALLED + PYTHON_BUILD)


def test_frontend_table_lists_exactly_the_direct_dependencies():
    assert set(FRONTEND) == set(FRONTEND_DIRECT)


@pytest.mark.parametrize("name", PYTHON_INSTALLED)
def test_python_row_matches_the_installed_package(name):
    row = PYTHON[name]
    assert row["version"] == importlib.metadata.version(name)
    assert METADATA_WORDING[re.split(r"[ ,]", row["licence"])[0]] in declared_licence(name)
    assert row["checked_from"]


def test_build_backend_has_a_licence():
    assert PYTHON["hatchling"]["licence"] == "MIT"


@pytest.mark.parametrize("name", FRONTEND_DIRECT)
def test_frontend_row_matches_the_lockfile(name):
    locked = LOCK[f"node_modules/{name}"]
    row = FRONTEND[name]
    assert row["version"] == locked["version"]
    assert row["licence"] == locked["license"]
    assert row["checked_from"]


@pytest.mark.parametrize("name", ["## This project", "MIT license", "(LICENSE)"])
def test_names_the_licence_of_this_project(name):
    assert name in TEXT


def test_this_project_is_mit():
    assert (ROOT / "LICENSE").read_text().startswith("MIT License")
    assert PYPROJECT["project"]["license"] == "MIT"


def test_diffqrcoder_is_listed_at_the_reused_commit():
    commit = re.search(r"commit `([0-9a-f]{40})`", DIFFQRCODER_README).group(1)
    reused = section("Reused code")
    assert commit in reused
    assert "MIT according to its README" in reused
    assert "arXiv:2409.06355" in reused


@pytest.mark.parametrize(
    ("source", "name", "licence"),
    [
        (CONTROLNET, "QR Code Monster v2", "OpenRAIL++"),
        (PIPELINE, "DreamShaper 8", "CreativeML OpenRAIL-M"),
    ],
)
def test_models_are_listed_at_the_pinned_revision(source, name, licence):
    row = next(line for line in section("Models").splitlines() if line.startswith(f"| [{name}]"))
    assert source.repo_id in row
    assert source.revision in row
    assert licence in row


def test_wechat_models_are_listed():
    branch = _WECHAT_URL.split("/")[-2]
    row = next(line for line in section("Models").splitlines() if line.startswith("| [WeChat"))
    assert branch in row
    assert "Apache-2.0" in row


@pytest.mark.parametrize("restriction", RESTRICTIONS)
def test_lists_the_use_restrictions(restriction):
    assert restriction in section("Models")


def test_says_vgg16_weights_are_not_used():
    assert "### VGG16 weights\n\nNot used." in TEXT


def test_the_code_really_does_not_use_vgg16():
    for path in (ROOT / "backend/qrimage").rglob("*.py"):
        code = path.read_text()
        assert not re.search(r"^\s*(from|import)\s+torchvision", code, flags=re.MULTILINE), path
        assert not re.search(r"\bvgg16\s*\(", code, flags=re.IGNORECASE), path


def test_mentions_the_trademark():
    assert '"QR Code" is a registered trademark of Denso Wave' in TEXT


def test_links_point_to_files_that_exist():
    targets = re.findall(r"\]\(([^)]+)\)", TEXT)
    local = [target for target in targets if not target.startswith("https://")]
    assert local
    for target in local:
        assert (ROOT / target).is_file(), target


def test_no_weights_in_the_history():
    assert git_lines("log", "--all", "--oneline", "--", "*.safetensors", "*.ckpt") == []
    objects = [line.split(" ", 1)[-1] for line in git_lines("rev-list", "--objects", "--all")]
    assert [name for name in objects if name.endswith(WEIGHT_SUFFIXES)] == []


def test_no_weights_are_tracked():
    assert [name for name in git_lines("ls-files") if name.endswith(WEIGHT_SUFFIXES)] == []
