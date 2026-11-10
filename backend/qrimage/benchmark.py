"""Measurements behind docs/benchmark.md. Their raw data is in docs/benchmark.json.

    uv run python -m qrimage.benchmark error-correction [--limit 4]
    uv run python -m qrimage.benchmark video [--limit 4]
    uv run python -m qrimage.benchmark video-improve [--limit 4]
    uv run python -m qrimage.benchmark report

`error-correction` and `video` generate and score the next images not yet
measured, and `video-improve` runs SR-MPGD on the next images of `video` scoring
below 50. Each does at most MAX_BATCH per command and saves each image as soon
as it is done. Run it again until it says nothing is left. `report` then
rewrites the tables of docs/benchmark.md and the summary of the README from
docs/benchmark.json.
"""

import argparse
import json
import os
import re
import statistics
import subprocess
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

from PIL import Image

from qrimage import config
from qrimage.feasibility import SUBJECTS
from qrimage.qr import build_qr

RESULTS_FILE = config.ROOT / "docs" / "benchmark.json"
DOC_FILE = config.ROOT / "docs" / "benchmark.md"
README_FILE = config.ROOT / "README.md"
IMAGES_DIR = config.OUTPUTS_DIR / "benchmark"

DOC_INTRO = """# Benchmark

Every number here is a computer score from `score_image`, measured on this one Mac. It is not a test with phones. The raw data of each image is in `docs/benchmark.json`.
"""

# An image takes about 90 s and a foreground command at most 10 minutes.
MAX_BATCH = 4
CONTENT = "https://example.com"
# Compared levels. The first one is kept when their mean scores are equal.
LEVELS = ("H", "M")
# Ten subjects: the five prompts of the feasibility measurements, with two seeds each.
PAIRS = tuple((prompt, seed + offset) for offset in (0, 1) for prompt, seed in SUBJECTS)
GOOD_SCORE = 50
# Fifty images for the video: the same five prompts, with ten seeds each that
# the comparison of error correction levels did not use.
VIDEO_PAIRS = tuple((prompt, seed + offset) for offset in range(10, 20) for prompt, seed in SUBJECTS)
SCORE_BANDS = ((0, 0), (1, 24), (25, 49), (50, 74), (75, 99), (100, 100))


def error_correction_plan() -> list[dict[str, Any]]:
    """Return every image to measure: each prompt and seed once per level."""
    return [
        {"level": level, "prompt": prompt, "seed": seed}
        for prompt, seed in PAIRS
        for level in LEVELS
    ]


def parse_power_source(pmset_output: str) -> str:
    """Return the source named by `pmset -g batt`, such as "AC Power" or "Battery Power"."""
    match = re.search(r"Now drawing from '([^']+)'", pmset_output)
    if match is None:
        raise ValueError("No power source in the output of pmset -g batt")
    return match.group(1)


def read_power_source() -> str:
    completed = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True, check=True)
    return parse_power_source(completed.stdout)


def load_results() -> dict:
    return json.loads(RESULTS_FILE.read_text()) if RESULTS_FILE.is_file() else {}


def _save_results(results: dict) -> None:
    # Replaced in one step, so that an interrupted run leaves a readable file.
    temporary = RESULTS_FILE.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n")
    temporary.replace(RESULTS_FILE)


def _load_default_pipeline() -> Any:
    from qrimage.jobs import load_limited_pipeline

    return load_limited_pipeline()


def _generate(*arguments: Any) -> Any:
    from qrimage.generation.generate import generate

    return generate(*arguments)


def _score(image: Any, expected: str) -> Any:
    from qrimage.scoring.score import score_image

    return score_image(image, expected)


def _improve(*arguments: Any) -> Any:
    from qrimage.generation.improve import improve

    return improve(*arguments)


def _check_batch(limit: int) -> None:
    if not 1 <= limit <= MAX_BATCH:
        raise ValueError(f"A batch holds 1 to {MAX_BATCH} images, got {limit}")


def _reads(report: Any) -> dict[str, int]:
    return {
        "score": report.score,
        "successful_reads": report.successful_reads,
        "total_reads": report.total_reads,
    }


def _key(image: dict[str, Any]) -> tuple[str, str, int]:
    return image["level"], image["prompt"], image["seed"]


