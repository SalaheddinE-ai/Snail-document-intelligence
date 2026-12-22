"""Sequential, observable execution of pipeline stages."""

from __future__ import annotations

from collections.abc import Sequence
from time import perf_counter

from snail import __version__
from snail.domain.models import PipelineRun, StageRecord, utc_now
from snail.pipeline.base import PipelineContext, Stage


class PipelineRunner:
    """Run stages in order and record timing and failure information.

    The runner stops at the first failing stage and returns a failed
    ``PipelineRun`` instead of raising, so callers can persist partial evidence
    and surface the failure in the UI. Stage exceptions are captured in the
    stage record; programming errors are not hidden from logs.
    """

    def __init__(
        self,
        stages: Sequence[Stage],
        *,
        pipeline_version: str | None = None,
    ) -> None:
        self._stages = list(stages)
        self._pipeline_version = pipeline_version or __version__

    @property
    def stages(self) -> tuple[Stage, ...]:
        """Return the configured stages in execution order."""

        return tuple(self._stages)

    def run(self, context: PipelineContext) -> tuple[PipelineContext, PipelineRun]:
        """Execute all stages until completion or the first failure."""

        started_at = utc_now()
        run = PipelineRun(
            document_id=context.document.id,
            pipeline_version=self._pipeline_version,
            status="succeeded",
            started_at=started_at,
            finished_at=started_at,
        )

        for stage in self._stages:
            stage_started_at = utc_now()
            stage_clock = perf_counter()
            try:
                context = stage.run(context)
            except Exception as exc:
                finished_at = utc_now()
                run.stages.append(
                    StageRecord(
                        name=stage.name,
                        status="failed",
                        started_at=stage_started_at,
                        finished_at=finished_at,
                        duration_ms=(perf_counter() - stage_clock) * 1000,
                        error=f"{type(exc).__name__}: {exc}",
                    )
                )
                run.status = "failed"
                run.finished_at = finished_at
                return context, run

            finished_at = utc_now()
            run.stages.append(
                StageRecord(
                    name=stage.name,
                    status="succeeded",
                    engine=type(stage).__name__,
                    started_at=stage_started_at,
                    finished_at=finished_at,
                    duration_ms=(perf_counter() - stage_clock) * 1000,
                )
            )

        run.finished_at = utc_now()
        return context, run
