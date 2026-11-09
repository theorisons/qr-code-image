"""Command-line entry points, reached through the ./qr launcher."""

import argparse
import json
import sys
from typing import TYPE_CHECKING

from PIL import Image, ImageOps

if TYPE_CHECKING:
    from qrimage.scoring.score import ScoreReport


def not_implemented(args: argparse.Namespace) -> int:
    print(f"qr {args.command}: not implemented yet", file=sys.stderr)
    return 1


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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="qr", description="QR code image tool.")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("start", help="start the backend and the frontend").set_defaults(
        run=not_implemented
    )
    commands.add_parser("stop", help="stop the backend and the frontend").set_defaults(
        run=not_implemented
    )

    score = commands.add_parser("score", help="score an image against its expected content")
    score.add_argument("image", help="path to the image")
    score.add_argument("content", help="content the QR code should decode to")
    score.add_argument("--json", action="store_true", help="print the full report as JSON")
    score.set_defaults(run=run_score)

    commands.add_parser("try", help="generate one image and score it").set_defaults(
        run=not_implemented
    )
    commands.add_parser("demo", help="run a real batch and print its events").set_defaults(
        run=not_implemented
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
