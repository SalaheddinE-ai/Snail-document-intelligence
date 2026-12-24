"""Measure extraction on realistic documents, counting silent errors apart.

The synthetic corpus writes the exact labels the rules look for, so it checks
the wiring and not the reading. These documents were laid out and printed by a
browser: title blocks, French labels, wrapped titles, pictures of pages.

A wrong value that is *proposed* is the worst outcome, because nobody will look
at it. A wrong or missing value that is sent to review is only unfinished work.
"""

from __future__ import annotations

import json
import tempfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from snail.application import process_pdf
from snail.domain.models import ExtractedField
from snail.storage.artifacts import LocalArtifactStore

REALISTIC_DIR = Path(__file__).with_name("realistic")
Split = Literal["dev", "held_out"]
Outcome = Literal["correct", "correct_in_review", "abstained", "silent_error"]


@dataclass(frozen=True, slots=True)
class RealisticDocument:
    id: str
    split: str
    checks: str
    scanned: bool
    expected: dict[str, str | None]

    @property
    def path(self) -> Path:
        return REALISTIC_DIR / f"{self.id}.pdf"


def load_realistic(split: Split | None = None) -> list[RealisticDocument]:
    """Return the committed documents, optionally for one split."""

    index = json.loads((REALISTIC_DIR / "golden.json").read_text(encoding="utf-8"))
    return [RealisticDocument(**entry) for entry in index if split in (None, entry["split"])]


def judge(expected: str | None, field: ExtractedField | None) -> Outcome:
    """Classify one field. ``expected=None`` means no value may be proposed."""

    if field is None or field.value is None:
        return "correct" if expected is None else "abstained"
    if field.status != "proposed":
        if expected is None:
            return "correct"
        return "correct_in_review" if field.value == expected else "abstained"
    return "correct" if field.value == expected else "silent_error"


def run_realistic(split: Split | None = None) -> dict[str, Any]:
    """Run the real pipeline on the documents and return a JSON-ready report."""

    documents: list[dict[str, Any]] = []
    totals: Counter[str] = Counter()
    with tempfile.TemporaryDirectory(prefix="snail-realistic-") as directory:
        store = LocalArtifactStore(Path(directory) / "blobs")
        for item in load_realistic(split):
            outcome = process_pdf(item.path, blob_store=store, max_upload_bytes=50 * 1024 * 1024)
            found = {field.name: field for field in outcome.context.extracted_fields}
            fields: dict[str, Any] = {}
            for name, expected in item.expected.items():
                field = found.get(name)
                result = judge(expected, field)
                totals[result] += 1
                fields[name] = {
                    "outcome": result,
                    "expected": expected,
                    "found": field.value if field else None,
                    "status": field.status if field else None,
                }
            documents.append(
                {"id": item.id, "split": item.split, "checks": item.checks, "fields": fields}
            )
    outcomes: tuple[Outcome, ...] = ("correct", "correct_in_review", "abstained", "silent_error")
    return {
        "documents": len(documents),
        "fields": sum(totals.values()),
        **{name: totals[name] for name in outcomes},
        "per_document": documents,
    }
