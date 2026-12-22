# ADR-0001: Modular monolith, local-first

- **Status:** Accepted
- **Date:** 2026-12-22

## Context

Snail is a new project with unclear production scale. The first need is to
prove a trustworthy pipeline on real documents. Splitting into services early
would add network boundaries, deployment work, and distributed debugging before
the domain contracts are stable. Many target users also handle sensitive
documents and expect local processing by default.

## Decision

Build Snail as a modular monolith in Python with explicit package boundaries
(`domain`, `pipeline`, `parsers`, `layout`, `extraction`, `semantics`, `review`,
`storage`, `api`, `cli`). Default storage and model inference are local.

External providers and distributed infrastructure are added only through
adapters when a measured need appears.

## Consequences

- One process, simple tests, easy local startup.
- Package boundaries must be respected by review to avoid a tangle.
- Scaling is vertical first; future extraction of a module is possible because
  adapters and domain contracts are separated.
- Cloud uploads are explicit opt-ins, not hidden defaults.
