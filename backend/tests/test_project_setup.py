"""Checks that the uv project, its dependencies and the launcher are set up."""

import importlib
import os
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
QR = ROOT / "qr"

SUBCOMMANDS = ["start", "stop", "score", "try", "demo"]


def run_qr(*args: str, cwd: Path = ROOT) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(QR), *args], cwd=cwd, capture_output=True, text=True, timeout=120
    )


def git_ignores(path: str) -> bool:
    result = subprocess.run(["git", "check-ignore", "-q", path], cwd=ROOT)
    assert result.returncode in (0, 1), f"git check-ignore failed for {path}"
    return result.returncode == 0


@pytest.fixture(scope="module")
def pyproject() -> dict:
    return tomllib.loads((ROOT / "pyproject.toml").read_text())


def test_lockfile_exists():
    assert (ROOT / "uv.lock").is_file()


def test_python_is_312(pyproject):
    assert pyproject["project"]["requires-python"] == ">=3.12,<3.13"
    assert sys.version_info[:2] == (3, 12)


def test_package_lives_in_backend():
    import qrimage

    assert Path(qrimage.__file__).resolve() == ROOT / "backend/qrimage/__init__.py"


@pytest.mark.parametrize(
    "module",
    [
        "torch",
        "torchvision",
        "diffusers",
        "transformers",
        "accelerate",
        "safetensors",
        "cv2",
        "zxingcpp",
        "Vision",
        "qrcode",
        "PIL",
        "numpy",
        "fastapi",
        "uvicorn",
        "sse_starlette",
        "pytest",
        "httpx",
        "skimage",
    ],
)
def test_dependency_imports(module):
    importlib.import_module(module)


def test_scikit_image_is_dev_only(pyproject):
    assert not any(d.startswith("scikit-image") for d in pyproject["project"]["dependencies"])
    assert any(d.startswith("scikit-image") for d in pyproject["dependency-groups"]["dev"])


def test_opencv_4_has_wechat_reader():
    import cv2

    assert cv2.__version__.startswith("4.")
    assert hasattr(cv2, "wechat_qrcode")


def test_mps_is_available():
    import torch

    assert torch.backends.mps.is_available() is True


def test_test_photos_load_offline():
    from skimage import data

    for photo in (data.astronaut, data.chelsea, data.coffee):
        assert photo().ndim == 3


def test_gpu_marker_is_registered():
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "--markers"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert "@pytest.mark.gpu:" in result.stdout


def test_unknown_markers_are_rejected(pyproject):
    assert "--strict-markers" in pyproject["tool"]["pytest"]["ini_options"]["addopts"]


@pytest.mark.parametrize(
    "path",
    [
        "outputs/run/000.png",
        "models/wechat/detect.caffemodel",
        ".venv/bin/python",
        "backend/qrimage/__pycache__/cli.cpython-312.pyc",
        ".pytest_cache/v/cache/lastfailed",
    ],
)
def test_generated_files_are_ignored(path):
    assert git_ignores(path)


@pytest.mark.parametrize(
    "path", ["uv.lock", "pyproject.toml", "qr", "backend/qrimage/generation/models.py"]
)
def test_source_files_are_not_ignored(path):
    assert not git_ignores(path)


def test_launcher_is_executable():
    assert os.access(QR, os.X_OK)


def test_launcher_lists_every_subcommand():
    result = run_qr("--help")
    assert result.returncode == 0, result.stderr
    for command in SUBCOMMANDS:
        assert command in result.stdout


def test_launcher_passes_arguments_to_the_subcommand():
    result = run_qr("score", "--help")
    assert result.returncode == 0, result.stderr
    assert "usage: qr score" in result.stdout
    assert "image" in result.stdout
    assert "content" in result.stdout


def test_launcher_rejects_an_unknown_subcommand():
    result = run_qr("nonsense")
    assert result.returncode == 2
    assert "invalid choice" in result.stderr


def test_launcher_works_from_another_directory(tmp_path):
    (tmp_path / "argparse.py").write_text("raise RuntimeError('shadowed')\n")
    result = run_qr("--help", cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    assert "score" in result.stdout
