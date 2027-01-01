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
| Parsing | Per-page parser router: `pypdfium2` for digital text, optional local RapidOCR fallback for scanned pages; benchmark harness compares quality, latency, memory, and licenses on synthetic fixtures | MIT-compatible licenses, offline parsing, explicit per-page fallback and provenance; router is a pluggable contract for VLM/layout adapters | Benchmark on real/multi-platform fixtures or a new engine shows a better default per document class |
| VLM calls | Provider-agnostic adapter; local runtime first (e.g. Ollama), OpenAI-compatible HTTP optional | Keeps sensitive documents local; avoids lock-in; explicit network use | A provider adds clear quality value under an accepted data policy |
| Embeddings | Provider-agnostic adapter; start with SQLite FTS5 + pluggable vector index | Lexical baseline is cheap and strong for identifiers; vector store is swappable | Retrieval benchmark shows a persistent index is needed |
| Exports | JSON / JSONL initially, schema-validated | Machine-readable, preserves evidence and statuses; easy to test | Reviewers need Markdown/CSV/PDF outputs |
| Logging | Structured application logs + persisted `PipelineRun` records | Local debugging with auditability; no telemetry by default | Multi-service deployment needs OpenTelemetry |
| Testing | pytest + synthetic/licensed fixtures + golden-corpus harness | Reproducible, safe to run in public CI; no confidential docs in Git | Dedicated benchmark infrastructure is required |

## Parsing engines

The parser boundary is defined (`DocumentParser`). **M1 wires the digital-text
baseline:** `Pypdfium2Parser` uses `pypdfium2` to read character text and
boxes, groups characters into line segments (splitting on line breaks, baseline
changes, and large horizontal gaps), and normalizes each bounding box to
`[0, 1]` with a top-left origin. Blocks record `engine = "pypdfium2:text"` and
the document metadata records the installed parser version. Remaining engine
classes are candidates:

- **Digital PDFs (implemented, M1):** `pypdfium2` for fast text and
  coordinates; richer layout/table extraction is still needed for complex
  pages.
- **Scans and images (implemented, M2):** local OCR via
  `rapidocr-onnxruntime` (ONNX Runtime + bundled PP-OCR models), rendered from
  PDF pages by `pypdfium2`. It is an optional `ocr` extra because of its heavier
  runtime footprint. Each OCR block carries normalized bbox, confidence,
  engine provenance, and `language = "auto"` (no per-line language detector).
- **Layout-heavy documents (planned):** a layout/document-conversion engine
  such as Docling for reading order, tables, and figures (to be benchmarked).
- **Hard pages (implemented, M2, opt-in):** a vision model behind the same adapter
  contract, over the OpenAI chat format with the standard library only. Latency and
  tokens are recorded per page, and everything it reads goes to human review. No
  model is recommended before one is measured (ADR-0012).

**M2 parser router (implemented):** `ParserRouter` runs engines in order and
checks every page for at least 20 non-whitespace characters (configurable).
Usable pages stay on the primary engine; weak or empty pages are replaced by
the first fallback engine that returns a usable version of the same page
(digital → OCR → any future VLM engine). Fallback documents are parsed once
per source and cached across weak pages. Every attempt and selected engine is
recorded in `Document.metadata["routing"]` and in the `parse` stage record.
Total failure raises `ParserRoutingError`; an empty document is never returned
as success. `allow_empty_pages` exists only as an explicit opt-in for known
blank documents.

Selection criteria: evidence quality on the golden corpus, table/layout
fidelity, confidence calibration, runtime on CPU/GPU, packaging size, Windows
support for local contributors, and **license compatibility with MIT**.

**M2 parser benchmark (implemented, SNL-206):** `snail benchmark` runs the real
pipeline over the synthetic golden corpus in digital and rasterized-scanned
variants and reports field precision/recall/F1, evidence accuracy,
unverified-proposed rate, fallbacks, parse/pipeline latency, peak traced memory,
and engine license metadata. `--digital-only` skips OCR scenarios. Reports are
JSON plus an optional Markdown summary (`--out`, `--markdown`). The recorded
2026-12-22 Windows CPU run is in
[`benchmarks/2026-12-22-m2-parser-benchmark.md`](benchmarks/2026-12-22-m2-parser-benchmark.md):
both digital scenarios scored 40/40 fields, F1 1.000, evidence accuracy 1.000,
and 0 unverified proposed fields; scanned/OCR scenarios scored 39/40 fields
(F1 0.987, evidence accuracy 0.975) with 0 unverified proposed fields and the
router falling back on all 12 pages. OCR parse latency was ~3.2–4.1 s/document
and peak traced memory ~84–86 MB versus <1 MB for digital parsing. These are
relative synthetic-fixture measurements, not real-world accuracy claims.
Defaults remain `pypdfium2` first with `ParserRouter` digital → RapidOCR
fallback; any new engine must be added to this benchmark and the license audit
before becoming a default (ADR-0008).

