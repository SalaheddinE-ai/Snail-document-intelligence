# ADR-0003: Pluggable adapters and benchmarked parser defaults

- **Status:** Accepted
- **Date:** 2026-12-22

## Context

Technical documents vary widely: clean digital PDFs, scans, multi-column
reports, tables, diagrams, and forms. No single parsing library is best across
all of them, and their licenses, runtime requirements, and output quality
differ. Picking one engine before a corpus exists would lock the project to
unverified assumptions.

## Decision

1. Put parser, extractor, and model-provider dependencies behind protocols
   (`DocumentParser`, `FieldExtractor`, future VLM/embedding protocols).
2. Choose default engines through measured benchmarks on a versioned golden
   corpus, not popularity alone.
3. Require a license review before adding a dependency. Avoid AGPL or other
   copyleft dependencies in the MIT-licensed core unless explicitly accepted
   with a documented licensing change or isolation strategy.
4. Keep engine-specific outputs under `Block.metadata` and record the engine
   identifier/version in provenance.

## Consequences

- Adding a new engine is localized to one adapter plus tests and benchmark
  results.
- The project carries a small abstraction cost and must maintain golden-corpus
  fixtures.
- Defaults can differ by document class (for example digital text vs. scan).
- Benchmark evidence, not anecdote, drives dependency additions.
