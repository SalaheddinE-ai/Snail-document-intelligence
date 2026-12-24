"""Measure extraction on real documents published by public bodies.

The documents are not copied here: ``public_documents.json`` keeps the address,
the fingerprint and the values that a person read on the pages, written down
before the first run. ``python -m snail.evaluation.public FOLDER`` downloads the
missing files, checks them and prints the report.

A value is expected only when the document prints it. ``null`` means that Snail
must not propose anything: "March 2026" is not a complete date.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
import urllib.request
from collections import Counter
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter
from typing import Any

import pypdfium2 as pdfium

from snail.application import process_pdf
from snail.domain.models import ExtractedField
from snail.errors import SnailError
from snail.evaluation.realistic import OUTCOMES, Outcome, Split
from snail.storage.artifacts import LocalArtifactStore

INDEX = Path(__file__).with_name("public_documents.json")
_SAME = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-"})


@dataclass(frozen=True, slots=True)
class PublicDocument:
    id: str
    split: str
    source: str
    url: str
    sha256: str
    expected: dict[str, list[str] | None]


def load_public(split: Split | None = None) -> list[PublicDocument]:
    index = json.loads(INDEX.read_text(encoding="utf-8"))
    return [PublicDocument(**entry) for entry in index if split in (None, entry["split"])]


def _same(expected: list[str], value: Any) -> bool:
    def plain(text: str) -> str:
        return " ".join(text.translate(_SAME).casefold().split())

    return plain(str(value)) in map(plain, expected)


def judge_public(expected: list[str] | None, field: ExtractedField | None) -> Outcome:
    """Classify one field; upper case and kinds of quotes do not count.

    ``correct_in_review``: the right value is offered, one click away.
    """

    if field is None or field.value is None:
        return "correct" if expected is None else "abstained"
    if expected is None:
        return "silent_error" if field.status == "proposed" else "correct"
    if field.status == "proposed":
        return "correct" if _same(expected, field.value) else "silent_error"
    offered = [field.value, *field.metadata.get("candidates", [])]
    return "correct_in_review" if any(_same(expected, item) for item in offered) else "abstained"


def fetch(item: PublicDocument, folder: Path) -> Path:
    """Return the file of ``item``, downloaded once and checked every time."""

    path = folder / f"{item.id}.pdf"
    if not path.exists():
        request = urllib.request.Request(item.url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(request, timeout=120) as answer:
            data = answer.read()
        if hashlib.sha256(data).hexdigest() != item.sha256:
            raise ValueError(f"{item.id}: the published file has changed")
        path.write_bytes(data)
    elif hashlib.sha256(path.read_bytes()).hexdigest() != item.sha256:
        raise ValueError(f"{item.id}: {path} is not the measured file")
    return path


def first_pages(path: Path, count: int, folder: Path) -> Path:
    """Write the first ``count`` pages of ``path`` in ``folder``."""

    source = pdfium.PdfDocument(path)
    short = pdfium.PdfDocument.new()
    short.import_pages(source, list(range(min(count, len(source)))))
    target = folder / path.name
    short.save(target)
    short.close()
    source.close()
    return target


def _measure(item: PublicDocument, folder: Path, work: Path, pages: int | None) -> dict[str, Any]:
    path = fetch(item, folder)
    if pages is not None:
        path = first_pages(path, pages, work)
    start = perf_counter()
    found: dict[str, ExtractedField] = {}
    refused = None
    try:
        outcome = process_pdf(
            path,
            blob_store=LocalArtifactStore(work / "blobs"),
            max_upload_bytes=100 * 1024 * 1024,
        )
        found = {field.name: field for field in outcome.context.extracted_fields}
    except SnailError as exc:
        refused = str(exc)
    fields = {}
    for name, expected in item.expected.items():
        field = found.get(name)
        fields[name] = {
            # A refused document leaves all its fields to a person.
            "outcome": "abstained" if refused else judge_public(expected, field),
            "expected": expected,
            "found": field.value if field else None,
            "status": field.status if field else None,
            "reason": field.metadata.get("reason") if field else None,
            "choices": field.metadata.get("candidates", []) if field else [],
        }
    return {
        "id": item.id,
        "split": item.split,
        "source": item.source,
        "seconds": round(perf_counter() - start, 1),
        "refused": refused,
        "fields": fields,
    }


def run_public(
    folder: Path, split: Split | None = None, pages: int | None = 5
) -> dict[str, Any]:
    """Run the real pipeline on the documents and return a JSON-ready report."""

    folder.mkdir(parents=True, exist_ok=True)
    documents = _run_all(load_public(split), folder, pages)
    totals = Counter(
        field["outcome"] for document in documents for field in document["fields"].values()
    )
    return {
        "documents": len(documents),
        "pages_read": pages or "all",
        "refused": sum(document["refused"] is not None for document in documents),
        "fields": sum(totals.values()),
        **{name: totals[name] for name in OUTCOMES},
        "per_document": documents,
    }


def _run_all(
    items: list[PublicDocument], folder: Path, pages: int | None
) -> list[dict[str, Any]]:
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda item: fetch(item, folder), items))
    with tempfile.TemporaryDirectory(prefix="snail-public-") as work:
        return [_measure(item, folder, Path(work), pages) for item in items]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("folder", type=Path, help="where the documents are kept")
    parser.add_argument("--split", choices=("dev", "held_out"))
    parser.add_argument("--pages", type=int, default=5, help="0 reads whole documents")
    options = parser.parse_args(argv)
    report = run_public(options.folder, options.split, options.pages or None)
    json.dump(report, sys.stdout, ensure_ascii=False, indent=1)
    return 1 if report["silent_error"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
