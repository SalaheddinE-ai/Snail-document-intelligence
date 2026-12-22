"""Pipeline runner tests."""

from __future__ import annotations

from dataclasses import dataclass

from snail.domain.models import Document
from snail.pipeline import PipelineContext, PipelineRunner


def make_document() -> Document:
    return Document(
        source_uri="fixture://spec.pdf",
        filename="spec.pdf",
        media_type="application/pdf",
        sha256="b" * 64,
        page_count=0,
    )


@dataclass
class AppendStage:
    name: str
    value: str

    def run(self, context: PipelineContext) -> PipelineContext:
        order = context.metadata.setdefault("order", [])
        order.append(self.value)
        return context


@dataclass
class FailingStage:
    name: str

    def run(self, context: PipelineContext) -> PipelineContext:
        raise RuntimeError("parser exploded")


def test_runner_executes_stages_in_order() -> None:
    context = PipelineContext(document=make_document())
    runner = PipelineRunner([AppendStage("first", "a"), AppendStage("second", "b")])

    result, run = runner.run(context)

    assert result.metadata["order"] == ["a", "b"]
    assert run.status == "succeeded"
    assert [stage.name for stage in run.stages] == ["first", "second"]
    assert all(stage.status == "succeeded" for stage in run.stages)
    assert all(stage.duration_ms >= 0 for stage in run.stages)


def test_runner_stops_at_first_failure_and_records_it() -> None:
    context = PipelineContext(document=make_document())
    runner = PipelineRunner(
        [
            AppendStage("first", "a"),
            FailingStage("boom"),
            AppendStage("never", "c"),
        ]
    )

    result, run = runner.run(context)

    assert result.metadata["order"] == ["a"]
    assert run.status == "failed"
    assert [stage.status for stage in run.stages] == ["succeeded", "failed"]
    assert run.stages[-1].error == "RuntimeError: parser exploded"
    assert run.finished_at >= run.started_at
