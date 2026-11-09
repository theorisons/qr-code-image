"""Score an image: how many readers find the expected content under each condition.

Every condition is read by every reader, as specified in docs/architecture.md.
"""

from dataclasses import asdict, dataclass
from typing import Any, Literal

from PIL import Image

from qrimage.scoring.conditions import CONDITIONS
from qrimage.scoring.readers import READERS

Status = Literal["ok", "wrong_content", "not_found"]


@dataclass(frozen=True)
class Read:
    reader: str
    status: Status
    decoded: str | None


@dataclass(frozen=True)
class ConditionReport:
    name: str
    label: str
    passed: int
    total: int
    reads: list[Read]


@dataclass(frozen=True)
class ScoreReport:
    score: int
    successful_reads: int
    total_reads: int
    expected: str
    conditions: list[ConditionReport]

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON-ready form described in docs/architecture.md."""
        return asdict(self)


def _judge(reader: str, decoded: list[str], expected: str) -> Read:
    if expected in decoded:
        return Read(reader, "ok", expected)
    if decoded:
        return Read(reader, "wrong_content", decoded[0])
    return Read(reader, "not_found", None)


def score_image(image: Image.Image, expected: str) -> ScoreReport:
    """Read `image` under every condition with every reader, and compare to `expected`."""
    conditions = []
    for condition in CONDITIONS:
        transformed = condition(image)
        reads = [_judge(reader.name, reader(transformed), expected) for reader in READERS]
        conditions.append(
            ConditionReport(
                name=condition.name,
                label=condition.label,
                passed=sum(read.status == "ok" for read in reads),
                total=len(reads),
                reads=reads,
            )
        )

    successful = sum(condition.passed for condition in conditions)
    total = sum(condition.total for condition in conditions)
    return ScoreReport(
        score=round(100 * successful / total),
        successful_reads=successful,
        total_reads=total,
        expected=expected,
        conditions=conditions,
    )
