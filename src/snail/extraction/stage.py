"""Pipeline stage applying a field extractor to the parsed document."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from snail.extraction.base import FieldExtractor
from snail.pipeline.base import PipelineContext


@dataclass
class ExtractionStage:
    """Run an extractor and attach proposed fields to the pipeline context."""

    extractor: FieldExtractor
    schema: dict[str, Any]
    name: str = "extract"

    def run(self, context: PipelineContext) -> PipelineContext:
        fields = self.extractor.extract(context.document, self.schema)
        return context.model_copy(update={"extracted_fields": fields})
