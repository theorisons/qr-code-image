"""Measure generation and SR-MPGD on this Mac, for docs/feasibility.md.

    uv run python -m qrimage.feasibility generate float32
    uv run python -m qrimage.feasibility improve float32
    uv run python -m qrimage.feasibility compare
    uv run python -m qrimage.feasibility report

Each measurement runs in its own process, so that its peak memory is its own.
Results are merged into docs/feasibility-results.json, and `report` prints the
tables of docs/feasibility.md from that file.

The "fixed" perceptual term and its VGG16 are no longer in the code. Their rows
stay in the results file, as the measurements that led to their removal.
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


def _quality(image: Image.Image, spec) -> dict:
    from qrimage.generation.improve import module_errors
    from qrimage.scoring.score import score_image

    return {
        "score": score_image(image, CONTENT).score,
        "module_errors": module_errors(image, spec),
        "black": is_black(image),
    }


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
            images.append({"prompt": prompt, "seed": seed, "seconds": round(seconds, 2), **_quality(image, spec)})
            print(f"generate {precision} {index}: {images[-1]}", flush=True)
    return {"canvas": spec.canvas, "gpu_peak_bytes": sampler.peak, "images": images}


def measure_improve(precision: str) -> dict:
    from qrimage.generation.improve import ImprovementParams, improve
    from qrimage.generation.models import load_pipeline
    from qrimage.qr import build_qr

    spec = build_qr(CONTENT)
    pipeline = load_pipeline(precision)
    params = ImprovementParams()

    images = []
    with GpuMemorySampler() as sampler:
        for index in range(len(SUBJECTS)):
            with Image.open(_image_path(precision, index)) as opened:
                image = opened.convert("RGB")
            before = _quality(image, spec)

            ticks = []
            start = time.perf_counter()
            result = improve(pipeline, spec, image, params, lambda *_: ticks.append(time.perf_counter()))
            seconds = time.perf_counter() - start

            result.save(IMAGES_DIR / precision / f"{index:03d}-original.png")
            gaps = [later - earlier for earlier, later in zip(ticks, ticks[1:])]
            images.append(
                {
                    "seconds": round(seconds, 2),
                    "iterations": len(ticks),
                    "seconds_per_iteration": round(statistics.mean(gaps), 2) if gaps else None,
                    "before": before,
                    "after": _quality(result, spec),
                }
            )
            print(f"improve {precision} {index}: {images[-1]}", flush=True)
    return {"iterations": params.iterations, "gpu_peak_bytes": sampler.peak, "images": images}


def mean_difference(first: Image.Image, second: Image.Image) -> float:
    """Return the mean absolute difference of two images, in gray levels (0 to 255)."""
    pixels = [np.asarray(image.convert("RGB"), dtype=np.float64) for image in (first, second)]
    return float(np.abs(pixels[0] - pixels[1]).mean())


def compare_perceptual_terms(precision: str) -> dict:
    """Compare the saved images of the original and the fixed perceptual term."""
    differences = []
    for index in range(len(SUBJECTS)):
        with Image.open(IMAGES_DIR / precision / f"{index:03d}-original.png") as original:
            with Image.open(IMAGES_DIR / precision / f"{index:03d}-fixed.png") as fixed:
                differences.append(round(mean_difference(original, fixed), 4))
    return {"differences": differences}


def load_results() -> dict:
    return json.loads(RESULTS_FILE.read_text()) if RESULTS_FILE.is_file() else {}


def _write_results(results: dict) -> None:
    RESULTS_FILE.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n")


def _run_measured(key: str, arguments: list[str]) -> None:
    """Run one measurement in a child process and merge its result into the file."""
    part = IMAGES_DIR / f"{key.replace('/', '-')}.json"
    part.parent.mkdir(parents=True, exist_ok=True)
    command = ["/usr/bin/time", "-l", sys.executable, "-m", "qrimage.feasibility", "child", str(part), *arguments]
    # Measurements read models/ only, and must not reach the network.
    completed = subprocess.run(command, env={**os.environ, "HF_HUB_OFFLINE": "1"}, capture_output=True, text=True)
    sys.stdout.write(completed.stdout)
    sys.stderr.write(completed.stderr)
    if completed.returncode != 0:
        raise SystemExit(f"Measurement {key} failed with exit code {completed.returncode}")

    measurement = json.loads(part.read_text())
    measurement["peak_footprint_bytes"] = parse_peak_footprint(completed.stderr)
    results = load_results()
    results[key] = measurement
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

    generated = {key: value for key, value in results.items() if key.startswith("generate/")}
    rows = []
    for key, data in generated.items():
        images = data["images"]
        seconds = [image["seconds"] for image in images]
        rows.append(
            [
                key.split("/")[1],
                len(images),
                f"{_mean(seconds):.1f}",
                f"{min(seconds):.1f}",
                f"{max(seconds):.1f}",
                _gib(data, "peak_footprint_bytes"),
                _gib(data, "gpu_peak_bytes"),
                sum(image["black"] for image in images),
                f"{_mean([image['score'] for image in images]):.1f}",
                f"{_mean([image['module_errors'] for image in images]):.1f}",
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
                "Mean module errors",
            ],
            rows,
        )
    )

    rows = []
    for key, data in generated.items():
        for index, image in enumerate(data["images"]):
            rows.append([key.split("/")[1], index, image["seconds"], image["score"], image["module_errors"], image["black"]])
    sections.append(
        "### Generation, image by image\n\n"
        + _table(["Precision", "Image", "Seconds", "Score", "Module errors", "Black"], rows)
    )

    improved = {key: value for key, value in results.items() if key.startswith("improve/")}
    if improved:
        rows = []
        for key, data in improved.items():
            _, precision, perceptual = key.split("/")
            images = data["images"]
            per_iteration = [image["seconds_per_iteration"] for image in images if image["seconds_per_iteration"]]
            rows.append(
                [
                    precision,
                    perceptual,
                    len(images),
                    f"{_mean(per_iteration):.2f}" if per_iteration else "n/a",
                    f"{_mean([image['iterations'] for image in images]):.1f}",
                    _gib(data, "peak_footprint_bytes"),
                    f"{_mean([image['before']['score'] for image in images]):.1f}",
                    f"{_mean([image['after']['score'] for image in images]):.1f}",
                    f"{_mean([image['before']['module_errors'] for image in images]):.1f}",
                    f"{_mean([image['after']['module_errors'] for image in images]):.1f}",
                ]
            )
        sections.append(
            "### SR-MPGD\n\n"
            + _table(
                [
                    "Precision",
                    "Perceptual",
                    "Images",
                    "Mean s/iteration",
                    "Mean iterations",
                    "Peak footprint GiB",
                    "Score before",
                    "Score after",
                    "Errors before",
                    "Errors after",
                ],
                rows,
            )
        )

        rows = []
        for key, data in improved.items():
            _, precision, perceptual = key.split("/")
            for index, image in enumerate(data["images"]):
                rows.append(
                    [
                        precision,
                        perceptual,
                        index,
                        image["iterations"],
                        image["seconds"],
                        f"{image['before']['score']} -> {image['after']['score']}",
                        f"{image['before']['module_errors']} -> {image['after']['module_errors']}",
                    ]
                )
        sections.append(
            "### SR-MPGD, image by image\n\n"
            + _table(["Precision", "Perceptual", "Image", "Iterations", "Seconds", "Score", "Module errors"], rows)
        )

    compared = {key: value for key, value in results.items() if key.startswith("compare/")}
    if compared:
        rows = [
            [key.split("/")[1], index, difference]
            for key, data in compared.items()
            for index, difference in enumerate(data["differences"])
        ]
        sections.append(
            "### Original against fixed perceptual term\n\n"
            + _table(["Precision", "Image", "Mean absolute difference (gray levels, 0 to 255)"], rows)
        )

    return "\n\n".join(sections) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="qrimage.feasibility")
    commands = parser.add_subparsers(dest="command", required=True)
    generate_parser = commands.add_parser("generate")
    generate_parser.add_argument("precision", choices=("float32", "float16"))
    improve_parser = commands.add_parser("improve")
    improve_parser.add_argument("precision", choices=("float32", "float16"))
    commands.add_parser("compare")
    commands.add_parser("report")
    child_parser = commands.add_parser("child")
    child_parser.add_argument("part", type=Path)
    child_parser.add_argument("arguments", nargs="+")
    args = parser.parse_args(argv)

    if args.command == "report":
        print(render(load_results()), end="")
    elif args.command == "generate":
        _run_measured(f"generate/{args.precision}", ["generate", args.precision])
    elif args.command == "improve":
        _run_measured(f"improve/{args.precision}/original", ["improve", args.precision])
    elif args.command == "compare":
        results = load_results()
        for precision in ("float32", "float16"):
            results[f"compare/{precision}"] = compare_perceptual_terms(precision)
        _write_results(results)
    else:
        kind, *rest = args.arguments
        measurement = measure_generate(*rest) if kind == "generate" else measure_improve(*rest)
        args.part.write_text(json.dumps(measurement, indent=2, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
