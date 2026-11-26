"""Measure generation on this Mac, for docs/feasibility.md.

    uv run python -m qrimage.feasibility generate float32
    uv run python -m qrimage.feasibility report

Each measurement runs in its own process, so that its peak memory is its own.
Results are merged into docs/feasibility-results.json, and `report` prints the
tables of docs/feasibility.md from that file.
"""

import argparse
import json
import os
import re
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
from PIL import Image

from qrimage import config

RESULTS_FILE = config.ROOT / "docs" / "feasibility-results.json"
IMAGES_DIR = config.OUTPUTS_DIR / "feasibility"

CONTENT = "https://example.com"
# Five prompts of different kinds, each with its own seed.
SUBJECTS = (
    ("a watercolor painting of a forest", 101),
    ("a medieval city seen from above, detailed illustration", 202),
    ("a bowl of ramen on a wooden table, photograph", 303),
    ("a coral reef with colorful fish, underwater photograph", 404),
    ("a snowy mountain village at night, oil painting", 505),
)

# Below this mean brightness (0 to 255) an image counts as black.
BLACK_LIMIT = 5
GB = 1024**3


def is_black(image: Image.Image) -> bool:
    return float(np.asarray(image.convert("RGB")).mean()) < BLACK_LIMIT


def parse_peak_footprint(time_output: str) -> int:
    """Return the bytes of "peak memory footprint" from the output of `time -l`."""
    match = re.search(r"(\d+)\s+peak memory footprint", time_output)
    if match is None:
        raise ValueError("No peak memory footprint in the output of /usr/bin/time -l")
    return int(match.group(1))


class GpuMemorySampler:
    """Record the highest memory the Metal driver has allocated for this process."""

    def __enter__(self):
        import torch

        self.peak = 0
        self._stop = threading.Event()

        def sample():
            while not self._stop.wait(0.1):
                self.peak = max(self.peak, torch.mps.driver_allocated_memory())

        self._thread = threading.Thread(target=sample, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *details):
        self._stop.set()
        self._thread.join()


def _image_path(precision: str, index: int) -> Path:
    return IMAGES_DIR / precision / f"{index:03d}.png"


def _quality(image: Image.Image) -> dict:
    from qrimage.scoring.score import score_image

    return {"score": score_image(image, CONTENT).score, "black": is_black(image)}


def measure_generate(precision: str) -> dict:
    from qrimage.generation.generate import generate
    from qrimage.generation.models import load_pipeline
    from qrimage.qr import build_qr

    spec = build_qr(CONTENT)
    pipeline = load_pipeline(precision)
    _image_path(precision, 0).parent.mkdir(parents=True, exist_ok=True)

    images = []
    with GpuMemorySampler() as sampler:
        for index, (prompt, seed) in enumerate(SUBJECTS):
            start = time.perf_counter()
            image = generate(pipeline, spec, prompt, seed)
            seconds = time.perf_counter() - start
            image.save(_image_path(precision, index))
            images.append({"prompt": prompt, "seed": seed, "seconds": round(seconds, 2), **_quality(image)})
            print(f"generate {precision} {index}: {images[-1]}", flush=True)
    return {"canvas": spec.canvas, "gpu_peak_bytes": sampler.peak, "images": images}


def load_results() -> dict:
    return json.loads(RESULTS_FILE.read_text()) if RESULTS_FILE.is_file() else {}


def _write_results(results: dict) -> None:
    RESULTS_FILE.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n")


def _run_measured(precision: str) -> None:
    """Run one measurement in a child process and merge its result into the file."""
    part = IMAGES_DIR / f"{precision}.json"
    part.parent.mkdir(parents=True, exist_ok=True)
    command = ["/usr/bin/time", "-l", sys.executable, "-m", "qrimage.feasibility", "child", str(part), precision]
    # Measurements read models/ only, and must not reach the network.
    completed = subprocess.run(command, env={**os.environ, "HF_HUB_OFFLINE": "1"}, capture_output=True, text=True)
    sys.stdout.write(completed.stdout)
    sys.stderr.write(completed.stderr)
    if completed.returncode != 0:
        raise SystemExit(f"Measurement {precision} failed with exit code {completed.returncode}")

    measurement = json.loads(part.read_text())
    measurement["peak_footprint_bytes"] = parse_peak_footprint(completed.stderr)
    results = load_results()
    results[precision] = measurement
    _write_results(results)


def _mean(values) -> float:
    return statistics.mean(values)


def _table(header: list[str], rows: list[list]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(str(cell) for cell in row) + " |" for row in rows]
    return "\n".join(lines)


def _gib(data: dict, name: str) -> str:
    return f"{data[name] / GB:.1f}"


def render(results: dict) -> str:
    """Return the measurement tables of docs/feasibility.md."""
    sections = []

    rows = []
    for precision, data in results.items():
        images = data["images"]
        seconds = [image["seconds"] for image in images]
        rows.append(
            [
                precision,
                len(images),
                f"{_mean(seconds):.1f}",
                f"{min(seconds):.1f}",
                f"{max(seconds):.1f}",
                _gib(data, "peak_footprint_bytes"),
                _gib(data, "gpu_peak_bytes"),
                sum(image["black"] for image in images),
                f"{_mean([image['score'] for image in images]):.1f}",
            ]
        )
    sections.append(
        "### Generation\n\n"
        + _table(
            [
                "Precision",
                "Images",
                "Mean s/image",
                "Min s",
                "Max s",
                "Peak footprint GiB",
                "Peak GPU GiB",
                "Black images",
                "Mean score",
            ],
            rows,
        )
    )

    rows = []
    for precision, data in results.items():
        for index, image in enumerate(data["images"]):
            rows.append([precision, index, image["seconds"], image["score"], image["black"]])
    sections.append(
        "### Generation, image by image\n\n"
        + _table(["Precision", "Image", "Seconds", "Score", "Black"], rows)
    )

    return "\n\n".join(sections) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="qrimage.feasibility")
    commands = parser.add_subparsers(dest="command", required=True)
    generate_parser = commands.add_parser("generate")
    generate_parser.add_argument("precision", choices=("float32", "float16"))
    commands.add_parser("report")
    child_parser = commands.add_parser("child")
    child_parser.add_argument("part", type=Path)
    child_parser.add_argument("precision", choices=("float32", "float16"))
    args = parser.parse_args(argv)

    if args.command == "report":
        print(render(load_results()), end="")
    elif args.command == "generate":
        _run_measured(args.precision)
    else:
        measurement = measure_generate(args.precision)
        args.part.write_text(json.dumps(measurement, indent=2, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