**License audit is a gate for adding any parser dependency.** Some popular PDF
libraries are AGPL, which conflicts with distributing an MIT-licensed core
unless the project deliberately changes its licensing or isolates the dependency
in an accepted way. Do not add a parser without confirming its license and
recording the decision in the PR.

### M1 dependency license audit

| Dependency | Version used for M1 checks | License metadata | Role |
|:--|:--|:--|:--|
| `pypdfium2` | 5.13.0 | BSD-3-Clause, Apache-2.0 (plus bundled PDFium BSD-3-Clause notices) | Digital PDF text, coordinates, and page rendering for OCR |
| `SQLAlchemy` | 2.0.51 | MIT | SQLite metadata repository (`SELECT`/Core; no ORM magic) |
| `rapidocr-onnxruntime` | 1.2.3 | Apache-2.0 (bundled PP-OCR models Apache-2.0) | Local OCR fallback (`ocr` extra) |
| `onnxruntime` | 1.27.0 | MIT | Inference runtime for OCR |
| `opencv-python` | 4.13.0.92 | Apache-2.0 | Image preprocessing for RapidOCR |
| `Pillow` | 13.0.0 | MIT-CMU (HPND) | Page raster image handling and synthetic scanned fixtures |
| `Shapely` | 2.2.0 | BSD-3-Clause | RapidOCR geometry dependency |
| `pyclipper` | 1.4.0 | MIT | RapidOCR geometry dependency |
| `pydantic` / `pydantic-settings` / `typer` | existing foundation pins | MIT | Core contracts, settings, CLI |

Rejected for the MIT core: PyMuPDF (`fitz`), which is AGPL. If it is ever
needed for private benchmarking, keep it out of runtime dependencies and the
distributed package.

OCR accuracy note: the scanned-page unit test is a single synthetic fixture
smoke test (rasterized demo fields → OCR → evidence-backed extraction), and the
benchmark measures all 10 synthetic golden documents (12 rasterized pages) on
one local platform. Together they validate wiring, evidence, and relative
synthetic quality, not real-world OCR accuracy or multi-language quality; a
multi-platform, real-fixture engine comparison remains open.

## M1 layout and extraction baseline

- **Reading order (`layout.ordering`):** deterministic baseline over block
  bounding boxes. Full-width blocks (`width >= 0.60`) act as anchors/spanners;
  between them, blocks are clustered by horizontal gaps (`>= 0.03`) and emitted
  column-by-column left-to-right when every cluster has at least two blocks,
  otherwise top-to-bottom then left-to-right. Blocks without geometry keep their
  relative order at the end. Ties are stable in input order. This is explicitly
  a baseline, not a general XY-cut engine. Narrower gutters (`>= 0.015`) count when
  every column has at least eight lines.
- **Tables and page breaks (`layout.tables`, `layout.stitching`):** our own geometry
  over the lines that PDFium returns, so no dependency and no license to check. See
  ADR-0012.
- **Rules extraction (`extraction.rules`):** loads properties from a JSON
  Schema where `x-snail-extract.strategy == "regex"`. Each pattern has an
  optional named group `value`; otherwise capturing group 1 or the whole match
  is used. Matches become `ExtractedField` values with `EvidenceSpan` offsets
  into the block text, then pass through the deterministic evidence verifier.
  Missing required fields are abstentions (`value = null`, `status =
  "needs_review"`, `review reason = missing_evidence`); conflicting matches set
  `status = "needs_review"` with all candidates and spans. Non-required
  properties without a rule are ignored. This is the schema-driven contract
  that later rule and VLM extractors must follow.
- **Evidence verifier (`verification.evidence`):** rejects spans whose block is
  missing, whose page does not match, whose offsets are out of range, or whose
  quote differs from the exact source slice; extractor fields with invalid
  spans are demoted to `needs_review` with verification details.
- **Evaluation corpus (`evaluation`):** synthetic golden corpus v0 generated in
  code (no committed binary fixtures), covering field reordering, two-page
  documents, two-column layouts, distractors, lowercase labels, headers/footers,
  and fields on page two. `snail evaluate` reports field precision/recall/F1,
  evidence accuracy, and unverified-proposed rate on the real pipeline.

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
- [ADR-0006: M1 baseline — PDFium text, rule extraction, and local storage](adr/0006-m1-baseline.md)
- [ADR-0007: M2 per-page parser routing and local OCR fallback](adr/0007-m2-parser-router-ocr.md)
- [ADR-0008: M2 parser benchmark and default choices](adr/0008-m2-parser-benchmark.md)
- [ADR-0012: Tables, page breaks and vision models](adr/0012-tables-page-breaks-vision-model.md)
