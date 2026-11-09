"""Command-line entry points, reached through the ./qr launcher."""

import argparse
import json
import secrets
import sys
import time
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PIL import Image, ImageOps

from qrimage import config

if TYPE_CHECKING:
    from qrimage.generation.generate import GenerationParams
    from qrimage.scoring.score import ScoreReport

DEMO_CONTENT = "https://example.com"
DEMO_PROMPT = "a watercolor painting of a forest"


def run_start(args: argparse.Namespace) -> int:
    from qrimage import launcher

    return launcher.start()


def run_stop(args: argparse.Namespace) -> int:
    from qrimage import launcher

    return launcher.stop()


def format_score_table(report: "ScoreReport") -> str:
    """Render one row per condition, one column per reader, then the final score."""
    readers = [read.reader for read in report.conditions[0].reads]
    rows = [["Condition", *readers, "Passed"]]
    for condition in report.conditions:
        statuses = [read.status for read in condition.reads]
        rows.append([condition.label, *statuses, f"{condition.passed}/{condition.total}"])

    widths = [max(len(row[column]) for row in rows) for column in range(len(rows[0]))]
    lines = ["  ".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip() for row in rows]
    lines.insert(1, "  ".join("-" * width for width in widths))
    lines += ["", f"Score: {report.score} ({report.successful_reads} of {report.total_reads} reads)"]
    return "\n".join(lines)


def run_score(args: argparse.Namespace) -> int:
    try:
        with Image.open(args.image) as opened:
            # A phone shows a photo the way its EXIF orientation says.
            image = ImageOps.exif_transpose(opened).convert("RGB")
    except OSError as error:
        print(f"qr score: cannot read image {args.image}: {error}", file=sys.stderr)
        return 1

    # Imported here so that --help and the other commands stay fast.
    from qrimage.scoring.score import score_image

    report = score_image(image, args.content)
    if args.json:
        print(json.dumps(report.to_dict(), indent=2, ensure_ascii=False))
    else:
        print(format_score_table(report))
    return 0


def save_try(
    image: Image.Image,
    content: str,
    prompt: str,
    seed: int,
    params: "GenerationParams",
    report: "ScoreReport",
    duration: float,
) -> Path:
    """Write one image as a run of one, in the layout of docs/architecture.md."""
    now = datetime.now()
    folder = config.OUTPUTS_DIR / f"{now:%Y%m%d-%H%M%S}-{secrets.token_hex(3)}"
    folder.mkdir(parents=True)

    parameters = asdict(params)
    run = {
        "content": content,
        "prompt": prompt,
        "count": 1,
        "parameters": parameters,
        "created_at": now.isoformat(timespec="seconds"),
    }
    details = {
        "seed": seed,
        "parameters": parameters,
        "report": report.to_dict(),
        "duration_seconds": round(duration, 2),
    }
    path = folder / "000.png"
    image.save(path)
    (folder / "000.json").write_text(json.dumps(details, indent=2, ensure_ascii=False) + "\n")
    (folder / "run.json").write_text(json.dumps(run, indent=2, ensure_ascii=False) + "\n")
    return path


def run_try(args: argparse.Namespace) -> int:
    # Imported here so that --help and the other commands stay fast.
    from qrimage.generation.generate import GenerationParams, check_request, generate
    from qrimage.generation.models import load_pipeline
    from qrimage.qr import build_qr
    from qrimage.scoring.score import score_image

    params = GenerationParams()
    seed = secrets.randbelow(2**32) if args.seed is None else args.seed
    # Bad input fails here, before the slow model load.
    try:
        check_request(args.prompt, seed, params)
        spec = build_qr(args.content)
    except ValueError as error:
        print(f"qr try: {error}", file=sys.stderr)
        return 1

    try:
        pipeline = load_pipeline()
    except RuntimeError as error:
        print(f"qr try: {error}", file=sys.stderr)
        return 1

    def show_step(step: int, total_steps: int) -> None:
        print(f"\rStep {step}/{total_steps}", end="", file=sys.stderr, flush=True)

    started = time.perf_counter()
    image = generate(pipeline, spec, args.prompt, seed, params, on_step=show_step)
    duration = time.perf_counter() - started
    print(file=sys.stderr)

    report = score_image(image, args.content)
    path = save_try(image, args.content, args.prompt, seed, params, report, duration)
    print(f"Image: {path}")
    print(f"Seed: {seed}")
    print(f"Score: {report.score} ({report.successful_reads} of {report.total_reads} reads)")
    print(f"Duration: {duration:.1f} s")
    return 0


def format_event(event: dict[str, Any]) -> str:
    """Render a job event on one line, leaving out the long score report."""
    fields = dict(event)
    kind = fields.pop("type")
    if "image" in fields:
        image = fields.pop("image")
        fields = {"id": image["id"], "score": image["score"], "seed": image["seed"]}
    return " ".join([kind, *(f"{name}={value}" for name, value in fields.items())])


def run_demo(args: argparse.Namespace) -> int:
    # Imported here so that --help and the other commands stay fast.
    from qrimage.jobs import JobManager

    manager = JobManager()
    try:
        try:
            job = manager.submit(DEMO_CONTENT, DEMO_PROMPT, args.count)
        except ValueError as error:
            print(f"qr demo: {error}", file=sys.stderr)
            return 1

        print(f"Run: {config.OUTPUTS_DIR / job.run_id}", flush=True)
        last_event = None
        for event in job.events():
            # Flushed so that events show as they come, even through a pipe.
            print(format_event(event), flush=True)
            last_event = event["type"]
        return 0 if last_event == "job_done" else 1
    except KeyboardInterrupt:
        print("qr demo: cancelled, finished images are kept", file=sys.stderr)
        return 130
    finally:
        manager.shutdown()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="qr", description="QR code image tool.")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("start", help="start the backend and the frontend").set_defaults(
        run=run_start
    )
    commands.add_parser("stop", help="stop the backend and the frontend").set_defaults(
        run=run_stop
    )

    score = commands.add_parser("score", help="score an image against its expected content")
    score.add_argument("image", help="path to the image")
    score.add_argument("content", help="content the QR code should decode to")
    score.add_argument("--json", action="store_true", help="print the full report as JSON")
    score.set_defaults(run=run_score)

    generate = commands.add_parser("try", help="generate one image and score it")
    generate.add_argument("prompt", help="what the image should show")
    generate.add_argument("--content", required=True, help="content the QR code holds")
    generate.add_argument("--seed", type=int, help="random seed, chosen at random by default")
    generate.set_defaults(run=run_try)

    demo = commands.add_parser("demo", help="run a real batch and print its events")
    demo.add_argument("--count", type=int, default=2, help="number of images, 2 by default")
    demo.set_defaults(run=run_demo)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
