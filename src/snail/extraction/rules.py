"""Deterministic regex-based field extractor driven by ``x-snail-extract`` rules."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from snail.domain.models import Block, Document, EvidenceSpan, ExtractedField
from snail.errors import SchemaError
from snail.verification.evidence import verify_evidence

_FLAGS: dict[str, int] = {
    "i": re.IGNORECASE,
    "m": re.MULTILINE,
    "s": re.DOTALL,
}


@dataclass(frozen=True)
class _Rule:
    name: str
    pattern: re.Pattern[str]
    required: bool


def _compile_rules(schema: Mapping[str, Any]) -> list[_Rule]:
    properties = schema.get("properties")
    if not isinstance(properties, Mapping):
        raise SchemaError("Schema must define a 'properties' object")
    required_raw = schema.get("required", [])
    if not isinstance(required_raw, list) or not all(
        isinstance(name, str) for name in required_raw
    ):
        raise SchemaError("Schema 'required' must be a list of field names")
    required = set(required_raw)
    for name in required:
        if name not in properties:
            raise SchemaError(f"Required property {name!r} is not defined in properties")

    rules: list[_Rule] = []
    for name, spec in properties.items():
        if not isinstance(name, str) or not isinstance(spec, Mapping):
            raise SchemaError("Each schema property must be a named object")
        extract = spec.get("x-snail-extract")
        if extract is None:
            if name in required:
                raise SchemaError(
                    f"Required property {name!r} has no x-snail-extract rule"
                )
            continue
        if not isinstance(extract, Mapping):
            raise SchemaError(f"x-snail-extract for {name!r} must be an object")
        strategy = extract.get("strategy", "regex")
        if strategy != "regex":
            raise SchemaError(
                f"Unsupported extraction strategy {strategy!r} for property {name!r}"
            )
        pattern = extract.get("pattern")
        if not isinstance(pattern, str) or not pattern:
            raise SchemaError(f"Property {name!r} must define a non-empty pattern")
        flags_raw = extract.get("flags", "")
        if not isinstance(flags_raw, str):
            raise SchemaError(f"flags for property {name!r} must be a string")
        flags = 0
        for flag in flags_raw:
            if flag not in _FLAGS:
                raise SchemaError(
                    f"Unsupported regex flag {flag!r} for property {name!r}"
                )
            flags |= _FLAGS[flag]
        try:
            compiled = re.compile(pattern, flags)
        except re.error as exc:
            raise SchemaError(
                f"Invalid regex for property {name!r}: {exc}"
            ) from exc
        rules.append(_Rule(name=name, pattern=compiled, required=name in required))

    if not rules:
        raise SchemaError("Schema defines no extractable properties")
    return rules


def _ordered_blocks(document: Document) -> list[Block]:
    blocks: list[Block] = []
    for page in sorted(document.pages, key=lambda item: item.number):
        blocks.extend(
            sorted(page.blocks, key=lambda block: block.reading_order)
        )
    return blocks


def _value_group(match: re.Match[str]) -> int | str:
    if "value" in match.re.groupindex:
        return "value"
    if match.re.groups >= 1:
        return 1
    return 0


@dataclass(frozen=True)
class RegexRulesExtractor:
    """Extract fields using deterministic regular expressions and evidence spans."""

    name: str = "rules:regex"

    def extract(
        self,
        document: Document,
        schema: dict[str, Any],
    ) -> list[ExtractedField]:
        rules = _compile_rules(schema)
        blocks = _ordered_blocks(document)
        fields: list[ExtractedField] = []

        for rule in rules:
            matches: list[tuple[str, Block, int, int]] = []
            for block in blocks:
                for match in rule.pattern.finditer(block.text):
                    raw = match.group(_value_group(match))
                    if raw is None:
                        continue
                    stripped = raw.strip()
                    if not stripped:
                        continue
                    start, end = match.span(_value_group(match))
                    leading = len(raw) - len(raw.lstrip())
                    trailing = len(raw) - len(raw.rstrip())
                    start += leading
                    end -= trailing
                    matches.append((block.text[start:end], block, start, end))

            if not matches:
                if rule.required:
                    fields.append(
                        ExtractedField(
                            name=rule.name,
                            value=None,
                            status="needs_review",
                            evidence=[],
                            extractor=self.name,
                            metadata={"strategy": "regex", "reason": "missing_evidence"},
                        )
                    )
                continue

            distinct_values = list(dict.fromkeys(value for value, *_ in matches))
            evidence: list[EvidenceSpan] = []
            seen: set[tuple[str, int, int]] = set()
            for _, block, start, end in matches:
                key = (block.id, start, end)
                if key in seen:
                    continue
                seen.add(key)
                evidence.append(
                    EvidenceSpan(
                        block_id=block.id,
                        page_number=block.page_number,
                        start_char=start,
                        end_char=end,
                        quote=block.text[start:end],
                    )
                )

            metadata: dict[str, Any] = {
                "strategy": "regex",
                "occurrences": len(evidence),
            }
            status: Literal["proposed", "needs_review"]
            if len(distinct_values) == 1:
                value: Any = distinct_values[0]
                status = "proposed"
            else:
                value = matches[0][0]
                status = "needs_review"
                metadata["conflict"] = True
                metadata["candidates"] = distinct_values

            field = ExtractedField(
                name=rule.name,
                value=value,
                status=status,
                evidence=evidence,
                extractor=self.name,
                metadata=metadata,
            )
            issues = verify_evidence(document, field)
            if issues:
                field = field.model_copy(
                    update={
                        "status": "needs_review",
                        "metadata": {
                            **field.metadata,
                            "verification_errors": issues,
                        },
                    }
                )
            fields.append(field)

        return fields