def pending_images(done: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return the images of the plan that are not in `done`, in the order of the plan."""
    measured = {_key(image) for image in done}
    return [image for image in error_correction_plan() if _key(image) not in measured]


def measure_error_correction(
    limit: int = MAX_BATCH,
    pipeline_loader: Callable[[], Any] = _load_default_pipeline,
    generator: Callable[..., Any] = _generate,
    scorer: Callable[[Any, str], Any] = _score,
    power_source: Callable[[], str] = read_power_source,
) -> int:
    """Measure up to `limit` images not done yet, and return how many are left."""
    _check_batch(limit)

    from qrimage.generation.generate import GenerationParams

    results = load_results()
    section = results.setdefault("error_correction", {"images": []})
    section.update(content=CONTENT, parameters=asdict(GenerationParams()))
    pending = pending_images(section["images"])
    if not pending:
        return 0

    pipeline = pipeline_loader()
    for planned in pending[:limit]:
        spec = build_qr(CONTENT, ec=planned["level"])
        power = power_source()
        started = time.perf_counter()
        image = generator(pipeline, spec, planned["prompt"], planned["seed"])
        seconds = time.perf_counter() - started

        report = scorer(image, CONTENT)
        folder = IMAGES_DIR / "error-correction" / planned["level"]
        folder.mkdir(parents=True, exist_ok=True)
        image.save(folder / f"{planned['seed']}.png")

        section["images"].append(
            {
                **planned,
                "version": spec.version,
                "canvas": spec.canvas,
                "seconds": round(seconds, 2),
                **_reads(report),
                "power": power,
            }
        )
        _save_results(results)
        print(f"error-correction: {section['images'][-1]}", flush=True)

    return len(pending) - min(limit, len(pending))


def video_plan() -> list[dict[str, Any]]:
    """Return every image of the video numbers."""
    return [{"prompt": prompt, "seed": seed} for prompt, seed in VIDEO_PAIRS]


def pending_video_images(done: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return the images of the video plan that are not in `done`, in the order of the plan."""
    measured = {(image["prompt"], image["seed"]) for image in done}
    return [image for image in video_plan() if (image["prompt"], image["seed"]) not in measured]


def pending_improvements(images: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return the images scoring below GOOD_SCORE that SR-MPGD has not run on yet."""
    return [image for image in images if image["score"] < GOOD_SCORE and "improvement" not in image]


def measure_video(
    limit: int = MAX_BATCH,
    pipeline_loader: Callable[[], Any] = _load_default_pipeline,
    generator: Callable[..., Any] = _generate,
    scorer: Callable[[Any, str], Any] = _score,
    power_source: Callable[[], str] = read_power_source,
) -> int:
    """Generate up to `limit` images not done yet, on default settings, and return how many are left."""
    _check_batch(limit)

    from qrimage.generation.generate import GenerationParams

    spec = build_qr(CONTENT)
    results = load_results()
    section = results.setdefault("video", {"images": []})
    section.update(content=CONTENT, level=spec.ec, parameters=asdict(GenerationParams()))
    pending = pending_video_images(section["images"])
    if not pending:
        return 0

    pipeline = pipeline_loader()
    folder = IMAGES_DIR / "video"
    folder.mkdir(parents=True, exist_ok=True)
    for planned in pending[:limit]:
        power = power_source()
        started = time.perf_counter()
        image = generator(pipeline, spec, planned["prompt"], planned["seed"])
        seconds = time.perf_counter() - started

        report = scorer(image, CONTENT)
        image.save(folder / f"{planned['seed']}.png")

        section["images"].append(
            {
                **planned,
                "version": spec.version,
                "canvas": spec.canvas,
                "seconds": round(seconds, 2),
                **_reads(report),
                "power": power,
            }
        )
        _save_results(results)
        print(f"video: {section['images'][-1]}", flush=True)

    return len(pending) - min(limit, len(pending))


def improve_video(
    limit: int = MAX_BATCH,
    pipeline_loader: Callable[[], Any] = _load_default_pipeline,
    improver: Callable[..., Any] = _improve,
    scorer: Callable[[Any, str], Any] = _score,
    power_source: Callable[[], str] = read_power_source,
) -> int:
    """Run SR-MPGD on up to `limit` images below GOOD_SCORE, and return how many are left."""
    _check_batch(limit)
    results = load_results()
    section = results.get("video", {"images": []})
    if pending_video_images(section["images"]):
        raise ValueError(f"{len(pending_video_images(section['images']))} images are not generated yet")

    from qrimage.generation.improve import ImprovementParams

    pending = pending_improvements(section["images"])
    if not pending:
        return 0

    section["improvement_parameters"] = asdict(ImprovementParams())
    spec = build_qr(CONTENT, ec=section["level"])
    pipeline = pipeline_loader()
    folder = IMAGES_DIR / "video"
    for measured in pending[:limit]:
        with Image.open(folder / f"{measured['seed']}.png") as opened:
            image = opened.convert("RGB")

        power = power_source()
        started = time.perf_counter()
        improved = improver(pipeline, spec, image)
        seconds = time.perf_counter() - started

        report = scorer(improved, CONTENT)
        improved.save(folder / f"{measured['seed']}-improved.png")

        measured["improvement"] = {"seconds": round(seconds, 2), **_reads(report), "power": power}
        _save_results(results)
        print(f"video-improve: {measured['seed']} {measured['score']} -> {report.score}", flush=True)

    return len(pending) - min(limit, len(pending))


def _of_level(images: list[dict[str, Any]], level: str) -> list[dict[str, Any]]:
    return [image for image in images if image["level"] == level]


def mean_score(images: list[dict[str, Any]]) -> float:
    return statistics.mean(image["score"] for image in images)


def best_level(images: list[dict[str, Any]]) -> str:
    """Return the level with the higher mean score, and the first of LEVELS on a tie."""
    return max(LEVELS, key=lambda level: mean_score(_of_level(images, level)))


def _table(header: list[str], rows: list[list[Any]]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(str(cell) for cell in row) + " |" for row in rows]
    return "\n".join(lines)


def _power_text(measured: list[dict[str, Any]]) -> str:
    power = Counter(item["power"] for item in measured)
    return ", ".join(f"{source} for {count} images" for source, count in sorted(power.items()))


def render_error_correction(section: dict[str, Any]) -> str:
    """Return the part of docs/benchmark.md about error correction."""
    images = section["images"]
    if pending_images(images):
        raise ValueError(f"{len(pending_images(images))} images are not measured yet")

    summary = []
    for level in LEVELS:
        measured = _of_level(images, level)
        scores = [image["score"] for image in measured]
        seconds = [image["seconds"] for image in measured]
        good = sum(score >= GOOD_SCORE for score in scores)
        summary.append(
            [
                level,
                len(measured),
                measured[0]["version"],
                measured[0]["canvas"],
                f"{mean_score(measured):.1f}",
                f"{statistics.median(scores):g}",
                min(scores),
                max(scores),
                f"{good} of {len(measured)}",
                f"{statistics.mean(seconds):.1f}",
            ]
        )

    by_subject = []
    for prompt, seed in PAIRS:
        row = [prompt, seed]
        for name in ("score", "seconds"):
            for level in LEVELS:
                row.append(next(image[name] for image in images if _key(image) == (level, prompt, seed)))
        by_subject.append(row)

    parameters = section["parameters"]
    chosen = best_level(images)
    means = " against ".join(f"{mean_score(_of_level(images, level)):.1f} for {level}" for level in LEVELS)

    return "\n\n".join(
        [
            f"Content `{section['content']}`, the same {len(PAIRS)} prompts and seeds at each level. "
            f"Default settings: {parameters['steps']} steps, guidance {parameters['guidance_scale']}, "
            f"ControlNet {parameters['controlnet_scale']}. Seconds cover generation only.",
            _table(
                [
                    "Level",
                    "Images",
                    "QR version",
                    "Canvas px",
                    "Mean score",
                    "Median score",
                    "Min score",
                    "Max score",
                    f"Images scoring {GOOD_SCORE} or more",
                    "Mean s/image",
                ],
                summary,
            ),
            _table(
                ["Prompt", "Seed", *(f"{level} score" for level in LEVELS), *(f"{level} s" for level in LEVELS)],
                by_subject,
            ),
            f"Power during the timed runs, from `pmset -g batt`: {_power_text(images)}.",
            f"Conclusion: the level with the higher mean score becomes the default, and H stays on a tie. "
            f"The mean scores are {means}, so `config.ERROR_CORRECTION` is `{chosen}`.",
        ]
    )


def score_after_improvement(image: dict[str, Any]) -> int:
    """Return the score of the improved version, or of the original when none was made."""
    return image["improvement"]["score"] if "improvement" in image else image["score"]


def _share(scores: list[int]) -> str:
    good = sum(score >= GOOD_SCORE for score in scores)
    return f"{good} of {len(scores)} ({100 * good / len(scores):.0f}%)"


def _band_label(low: int, high: int) -> str:
    return str(low) if low == high else f"{low} to {high}"


def _check_video_complete(section: dict[str, Any]) -> None:
    images = section["images"]
    if pending_video_images(images):
        raise ValueError(f"{len(pending_video_images(images))} images are not generated yet")
    if pending_improvements(images):
        raise ValueError(f"{len(pending_improvements(images))} images are not improved yet")


def render_video(section: dict[str, Any]) -> str:
    """Return the part of docs/benchmark.md with the numbers of the video."""
    _check_video_complete(section)
    images = section["images"]
    before = [image["score"] for image in images]
    after = [score_after_improvement(image) for image in images]
    improved = [image for image in images if "improvement" in image]

    stages = [
        [
            name,
            f"{statistics.mean(scores):.1f}",
            f"{statistics.median(scores):g}",
            min(scores),
            max(scores),
            _share(scores),
        ]
        for name, scores in (("As generated", before), (f"After SR-MPGD on the images below {GOOD_SCORE}", after))
    ]

    timed = [["Generation", images]]
    if improved:
        timed.append(["SR-MPGD", [image["improvement"] for image in improved]])
    timing = [
        [
            name,
            len(measured),
            f"{statistics.mean(item['seconds'] for item in measured):.1f}",
            f"{min(item['seconds'] for item in measured):g}",
            f"{max(item['seconds'] for item in measured):g}",
        ]
        for name, measured in timed
    ]
    total_seconds = sum(image["seconds"] for image in images) + sum(
        image["improvement"]["seconds"] for image in improved
    )

    distribution = [
        [
            _band_label(low, high),
            sum(low <= score <= high for score in before),
            sum(low <= score <= high for score in after),
        ]
        for low, high in SCORE_BANDS
    ]

    by_prompt = []
    for prompt, _ in SUBJECTS:
        of_prompt = [image for image in images if image["prompt"] == prompt]
        scores_after = [score_after_improvement(image) for image in of_prompt]
        scores_before = [image["score"] for image in of_prompt]
        by_prompt.append(
            [
                prompt,
                len(of_prompt),
                f"{statistics.mean(scores_before):.1f}",
                _share(scores_before),
                f"{statistics.mean(scores_after):.1f}",
                _share(scores_after),
            ]
        )

    rose = sum(image["improvement"]["score"] > image["score"] for image in improved)
    fell = sum(image["improvement"]["score"] < image["score"] for image in improved)
    power = f"generation: {_power_text(images)}"
    if improved:
        power += f"; SR-MPGD: {_power_text([image['improvement'] for image in improved])}"
    parameters = section["parameters"]

    return "\n\n".join(
        [
            f"{len(images)} images over {len(SUBJECTS)} prompts, content `{section['content']}`, "
            f"error correction level {section['level']}. Default settings: {parameters['steps']} steps, "
            f"guidance {parameters['guidance_scale']}, ControlNet {parameters['controlnet_scale']}. "
            f"SR-MPGD ran with its default settings on every image scoring below {GOOD_SCORE}. "
            "These are computer scores from `score_image`, on this one Mac. No phone was involved.",
            _table(
                ["Stage", "Mean score", "Median score", "Min score", "Max score", f"Images scoring {GOOD_SCORE} or more"],
                stages,
            ),
            _table(["Step", "Images", "Mean s/image", "Min s", "Max s"], timing),
            f"Seconds cover generation or SR-MPGD only, not the model load or the scoring. "
            f"Generating all {len(images)} images and improving those below {GOOD_SCORE} "
            f"took {total_seconds / len(images):.1f} s per image on average.",
            f"Of the {len(improved)} images improved, the score rose on {rose}, fell on {fell} "
            f"and stayed the same on {len(improved) - rose - fell}.",
            "Score distribution, in images:",
            _table(["Score", "As generated", f"After SR-MPGD on the images below {GOOD_SCORE}"], distribution),
            _table(
                [
                    "Prompt",
                    "Images",
                    "Mean score",
                    f"Scoring {GOOD_SCORE} or more",
                    "Mean score after SR-MPGD",
                    f"Scoring {GOOD_SCORE} or more after SR-MPGD",
                ],
                by_prompt,
            ),
            f"Power during the timed runs, from `pmset -g batt`, {power}.",
        ]
    )


def render_video_summary(section: dict[str, Any]) -> str:
    """Return the short summary of the video numbers for the README."""
    _check_video_complete(section)
    images = section["images"]
    before = [image["score"] for image in images]
    after = [score_after_improvement(image) for image in images]
    improved = [image for image in images if "improvement" in image]
    seconds = statistics.mean(image["seconds"] for image in images)

    lines = [
        f"- **Speed**: {seconds:.1f} seconds per image on average, generation only.",
        f"- **As generated**: {_share(before)} images score {GOOD_SCORE} or more. "
        f"The mean score is {statistics.mean(before):.1f}.",
        f"- **After \"Improve\" on the {len(improved)} images below {GOOD_SCORE}**: {_share(after)} images "
        f"score {GOOD_SCORE} or more. The mean score is {statistics.mean(after):.1f}.",
    ]
    return "\n\n".join(
        [
            "### Measured results",
            f"{len(images)} images over {len(SUBJECTS)} prompts, on default settings. These are computer scores "
            "from the score above, on this one Mac, not tests with a phone.",
            "\n".join(lines),
            "The tables are in [`docs/benchmark.md`](docs/benchmark.md), and the raw data of each image "
            "in [`docs/benchmark.json`](docs/benchmark.json). The figures under Limits come from an earlier "
            "run of five images, in [`docs/feasibility.md`](docs/feasibility.md).",
        ]
    )


def replace_section(document: str, name: str, body: str) -> str:
    """Return `document` with the part between the markers of `name` set to `body`."""
    block = f"<!-- {name}:start -->\n{body.strip()}\n<!-- {name}:end -->"
    pattern = re.compile(rf"<!-- {name}:start -->.*?<!-- {name}:end -->", re.DOTALL)
    if pattern.search(document):
        return pattern.sub(lambda _: block, document)
    return f"{document.rstrip()}\n\n{block}\n"


def write_report() -> None:
    """Rewrite the sections of docs/benchmark.md and the README summary from the raw data."""
    results = load_results()
    document = DOC_FILE.read_text() if DOC_FILE.is_file() else DOC_INTRO
    body = "## Error correction: H against M\n\n" + render_error_correction(results["error_correction"])
    document = replace_section(document, "error-correction", body)
    if "video" in results:
        document = replace_section(document, "video", "## Video numbers\n\n" + render_video(results["video"]))
        README_FILE.write_text(
            replace_section(README_FILE.read_text(), "measured-results", render_video_summary(results["video"]))
        )
    DOC_FILE.write_text(document)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="qrimage.benchmark")
    commands = parser.add_subparsers(dest="command", required=True)
    compare = commands.add_parser("error-correction", help="measure the next images of H against M")
    compare.add_argument("--limit", type=int, default=MAX_BATCH, help=f"images in this batch, at most {MAX_BATCH}")
    video = commands.add_parser("video", help="generate the next images of the video numbers")
    video.add_argument("--limit", type=int, default=MAX_BATCH, help=f"images in this batch, at most {MAX_BATCH}")
    improvement = commands.add_parser("video-improve", help="run SR-MPGD on the next images below 50")
    improvement.add_argument("--limit", type=int, default=MAX_BATCH, help=f"images in this batch, at most {MAX_BATCH}")
    commands.add_parser("report", help="rewrite docs/benchmark.md and the README from docs/benchmark.json")
    args = parser.parse_args(argv)

    if args.command == "report":
        write_report()
        print(DOC_FILE)
    else:
        measure = {
            "error-correction": measure_error_correction,
            "video": measure_video,
            "video-improve": improve_video,
        }[args.command]
        print(f"{args.command}: {measure(args.limit)} images left", flush=True)
    return 0


if __name__ == "__main__":
    # Measurements read models/ only, and must not reach the network.
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    raise SystemExit(main())
