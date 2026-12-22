"""Field-extractor protocol for schema-driven, evidence-grounded extraction.

Extractors receive the canonical parsed document and a target JSON Schema (or
equivalent schema mapping) and must return ``ExtractedField`` values whose
evidence spans point into real blocks. A value without supporting evidence is
allowed only with an explicit low-confidence/unverified status so the review
policy can route it to a human.
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from snail.domain.models import Document, ExtractedField


@runtime_checkable
class FieldExtractor(Protocol):
    """Protocol implemented by extraction backends (rules, VLM, hybrid)."""

    @property
    def name(self) -> str:
        """Stable extractor/provider identifier recorded in provenance."""
        ...

    def extract(
        self,
        document: Document,
        schema: dict[str, Any],
    ) -> list[ExtractedField]:
        """Extract schema fields from ``document`` with evidence when possible."""
        ...
