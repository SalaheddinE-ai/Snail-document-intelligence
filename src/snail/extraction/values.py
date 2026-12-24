"""Turn the text found in a document into a checked value.

The quote kept as evidence is always the text of the document. The value may be
written differently (``14/03/2026`` becomes ``2026-03-14``), and it is only
proposed when it satisfies the property of the JSON Schema.
"""

from __future__ import annotations

import datetime
import unicodedata
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from time import monotonic
from typing import Any

import regex
from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import SchemaError as JsonSchemaError
from jsonschema.exceptions import ValidationError
from jsonschema.validators import extend

from snail.errors import SchemaError

RULE_SECONDS = 2.0
"""Longest time one rule may spend searching one document."""

_MONTHS = {
    name: number
    for number, names in enumerate(
        (
            "january jan janvier janv", "february feb fevrier fevr", "march mar mars",
            "april apr avril avr", "may mai", "june jun juin", "july jul juillet juil",
            "august aug aout", "september sep sept septembre", "october oct octobre",
            "november nov novembre", "december dec decembre",
        ),
        start=1,
    )
    for name in names.split()
}
_NUMERIC_DATE = regex.compile(r"(\d{1,2})([/.-])(\d{1,2})\2(\d{4}|\d{2})")
_DAY_FIRST = regex.compile(r"(\d{1,2})(?:st|nd|rd|th|er)?[ -]([a-z]+)\.?,?[ -](\d{4})")
_MONTH_FIRST = regex.compile(r"([a-z]+)\.? (\d{1,2})(?:st|nd|rd|th)?,? (\d{4})")
_MONTH_ONLY = regex.compile(r"([a-z]+)\.?,? \d{4}")
_NUMERIC_IN_TEXT = regex.compile(r"(?<![\d/.-])(\d{1,2})([/-])(\d{1,2})\2(?:\d{4}|\d{2})(?![\d/-])")
_NUMBER = regex.compile(r"[-+]?\d+(?:([.,])(\d+))?")


def fold(text: str) -> str:
    """Lower-case ``text`` without accents, keeping one character per character."""

    return "".join(unicodedata.normalize("NFKD", char)[0].lower()[0] for char in text)


class RuleClock:
    """Time left to one rule, so that no pattern can block a run."""

    def __init__(self, seconds: float = RULE_SECONDS) -> None:
        self._end = monotonic() + seconds

    def left(self) -> float:
        left = self._end - monotonic()
        if left <= 0:
            raise TimeoutError("the rule used all its time")
        return left


@dataclass(frozen=True, slots=True)
class Reading:
    """A value and, when it cannot be trusted, the reason."""

    value: Any
    problem: str | None = None
    detail: str | None = None
    candidates: tuple[Any, ...] = ()


def _date(year: int, month: int, day: int) -> str | None:
    try:
        return datetime.date(year, month, day).isoformat()
    except ValueError:
        return None


def _year(text: str) -> int:
    """``24`` is 2024 and ``65`` is 1965: a document is not written years ahead."""

    year = int(text)
    if len(text) == 4:
        return year
    return 2000 + year if 2000 + year <= datetime.date.today().year + 1 else 1900 + year


def month_comes_first(texts: Iterable[str]) -> bool:
    """Whether the other dates of a document show that it writes the month first.

    Two different dates such as ``9/30/09`` are needed, and none like ``30/9/09``.
    """

    month_first: set[str] = set()
    for text in texts:
        for match in _NUMERIC_IN_TEXT.finditer(text):
            first, second = int(match[1]), int(match[3])
            if first > 12 >= second:
                return False
            if second > 12 >= first:
                month_first.add(match[0])
    return len(month_first) >= 2


def read_date(raw: str, *, day_first: bool = False, month_first: bool = False) -> Reading:
    """Read a date. Both days are kept when ``03/04/2026`` has two meanings."""

    text = " ".join(fold(raw).split())
    found: str | None = None
    if regex.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        found = _date(int(text[:4]), int(text[5:7]), int(text[8:]))
    elif match := _NUMERIC_DATE.fullmatch(text):
        first, second, year = int(match[1]), int(match[3]), _year(match[4])
        by_day, by_month = _date(year, second, first), _date(year, first, second)
        known = day_first or month_first
        if by_day and by_month and by_day != by_month and not known:
            return Reading(
                raw, "ambiguous", "day and month cannot be told apart", (by_day, by_month)
            )
        if month_first and not day_first:
            found = by_month
        else:
            found = by_day or (None if day_first else by_month)
    elif (match := _DAY_FIRST.fullmatch(text)) and match[2] in _MONTHS:
        found = _date(int(match[3]), _MONTHS[match[2]], int(match[1]))
    elif (match := _MONTH_FIRST.fullmatch(text)) and match[1] in _MONTHS:
        found = _date(int(match[3]), _MONTHS[match[1]], int(match[2]))
    elif (match := _MONTH_ONLY.fullmatch(text)) and match[1] in _MONTHS:
        return Reading(raw, "schema_violation", f"{raw!r} has no day")
    if found is None:
        return Reading(raw, "schema_violation", f"{raw!r} is not a date")
    return Reading(found)


def _read_number(raw: str, kind: str) -> Reading:
    match = _NUMBER.fullmatch(raw.strip())
    if match is None:
        return Reading(raw, "schema_violation", f"{raw!r} is not of type {kind!r}")
    if match[1] == "," and len(match[2]) == 3:
        text = raw.strip()
        return Reading(
            raw, "ambiguous", "the comma may separate thousands or decimals",
            (int(text.replace(",", "")), float(text.replace(",", "."))),
        )
    number = float(raw.strip().replace(",", "."))
    return Reading(int(number) if number.is_integer() and not match[1] else number)


def _bounded_pattern(
    validator: Any, pattern: str, instance: Any, schema: Mapping[str, Any]
) -> Iterator[ValidationError]:
    if isinstance(instance, str) and not regex.search(pattern, instance, timeout=RULE_SECONDS):
        yield ValidationError(f"{instance!r} does not match {pattern!r}")


_formats = FormatChecker(formats=["date"])
_Validator = extend(Draft202012Validator, {"pattern": _bounded_pattern})  # type: ignore[no-untyped-call]


@dataclass(frozen=True)
class ValueReader:
    """Read and validate the values of one schema property."""

    spec: Mapping[str, Any]

    def __post_init__(self) -> None:
        try:
            Draft202012Validator.check_schema(self.spec)
        except JsonSchemaError as exc:
            raise SchemaError(f"Invalid JSON Schema property: {exc.message}") from exc

    def read(self, raw: str, *, day_first: bool = False, month_first: bool = False) -> Reading:
        kind = self.spec.get("type")
        if kind in ("number", "integer"):
            reading = _read_number(raw, kind)
        elif self.spec.get("format") == "date":
            reading = read_date(raw, day_first=day_first, month_first=month_first)
        else:
            reading = Reading(raw)
        if reading.problem:
            return reading
        error = next(
            _Validator(self.spec, format_checker=_formats).iter_errors(reading.value), None
        )
        if error is not None:
            return Reading(reading.value, "schema_violation", error.message)
        return reading
