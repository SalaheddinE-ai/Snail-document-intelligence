"""Built-in extraction schemas and schema loading.

Rules are ordinary JSON Schema properties extended with ``x-snail-extract``.

- ``strategy: "label"``: ``labels`` lists the wordings to look for, by language.
  The value is read on the same line, in the cell on the right or in the cell
  below. An optional ``pattern`` must match the whole value. ``weak_labels``
  are used when no label is found, always for review. ``fallback`` suggests an
  unlabelled value of the first pages: ``"heading"`` a title, ``"code"`` a
  document number, ``"date"`` a date.
- ``strategy: "regex"``: ``pattern`` is applied to every line and must capture a
  named group ``value`` (or group 1, or the whole match).

The value must also satisfy the property itself (``type``, ``format``, ``enum``…).
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from snail.errors import SchemaError

DEFAULT_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "TechnicalDocument",
    "type": "object",
    "required": ["reference", "title", "revision", "issue_date"],
    "properties": {
        "reference": {
            "type": "string",
            "description": "Document identifier, for example SPC-2026-101.",
            "x-snail-extract": {
                "strategy": "label",
                "labels": {
                    "en": [
                        "document id", "document no", "document number", "doc id", "doc no",
                        "drawing no", "drawing number", "reference", "reference no", "ref", "ac no",
                        "specification no", "report no", "procedure no", "standard no",
                    ],
                    "fr": [
                        "référence", "référence du document", "réf", "n° de document",
                        "n° document", "numéro de document", "n° de plan",
                    ],
                },
                "pattern": r"(?=\S*\d)[A-Z0-9][A-Z0-9._/-]{3,39}",
                "flags": "i",
                "fallback": "code",
            },
        },
        "title": {
            "type": "string",
            "x-snail-extract": {
                "strategy": "label",
                "labels": {
                    "en": ["title", "document title", "subject"],
                    "fr": ["titre", "titre du document", "objet", "désignation", "intitulé"],
                },
                "fallback": "heading",
            },
        },
        "revision": {
            "type": "string",
            "x-snail-extract": {
                "strategy": "label",
                "labels": {
                    "en": ["revision", "revision no", "rev", "version"],
                    "fr": ["révision", "rév", "indice", "indice de révision", "ind", "version"],
                },
                "pattern": r"[A-Z]{1,2}\d{0,2}|\d{1,3}(?:\.\d{1,3}){0,3}[a-z]?",
                "flags": "i",
            },
        },
        "issue_date": {
            "type": "string",
            "format": "date",
            "x-snail-extract": {
                "strategy": "label",
                "labels": {
                    "en": ["issue date", "date of issue", "issued", "issued on", "date",
                           "date published", "publication date"],
                    "fr": ["date d'émission", "date d'édition", "émis le", "date"],
                },
                "weak_labels": {
                    "en": ["approved", "approval date", "date approved", "effective date",
                           "date effective"],
                    "fr": ["date d'approbation", "approuvé le", "date d'application"],
                },
                "fallback": "date",
                "pattern": r"(?=.*\d)[\w .,/-]{6,22}",
            },
        },
    },
}


def load_schema(path: Path | None = None) -> dict[str, Any]:
    """Load an extraction schema from ``path`` or return a copy of the default."""

    if path is None:
        return copy.deepcopy(DEFAULT_SCHEMA)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SchemaError(f"Could not load schema {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise SchemaError("Schema root must be a JSON object")
    return data
