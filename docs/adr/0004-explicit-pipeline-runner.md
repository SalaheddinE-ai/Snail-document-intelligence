# ADR-0004: Explicit pipeline runner before an orchestrator

- **Status:** Accepted
- **Date:** 2026-12-22

## Context

Snail's pipeline is currently a linear sequence of stages: ingest, parse,
layout, extract, enrich, review policy, export. Future extraction may add
bounded retries or branching, but no such workflow exists yet. Introducing a
workflow engine now would add dependencies, configuration, and failure modes
before we know what the stages need.

## Decision

Implement a small explicit stage protocol (`Stage`) and sequential runner
(`PipelineRunner`) that:

- passes a typed `PipelineContext` between stages;
- records per-stage status, duration, and sanitized failure in a `PipelineRun`;
- stops at the first failed stage and returns a failed run instead of hiding it.

Revisit orchestration when we have a concrete need such as durable multi-hour
jobs, parallel fan-out, scheduled retries, or human-in-the-loop waits spanning
process restarts.

## Consequences

- Easy to test locally and understand end to end.
- No background worker or broker is required for the first vertical slice.
- Adding retries must be designed carefully to preserve cost/latency bounds.
- Transitioning to an orchestrator later will be contained in the runner and
  stage boundaries rather than spread across the codebase.
