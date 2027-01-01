"""Deterministic field extractor driven by ``x-snail-extract`` rules.

Two strategies: ``label`` looks for a value next to its label, in a line or in
a title block; ``regex`` applies one pattern to every line. Both follow values
that go on over several lines, check them against the JSON Schema property, and
send anything uncertain to review with a reason.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import regex

from snail.domain.models import Document, EvidenceSpan, ExtractedField
from snail.errors import SchemaError
from snail.extraction import cover
from snail.extraction.reading import (
    Found,
    Label,
    PageReader,
    Piece,
    compile_labels,
    page_readers,
    trimmed,
)
from snail.extraction.values import (
    RULE_SECONDS,
    Reading,
    RuleClock,
    ValueReader,
    month_comes_first,
)
from snail.verification.evidence import join_lines, verify_evidence

MIN_CONFIDENCE = 0.75
FRONT_PAGES = 5
"""A document says what it is on its first pages; later ones quote other documents."""
_GLUED_WORDS = regex.compile(r"[^\W\d_]{18,}")
_FLAGS: dict[str, int] = {
    "i": regex.IGNORECASE,
    "m": regex.MULTILINE,
    "s": regex.DOTALL,
}


_NO_LABEL = "printed without a label"
_FAR = f"only found after page {FRONT_PAGES}"
_FALLBACKS = {"heading": cover.titles, "code": cover.codes, "date": cover.dates}


@dataclass(frozen=True)
class _Rule:
    name: str
    strategy: str
    pattern: Any  # compiled ``regex`` pattern, or None for a label without one
    labels: tuple[Label, ...]
    required: bool
    values: ValueReader
    weak_labels: tuple[Label, ...] = ()
    fallback: str | None = None


@dataclass(frozen=True, slots=True)
class _Candidate:
    found: Found
    reading: Reading


def _compile_pattern(name: str, extract: Mapping[str, Any]) -> Any:
    flags_raw = extract.get("flags", "")
    if not isinstance(flags_raw, str):
        raise SchemaError(f"flags for property {name!r} must be a string")
    flags = 0
    for flag in flags_raw:
        if flag not in _FLAGS:
            raise SchemaError(f"Unsupported regex flag {flag!r} for property {name!r}")
        flags |= _FLAGS[flag]
    if "pattern" not in extract and extract.get("strategy") == "label":
        return None
    pattern = extract.get("pattern")
    if not isinstance(pattern, str) or not pattern:
        raise SchemaError(f"Property {name!r} must define a non-empty pattern")
    try:
        return regex.compile(pattern, flags)
    except regex.error as exc:
        raise SchemaError(f"Invalid regex for property {name!r}: {exc}") from exc


def _compile_label_rule(
    name: str, extract: Mapping[str, Any], key: str = "labels"
) -> tuple[Label, ...]:
    labels = extract.get(key)
    if isinstance(labels, list):
        labels = {"": labels}
    if not isinstance(labels, Mapping) or not labels:
        raise SchemaError(f"Property {name!r} must define its labels")
    for names in labels.values():
        if not isinstance(names, list) or not names:
            raise SchemaError(f"Labels of {name!r} must be non-empty lists of texts")
        if not all(isinstance(text, str) and text.strip(" .") for text in names):
            raise SchemaError(f"Labels of {name!r} must be non-empty texts")
    return tuple(compile_labels(name, labels))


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
                raise SchemaError(f"Required property {name!r} has no x-snail-extract rule")
            continue
        if not isinstance(extract, Mapping):
            raise SchemaError(f"x-snail-extract for {name!r} must be an object")
        strategy = extract.get("strategy", "regex")
        if strategy not in ("regex", "label"):
            raise SchemaError(
                f"Unsupported extraction strategy {strategy!r} for property {name!r}"
            )
        if extract.get("fallback") not in (None, *_FALLBACKS):
            raise SchemaError(f"Unknown fallback for property {name!r}")
        rules.append(
            _Rule(
                name=name,
                strategy=strategy,
                pattern=_compile_pattern(name, extract),
                labels=_compile_label_rule(name, extract) if strategy == "label" else (),
                required=name in required,
                values=ValueReader(spec),
                weak_labels=(
                    _compile_label_rule(name, extract, "weak_labels")
                    if "weak_labels" in extract
                    else ()
                ),
                fallback=extract.get("fallback"),
            )
        )
    if not rules:
        raise SchemaError("Schema defines no extractable properties")
    return rules


def _value_group(match: Any) -> int | str:
    if "value" in match.re.groupindex:
        return "value"
    return 1 if match.re.groups >= 1 else 0


def _split_over_lines(reader: PageReader, piece: Piece, end: int) -> tuple[Piece, ...]:
    """Cut a value found in joined lines back into one piece per line."""

    pieces = [piece]
    joined = piece.block.text
    for line in reader.continuation(piece.block)[0]:
        offset = len(join_lines([joined, line.text])) - len(line.text)
        tail = trimmed(line, 0, max(0, min(len(line.text), end - offset)))
        if tail is not None:
            pieces.append(tail)
        joined = join_lines([joined, line.text])
    return tuple(pieces)


def _by_regex(
    rule: _Rule, readers: list[PageReader], clock: RuleClock
) -> list[tuple[_Candidate, bool]]:
    """Return candidates, and whether the end of each may be missing."""

    found: list[tuple[_Candidate, bool]] = []
    for reader in readers:
        for block in reader.blocks:
            for match in rule.pattern.finditer(block.text, timeout=clock.left()):
                group = _value_group(match)
                if match.group(group) is None:
                    continue
                piece = trimmed(block, *match.span(group))
                if piece is None:
                    continue
                pieces: tuple[Piece, ...] = (piece,)
                cut = False
                if piece.end == len(block.text.rstrip()):
                    lines, certain = reader.continuation(block)
                    if lines or not certain:
                        joined = join_lines([block.text, *(line.text for line in lines)])
                        joined = joined if certain else joined + " x"
                        longer = rule.pattern.match(
                            joined, match.start(), timeout=clock.left()
                        )
                        if longer is not None and longer.end(group) > len(block.text):
                            cut = not certain
                            if certain:
                                pieces = _split_over_lines(reader, piece, longer.end(group))
                value = Found(pieces, "line")
                found.append((_Candidate(value, rule.values.read(value.text)), cut))
    return found


def _language(rules: list[_Rule], readers: list[PageReader]) -> str:
    """Language of most labels, counting only wordings of a single language."""

    languages: dict[str, set[str]] = {}
    for rule in rules:
        for label in rule.labels:
            languages.setdefault(label.pattern.pattern, set()).add(label.language)
    seen: Counter[str] = Counter()
    for rule in rules:
        for reader in readers:
            for _, label in reader.after_labels(rule.labels, one_line=False, accepts=None):
                if len(languages[label.pattern.pattern]) == 1:
                    seen[label.language] += 1
    return seen.most_common(1)[0][0] if seen else ""


def _one_line(rule: _Rule) -> bool:
    spec = rule.values.spec
    return (
        rule.pattern is not None
        or "format" in spec
        or spec.get("type") in ("number", "integer")
    )


def _in_order(candidates: list[_Candidate]) -> list[_Candidate]:
    """Put the latest revision of a history first: B after A, 2.0 after 1.0."""

    def key(candidate: _Candidate) -> tuple[int, ...]:
        text = str(candidate.reading.value)
        return tuple(int(part) for part in regex.findall(r"\d+", text)) or tuple(map(ord, text))

    return sorted(candidates, key=key, reverse=True)


@dataclass(frozen=True, slots=True)
class _Habits:
    """How a document writes its dates."""

    day_first: bool = False
    month_first: bool = False


def _habits(language: str, readers: list[PageReader]) -> _Habits:
    if language == "fr":
        return _Habits(day_first=True)
    texts = (block.text for reader in readers for block in reader.blocks)
    return _Habits(month_first=month_comes_first(texts))


def _read(rule: _Rule, text: str, habits: _Habits) -> Reading:
    return rule.values.read(text, day_first=habits.day_first, month_first=habits.month_first)


def _suggest(rule: _Rule, readers: list[PageReader], habits: _Habits) -> list[_Candidate]:
    """Values without a label, best first; complete ones before the others."""

    if rule.fallback is None:
        return []
    found = [
        _Candidate(item, _read(rule, item.text, habits))
        for item in _FALLBACKS[rule.fallback](readers)
    ]
    return sorted(found, key=lambda item: item.reading.problem == "schema_violation")


def _by_label(
    rule: _Rule,
    labels: tuple[Label, ...],
    readers: list[PageReader],
    clock: RuleClock,
    habits: _Habits,
) -> tuple[list[_Candidate], str | None]:
    """Return the candidates of the most reliable place, and a doubt if any."""

    one_line = _one_line(rule)

    def fits(text: str) -> bool:
        return bool(rule.pattern.fullmatch(text, timeout=clock.left()))

    accepts = fits if rule.pattern is not None else None
    good: dict[str, list[_Candidate]] = {}
    refused: list[_Candidate] = []
    for reader in readers:
        for found, _ in reader.after_labels(labels, one_line=one_line, accepts=accepts):
            clock.left()
            if found.place == "sentence" and not one_line:
                continue
            if accepts is not None and not accepts(found.text):
                detail = f"{found.text!r} does not look like {rule.name!r}"
                reading = Reading(found.text, "schema_violation", detail)
            else:
                reading = _read(rule, found.text, habits)
            candidate = _Candidate(found, reading)
            if reading.problem == "schema_violation":
                near = found.pieces[0].block.page_number <= FRONT_PAGES
                if near and found.place in ("line", "right"):
                    refused.append(candidate)
                continue
            place = found.place if found.place in ("history", "signature", "sentence") else "block"
            good.setdefault(place, []).append(candidate)
    if "block" in good:
        first = min(item.found.pieces[0].block.page_number for item in good["block"])
        return good["block"], None if first <= FRONT_PAGES else _FAR
    for place, doubt in (
        ("history", "only found in a table with several rows"),
        ("signature", "date of a signature"),
        ("sentence", "only quoted inside a sentence"),
    ):
        if place in good:
            found_there = good[place]
            return _in_order(found_there) if place == "history" else found_there, doubt
    return refused, None


def _running(
    rule: _Rule, readers: list[PageReader], labels: list[Label], habits: _Habits
) -> list[_Candidate]:
    """Values of a line such as ``PRC-0005 Rev. I`` repeated on the pages."""

    found: list[_Candidate] = []
    for label, code, value in cover.running_codes(readers, labels):
        chosen = value if label.field == rule.name else code if rule.fallback == "code" else None
        if chosen is not None:
            found.append(_Candidate(chosen, _read(rule, chosen.text, habits)))
    return [item for item in found if item.reading.problem is None]


def _evidence(candidates: list[_Candidate]) -> list[EvidenceSpan]:
    spans: list[EvidenceSpan] = []
    seen: set[tuple[tuple[str, int, int], ...]] = set()
    for candidate in candidates:
        pieces = candidate.found.pieces
        key = tuple((piece.block.id, piece.start, piece.end) for piece in pieces)
        if key in seen:
            continue
        seen.add(key)
        spans.extend(
            EvidenceSpan(
                block_id=piece.block.id,
                page_number=piece.block.page_number,
                start_char=piece.start,
                end_char=piece.end,
                quote=piece.text,
                part=part,
            )
            for part, piece in enumerate(pieces)
        )
    return spans


def _loses_spaces(document: Document) -> bool:
    """Whether OCR glued words together, as some models do in Latin scripts."""

    return any(
        block.confidence is not None and _GLUED_WORDS.search(block.text)
        for page in document.pages
        for block in page.blocks
    )


@dataclass(frozen=True)
class RegexRulesExtractor:
    """Extract fields using deterministic rules and evidence spans."""

    name: str = "rules"
    rule_seconds: float = RULE_SECONDS

    def extract(self, document: Document, schema: dict[str, Any]) -> list[ExtractedField]:
        rules = _compile_rules(schema)
        readers = page_readers(document, [label for rule in rules for label in rule.labels])
        habits = _habits(_language(rules, readers), readers)
        labels = [label for rule in rules for label in rule.labels]
        fields = (self._field(document, rule, readers, labels, habits) for rule in rules)
        return [field for field in fields if field is not None]

    def read_line(
        self, document: Document, schema: dict[str, Any], name: str, block_id: str
    ) -> tuple[Reading, list[EvidenceSpan], str]:
        """Read field ``name`` in the line that a person pointed at.

        Returns the reading, its evidence and the text of the document. The line
        may hold the label and the value, the value alone, or only the label.
        """

        rules = _compile_rules(schema)
        rule = next((rule for rule in rules if rule.name == name), None)
        if rule is None:
            raise SchemaError(f"The schema has no rule for {name!r}")
        readers = page_readers(document, [label for rule in rules for label in rule.labels])
        clock = RuleClock(self.rule_seconds)
        pattern = rule.pattern if rule.strategy == "label" else None
        for reader in readers:
            block = next((block for block in reader.blocks if block.id == block_id), None)
            if block is None:
                continue
            found = reader.pointed(
                block,
                one_line=_one_line(rule),
                accepts=pattern
                and (lambda text: bool(pattern.fullmatch(text, timeout=clock.left()))),
            )
            if found is None:
                reading = Reading(
                    block.text, "schema_violation", f"{block.text!r} does not look like {name!r}"
                )
                return reading, [], block.text
            reading = _read(rule, found.text, _habits(_language(rules, readers), readers))
            return reading, _evidence([_Candidate(found, reading)]), found.text
        raise SchemaError(f"The document has no line {block_id!r}")

    def _labelled(
        self,
        rule: _Rule,
        readers: list[PageReader],
        labels: list[Label],
        clock: RuleClock,
        habits: _Habits,
    ) -> tuple[list[_Candidate], str | None]:
        """Look next to the labels, then for what is printed without one."""

        candidates, doubt = _by_label(rule, rule.labels, readers, clock, habits)
        if candidates and doubt is None and candidates[0].reading.problem != "schema_violation":
            return candidates, None
        if running := _running(rule, readers, labels, habits):
            return running, None
        if not candidates and rule.weak_labels:
            approved, _ = _by_label(rule, rule.weak_labels, readers, clock, habits)
            if approved and approved[0].reading.problem != "schema_violation":
                return approved, "only an approval or effective date is printed"
        weak = doubt in ("date of a signature", "only quoted inside a sentence", _FAR)
        suggested = _suggest(rule, readers, habits) if weak or not candidates else []
        return (suggested, _NO_LABEL) if suggested else (candidates, doubt)

    def _field(
        self,
        document: Document,
        rule: _Rule,
        readers: list[PageReader],
        labels: list[Label],
        habits: _Habits,
    ) -> ExtractedField | None:
        extractor = f"{self.name}:{rule.strategy}"
        clock = RuleClock(self.rule_seconds)
        metadata: dict[str, Any] = {"strategy": rule.strategy}
        cut = False
        doubt: str | None = None
        choices: list[Any] = []
        try:
            if rule.strategy == "label":
                candidates, doubt = self._labelled(rule, readers, labels, clock, habits)
                if doubt == _NO_LABEL:
                    choices = [item.reading.value for item in candidates]
                    candidates = candidates[:1]
                cut = any(item.found.cut for item in candidates)
            else:
                pairs = _by_regex(rule, readers, clock)
                candidates, cut = [pair[0] for pair in pairs], any(pair[1] for pair in pairs)
        except TimeoutError:
            return ExtractedField(
                name=rule.name,
                status="needs_review",
                extractor=extractor,
                metadata={
                    **metadata,
                    "reason": "rule_timeout",
                    "detail": f"the rule was stopped after {self.rule_seconds:g} s",
                },
            )

        unread = document.metadata.get("unread_pages") or []
        if not candidates:
            if not rule.required and not unread:
                return None
            reason: dict[str, Any] = {"reason": "missing_evidence"}
            if unread:
                reason = {
                    "reason": "unread_content",
                    "detail": f"pictures were not read on page(s) {unread}",
                }
            return ExtractedField(
                name=rule.name,
                status="needs_review",
                extractor=extractor,
                metadata={**metadata, **reason},
            )

        values: dict[str, Any] = {}
        for candidate in candidates:
            reading = candidate.reading
            values.setdefault(json.dumps(reading.value, sort_keys=True), reading.value)
        first = candidates[0]
        spans = _evidence(candidates)
        metadata["occurrences"] = sum(span.part == 0 for span in spans)
        if first.found.text != first.reading.value:
            metadata["raw_value"] = first.found.text
        confidences = [
            piece.block.confidence
            for candidate in candidates
            for piece in candidate.found.pieces
            if piece.block.confidence is not None
        ]
        confidence = min(confidences) if confidences else None
        problem = next(
            (item.reading for item in candidates if item.reading.problem is not None), None
        )
        problem_free = [
            item for item in choices if rule.values.read(str(item)).problem is None
        ]
        if len(values) > 1:
            metadata |= {
                "conflict": True,
                "reason": "conflict",
                "candidates": list(values.values()),
            }
        elif problem is not None:
            metadata |= {"reason": problem.problem, "detail": problem.detail}
            if problem.candidates:
                metadata["candidates"] = list(problem.candidates)
        elif cut:
            metadata |= {
                "reason": "possibly_truncated",
                "detail": "the text goes on under the value",
            }
        elif doubt is not None:
            metadata |= {"reason": "ambiguous", "detail": doubt}
            if len(problem_free) > 1:
                metadata["candidates"] = problem_free
        elif any(
            piece.block.metadata.get("generated")
            for candidate in candidates
            for piece in candidate.found.pieces
        ):
            metadata |= {
                "reason": "low_confidence",
                "detail": "a vision model wrote this text: compare it with the page",
            }
        elif confidence is not None and confidence < MIN_CONFIDENCE:
            metadata |= {
                "reason": "low_confidence",
                "detail": f"the characters were read with confidence {confidence:.2f}",
            }
        elif (
            confidence is not None
            and isinstance(first.reading.value, str)
            and regex.search(r"[^\W\d_]{8,}", first.reading.value)
            and _loses_spaces(document)
        ):
            metadata |= {"reason": "low_confidence", "detail": "OCR lost spaces between words"}

        field = ExtractedField(
            name=rule.name,
            value=first.reading.value,
            confidence=confidence,
            status="needs_review" if "reason" in metadata else "proposed",
            evidence=spans,
            extractor=extractor,
            metadata=metadata,
        )
        issues = verify_evidence(document, field)
        if issues:
            return field.model_copy(
                update={
                    "status": "needs_review",
                    "metadata": {
                        "reason": "missing_evidence",
                        **field.metadata,
                        "verification_errors": issues,
                    },
                }
            )
        return field
