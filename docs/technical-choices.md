# Technical choices

This document records the current technical direction, why it was chosen, and
the signals that would make us revisit it. Architectural decisions with lasting
consequences also have entries in [`adr/`](adr/).

## Summary

| Area | Current choice | Rationale | Revisit when |
|:--|:--|:--|:--|
| Language | Python 3.11+ | Strongest ecosystem for PDF/OCR/layout, embeddings, VLM clients, and evaluation; matches the team's existing stack | A measured bottleneck needs another runtime for a specific adapter |
| Packaging | `pyproject.toml`, `src/` layout, setuptools | Standard, editable installs, easy CI; no build magic | Packaging needs exceed setuptools or a different backend is preferred |
| Contracts | Pydantic v2 | Runtime validation, JSON Schema, strict models, familiar API | Never for core contracts; avoid parallel schema definitions |
| Pipeline | Explicit typed stages + sequential runner (no external orchestrator yet) | Simple to test and reason about; no broker/database dependency before branching/retries exist | Durable execution, parallel fan-out, or complex retries are required |
| API | FastAPI + Uvicorn | Typed schemas, OpenAPI, async support | Never for HTTP; framework isolation stays behind the API layer |
| CLI | Typer | Small, typed Python CLI; good help output | CLI grows enough to need a separate package |
| Storage | Local content-addressed blobs + SQLite/SQLAlchemy 2.0 | Local-first, single-file metadata, transactional, easy backup | Concurrent teams, large corpora, or remote workers require PostgreSQL/object storage |
| Review UI | Planned: API-first, likely Streamlit for the first internal version | Fast iteration for internal human-in-the-loop workflows; team experience | UX or concurrency needs justify a dedicated frontend |
| Parsing | Pluggable adapters; benchmark digital/layout/OCR/VLM engines before fixing defaults | No single engine wins on every document class; evidence quality must be measured | Benchmark shows a clear default per document class |
| VLM calls | Provider-agnostic adapter; local runtime first (e.g. Ollama), OpenAI-compatible HTTP optional | Keeps sensitive documents local; avoids lock-in; explicit network use | A provider adds clear quality value under an accepted data policy |
| Embeddings | Provider-agnostic adapter; start with SQLite FTS5 + pluggable vector index | Lexical baseline is cheap and strong for identifiers; vector store is swappable | Retrieval benchmark shows a persistent index is needed |
| Exports | JSON / JSONL initially, schema-validated | Machine-readable, preserves evidence and statuses; easy to test | Reviewers need Markdown/CSV/PDF outputs |
| Logging | Structured application logs + persisted `PipelineRun` records | Local debugging with auditability; no telemetry by default | Multi-service deployment needs OpenTelemetry |
| Testing | pytest + synthetic/licensed fixtures + golden-corpus harness | Reproducible, safe to run in public CI; no confidential docs in Git | Dedicated benchmark infrastructure is required |

## Parsing engines

The parser boundary is defined (`DocumentParser`), but no engine is a committed
dependency yet. Candidate classes:

- **Digital PDFs:** a text/geometry extractor such as `pypdfium2` or `pdfplumber`
  for fast text, coordinates, and page rendering.
- **Layout-heavy documents:** a layout/document-conversion engine such as
  Docling for reading order, tables, and figures.
- **Scans and images:** an OCR engine such as PaddleOCR (or an equivalent
  CPU-friendly option) with explicit confidence and language metadata.
- **Hard pages:** a VLM page parser behind the same adapter contract, with
  measured cost/latency and human review for uncertain output.

Selection criteria: evidence quality on the golden corpus, table/layout
fidelity, confidence calibration, runtime on CPU/GPU, packaging size, Windows
support for local contributors, and **license compatibility with MIT**.

**License audit is a gate for adding any parser dependency.** Some popular PDF
libraries are AGPL, which conflicts with distributing an MIT-licensed core
unless the project deliberately changes its licensing or isolates the dependency
in an accepted way. Do not add a parser without confirming its license and
recording the decision in the PR.

## Why not X yet?

- **LangGraph / Temporal / Celery:** useful once we have branching repair loops,
  durable long-running jobs, or parallel workers. Today the runner is a few
  lines, fully typed, and tested. Adding orchestration first would add failure
  modes before the pipeline exists (ADR-0004).
- **PostgreSQL / vector database:** SQLite and local files are sufficient for a
  single-user/single-team local workflow. The storage interfaces keep a later
  migration possible.
- **LiteLLM or a full agent framework:** provider abstraction is defined by our
  own protocol. Add a client library only when it removes real maintenance
  without hiding request/response metadata needed for provenance and cost.
- **Streamlit immediately:** the first deliverable is a tested parsing and
  extraction path. The UI should sit on top of stable API contracts.
- **Heavy semantic features at the start:** chunking and retrieval are valuable
  only after parsing and grounded extraction preserve reliable block/evidence
  links.

## Configuration and secrets

- All settings use the `SNAIL_` prefix and are read via `pydantic-settings`.
- `.env` is supported for local development and ignored by Git; `.env.example`
  documents only non-secret defaults.
- Provider keys must come from environment variables or a secret manager, never
  from committed files, database rows, or exported artifacts.
- External network calls are opt-in and must be visible in configuration and
  pipeline metadata.

## Decision log

- [ADR-0001: Modular monolith, local-first](adr/0001-modular-monolith-local-first.md)
- [ADR-0002: Evidence-first domain contracts](adr/0002-evidence-first-contracts.md)
- [ADR-0003: Pluggable adapters and benchmarked parser defaults](adr/0003-pluggable-adapters.md)
- [ADR-0004: Explicit pipeline runner before an orchestrator](adr/0004-explicit-pipeline-runner.md)
- [ADR-0005: Human-in-the-loop review with an audit trail](adr/0005-human-in-the-loop-audit.md)
