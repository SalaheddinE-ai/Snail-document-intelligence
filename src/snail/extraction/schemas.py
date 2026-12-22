"""Built-in extraction schemas and schema loading.

Rules are ordinary JSON Schema properties extended with
``x-snail-extract.strategy == "regex"``. The pattern must capture a named group
``value`` (or group 1, or the whole match) so evidence spans can target the
exact extracted value inside its block.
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
                "strategy": "regex",
                "pattern": r"Document ID:\s*(?P<value>[A-Z]{2,5}-\d{4}-\d{3})",
                "flags": "i",
            },
        },
        "title": {
            "type": "string",
            "x-snail-extract": {
                "strategy": "regex",
                "pattern": r"Title:\s*(?P<value>[^\r\n]+)",
                "flags": "i",
            },
        },
        "revision": {
            "type": "string",
            "x-snail-extract": {
                "strategy": "regex",
                "pattern": r"Revision:\s*(?P<value>\d+(?:\.\d+)*)",
                "flags": "i",
            },
        },
        "issue_date": {
            "type": "string",
            "format": "date",
            "x-snail-extract": {
                "strategy": "regex",
                "pattern": r"Issue date:\s*(?P<value>\d{4}-\d{2}-\d{2})",
                "flags": "i",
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
