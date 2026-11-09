"""The outputs/ folder, the only store of runs and images.

The layout and the rules are in docs/architecture.md. Files are written under a
temporary name and renamed, so a reader never sees half a file.
"""

import json
import os
import re
import secrets
import struct
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import Image

from qrimage import config

# Checked with fullmatch before any id touches a path, which also refuses path traversal.
_RUN_ID = re.compile(r"\d{8}-\d{6}-[0-9a-f]{6}")
_IMAGE_ID = re.compile(r"\d{3}(-improved)?")

_RUN_FIELDS = {
    "content": str,
    "prompt": str,
    "count": int,
    "parameters": dict,
    "created_at": str,
}
_IMAGE_FIELDS = {
    "seed": int,
    "parameters": dict,
    "report": dict,
    "duration_seconds": (int, float),
}


class InvalidIdError(ValueError):
    """A run or image id does not have the form this store gives its ids."""


class NotFoundError(LookupError):
    """The run or image does not exist, or cannot be read."""


def _run_folder(run_id: str) -> Path:
    if not _RUN_ID.fullmatch(run_id):
        raise InvalidIdError(f"invalid run id: {run_id!r}")
    return config.OUTPUTS_DIR / run_id


def _check_image_id(image_id: str) -> None:
    if not _IMAGE_ID.fullmatch(image_id):
        raise InvalidIdError(f"invalid image id: {image_id!r}")


def _to_json(data: dict[str, Any]) -> bytes:
    return (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def _temporary(path: Path) -> Path:
    return path.with_name(f".{path.name}.tmp")


def _write_bytes(path: Path, data: bytes) -> None:
    temporary = _temporary(path)
    temporary.write_bytes(data)
    os.replace(temporary, path)


def _write_png(path: Path, image: Image.Image) -> None:
    temporary = _temporary(path)
    image.save(temporary, format="PNG")
    os.replace(temporary, path)


def _read_json(path: Path, fields: dict[str, Any]) -> dict[str, Any] | None:
    """Return the JSON object at `path`, or None if it is unreadable or lacks a field."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(data, dict):
        return None
    if not all(isinstance(data.get(name), kind) for name, kind in fields.items()):
        return None
    return data


def _png_is_complete(path: Path) -> bool:
    try:
        with Image.open(path) as image:
            image.verify()
    except (
        OSError,
        ValueError,
        SyntaxError,
        EOFError,
        struct.error,
        Image.DecompressionBombError,
    ):
        return False
    return True


def _image_record(run_id: str, image_id: str, details: dict[str, Any]) -> dict[str, Any]:
    improved = image_id.endswith("-improved")
    return {
        "id": image_id,
        "run_id": run_id,
        "url": f"/api/runs/{run_id}/images/{image_id}/file",
        "score": details["report"]["score"],
        "report": details["report"],
        "seed": details["seed"],
        "improved_from": image_id.removesuffix("-improved") if improved else None,
        "parameters": details["parameters"],
        "duration_seconds": details["duration_seconds"],
    }


def _load_image(run_id: str, folder: Path, image_id: str) -> dict[str, Any] | None:
    details = _read_json(folder / f"{image_id}.json", _IMAGE_FIELDS)
    if details is None or not isinstance(details["report"].get("score"), int):
        return None
    if not _png_is_complete(folder / f"{image_id}.png"):
        return None
    return _image_record(run_id, image_id, details)


def _load_run(run_id: str) -> dict[str, Any] | None:
    """Return a run with its readable images, or None if its run.json is not usable."""
    folder = _run_folder(run_id)
    run = _read_json(folder / "run.json", _RUN_FIELDS)
    if run is None:
        return None

    image_ids = [path.stem for path in folder.glob("*.json") if _IMAGE_ID.fullmatch(path.stem)]
    loaded = (_load_image(run_id, folder, image_id) for image_id in image_ids)
    images = [image for image in loaded if image is not None]
    images.sort(key=lambda image: (-image["score"], image["id"]))
    return {"id": run_id, **run, "images": images}


def create_run(content: str, prompt: str, count: int, parameters: dict[str, Any]) -> str:
    """Create an empty run folder and return its id."""
    now = datetime.now()
    run_id = f"{now:%Y%m%d-%H%M%S}-{secrets.token_hex(3)}"
    data = _to_json(
        {
            "content": content,
            "prompt": prompt,
            "count": count,
            "parameters": parameters,
            "created_at": now.isoformat(timespec="microseconds"),
        }
    )
    folder = _run_folder(run_id)
    folder.mkdir(parents=True)
    _write_bytes(folder / "run.json", data)
    return run_id


def save_image(
    run_id: str,
    image_id: str,
    image: Image.Image,
    seed: int,
    parameters: dict[str, Any],
    report: dict[str, Any],
    duration_seconds: float,
) -> dict[str, Any]:
    """Save an image and its details into a run, and return the image as the API shows it."""
    folder = _run_folder(run_id)
    _check_image_id(image_id)
    if _read_json(folder / "run.json", _RUN_FIELDS) is None:
        raise NotFoundError(f"no such run: {run_id}")

    details = {
        "seed": seed,
        "parameters": parameters,
        "report": report,
        "duration_seconds": round(duration_seconds, 2),
    }
    data = _to_json(details)
    # The JSON goes last: once it exists, the PNG is complete.
    _write_png(folder / f"{image_id}.png", image)
    _write_bytes(folder / f"{image_id}.json", data)
    return _image_record(run_id, image_id, details)


def read_run(run_id: str) -> dict[str, Any]:
    """Return one run, its images sorted by score, best first."""
    run = _load_run(run_id)
    if run is None:
        raise NotFoundError(f"no such run: {run_id}")
    return run


def list_runs() -> list[dict[str, Any]]:
    """Return the runs that have at least one readable image, newest first."""
    if not config.OUTPUTS_DIR.is_dir():
        return []
    names = [path.name for path in config.OUTPUTS_DIR.iterdir() if _RUN_ID.fullmatch(path.name)]
    loaded = (_load_run(name) for name in names)
    runs = [run for run in loaded if run is not None and run["images"]]
    runs.sort(key=lambda run: (run["created_at"], run["id"]), reverse=True)
    return runs


def image_path(run_id: str, image_id: str) -> Path:
    """Return the path of an image's PNG file."""
    folder = _run_folder(run_id)
    _check_image_id(image_id)
    if _load_image(run_id, folder, image_id) is None:
        raise NotFoundError(f"no such image: {run_id}/{image_id}")
    return folder / f"{image_id}.png"
