# Snail — Document Intelligence

**Evidence-first document intelligence: parse complex technical documents, reconstruct their layout, enrich them with multimodal AI, and keep humans in control of every uncertain field.**

![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![Status](https://img.shields.io/badge/status-M2%20parser%20routing-orange)
![License](https://img.shields.io/badge/license-MIT-green)

> **Project status — M1 complete, M2 in progress (v0.1.0).**
> The M1 digital-PDF path works end to end on synthetic fixtures: ingest and hash, parse with coordinates, baseline reading order, evidence-backed rule extraction, SQLite persistence, JSON export, and a golden-corpus evaluation harness. M2 adds per-page parser routing with optional local OCR fallback for scanned pages and a parser benchmark harness (`snail benchmark`). VLM extraction, tables, semantic enrichment, and the review UI are not implemented yet, and nothing here is production-ready.

## Why Snail

Technical documents — specifications, standards, datasheets, contracts, audit reports — are where useful organisational knowledge usually gets stuck. A single parser breaks on scans, multi-column layouts, tables, and diagrams. A generic LLM answer is hard to audit because it is disconnected from the page and sentence it came from. A manual review queue quickly becomes another spreadsheet nobody trusts.

Snail is being built around a different contract:

> **Every extracted value must be traceable to a source page and span, or explicitly marked as unverified.**

The platform combines several parsing engines, layout reconstruction, multimodal (VLM) extraction, semantic enrichment, and a human-in-the-loop review workflow. It produces structured, schema-validated knowledge that downstream agents and people can actually inspect.

## Design principles

1. **Evidence before answers.** Extracted fields carry citations (`page`, `block`, character span, quote). Unsupported fields are abstentions, not guesses.
2. **Many engines, one contract.** Digital-text, layout, OCR, and VLM adapters all emit the same canonical `Document` / `Page` / `Block` model with engine provenance.
3. **Layout is data.** Reading order, tables, figures, and coordinates are preserved instead of flattening a page into anonymous text.
4. **Humans decide the uncertain parts.** Low-confidence, conflicting, or unsupported fields enter a review queue with an append-only audit trail.
5. **Local-first and provider-agnostic.** Documents stay on the machine by default; VLM and embedding providers sit behind explicit interfaces.
6. **Evaluation-driven.** Quality is measured on a versioned golden corpus; a pipeline change is accepted only if its evidence improves.

## Architecture at a glance

```mermaid
flowchart LR
  A[PDF, scan, image, office doc] --> B[Ingest & SHA-256]
  B --> C{Parse router}
  C -->|digital page| D[Text + layout parser]
  C -->|scan / hard page| E[OCR or VLM page parser]
  D --> F[Layout reconstruction]
  E --> F
  F --> G[Grounded VLM extraction]
  G --> H[Semantic enrichment]
  H --> I[Human review queue]
  I -->|accepted / edited| J[Schema-validated export & API]
  I -->|rejected / contested| G
  G -. evidence spans .-> F
```

The traceable chain is the core product:

`source blob (SHA-256) -> page + bbox -> block + quote -> extracted field -> review decision -> export`

Detailed design: [`docs/architecture.md`](docs/architecture.md) · Technical choices: [`docs/technical-choices.md`](docs/technical-choices.md) · Backlog: [`docs/backlog.md`](docs/backlog.md) · ADRs: [`docs/adr/`](docs/adr/).

## Repository layout

```text
.
├── src/snail/
│   ├── domain/        # Canonical Pydantic contracts (documents, evidence, review, runs)
│   ├── pipeline/      # Stage protocol and sequential runner
│   ├── parsers/       # Parser adapters + per-page router (pypdfium2 digital, RapidOCR)
│   ├── layout/        # Baseline reading order (sections/tables are future work)
│   ├── extraction/    # Schema-driven regex rules extractor + extractor interface
│   ├── verification/  # Deterministic evidence-span verifier
│   ├── evaluation/    # Synthetic golden corpus v0 + metrics + parser benchmark
│   ├── semantics/     # Chunking, embeddings, retrieval, entities (future work)
│   ├── review/        # Human-in-the-loop queue and audit decisions (future work)
│   ├── storage/       # Content-addressed blob store + SQLite/SQLAlchemy repository
│   ├── api/           # FastAPI application (health endpoint only for now)
│   ├── application.py # Ingestion/processing orchestration and export helpers
│   ├── errors.py      # Shared user-facing exception hierarchy
│   ├── cli.py         # Typer CLI (`version`, `doctor`, `parse`, `evaluate`, `benchmark`)
│   └── config.py      # `SNAIL_*` environment settings
├── tests/             # Unit tests and synthetic fixtures (no confidential docs)
├── docs/              # Architecture, technical choices, ADRs, backlog
└── .github/workflows/ # CI: lint, type-check, test
```

## Quick start

Requires **Python 3.11+**.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev,api,ocr]"
snail doctor
snail evaluate
pytest -q
```

The `ocr` extra is optional: without it, digital PDFs still work, while scanned
pages fail explicitly with an instruction to install the extra. OCR runs
locally (ONNX Runtime); it does not call a remote service.

Try the vertical slice on your own digital PDF (the default schema reads fields
labelled `Document ID:`, `Title:`, `Revision:`, and `Issue date:`):

```bash
snail parse path/to/spec.pdf --out result.json --data-dir .snail
# Custom schema (JSON Schema properties with x-snail-extract rules):
snail parse path/to/spec.pdf --out result.json --schema schema.json
```

Each `parse` call stores the source blob by SHA-256 under `<data-dir>/blobs/`,
persists the document, run, and stage records in `<data-dir>/snail.sqlite3`,
and writes JSON containing `document`, `fields` (with evidence spans),
`review_items`, and `run`. The first `run` stage is `parse`, whose details and
`document.metadata["routing"]` record the selected engine per page and every
fallback attempt. Use `snail evaluate` to run the 10-document synthetic golden
corpus through the real pipeline and print precision/recall and evidence
metrics. Use `snail benchmark` to compare digital and scanned (rasterized
synthetic) scenarios on quality, latency, memory, and license metadata; pass
`--digital-only` to skip OCR, and `--out`/`--markdown` to save reports. The
latest recorded run lives in [`docs/benchmarks/`](docs/benchmarks/).

Convenience commands (macOS/Linux, or Git Bash on Windows):

```bash
ruff check src tests
mypy src
pytest -q
```

## Current status

| Area | State |
|:--|:--|
| Domain contracts (document, evidence, review, run) | Implemented and tested |
| Sequential pipeline runner with stage records | Implemented and tested |
| Content-addressed local artifact store | Implemented and tested |
| SQLite/SQLAlchemy repository (documents, runs, stages, fields, review items) | Implemented and tested |
| Digital PDF parser (`pypdfium2`) with normalized bboxes and provenance | Implemented and tested on synthetic PDFs |
| Per-page parser router with recorded digital → OCR fallback | Implemented and tested |
| Local OCR adapter (`rapidocr-onnxruntime`, optional `ocr` extra) | Implemented; synthetic scanned-PDF test |
| Baseline reading order (top-to-bottom, simple columns, full-width spanners) | Implemented and tested |
| Schema-driven regex rules extractor + evidence verifier | Implemented and tested |
| CLI (`version`, `doctor`, `parse`, `evaluate`, `benchmark`) | Implemented |
| Synthetic golden corpus v0 + evaluation harness | Implemented (10 documents, 40 fields) |
| Parser benchmark (digital vs scanned/OCR: quality, latency, memory, license) | Implemented; synthetic fixtures only |
| API (`GET /health`) | Implemented |
| VLM parser/extractor, tables, cross-page stitching, semantic enrichment, review UI | Designed, not implemented |

Known limits: the router handles digital PDFs plus local OCR fallback (VLM
routing is pluggable but no VLM adapter exists yet); OCR language is reported
as `auto` and scanned accuracy is measured only on rasterized synthetic
fixtures (one local Windows run is recorded under `docs/benchmarks/`, not a
cross-platform or real-world benchmark); the layout baseline handles simple
columns and full-width spanners, not tables or figures; extraction is
deterministic regex rules over one small demo schema; there is no review-policy
engine or review UI yet; and exports are JSON only. The 100% digital corpus
score reflects synthetic fixtures and is not a claim about real-world documents.

See [`docs/backlog.md`](docs/backlog.md) for the milestone plan and acceptance criteria.

## Deliberate non-goals (for now)

- A generic chat-with-your-documents chatbot.
- Fully autonomous extraction with no human review on uncertain fields.
- Treating model confidence or passing tests as proof of correctness.
- A cloud-only pipeline that requires uploading sensitive documents.
- Executing macros or embedded scripts from uploaded documents.

## Contributing

Work happens on short-lived branches and goes through pull requests; `main` stays reviewable. Read [`CONTRIBUTING.md`](CONTRIBUTING.md) before opening a PR, and never commit confidential documents, credentials, or personal data. Security notes live in [`SECURITY.md`](SECURITY.md).

## License

[MIT](LICENSE) © 2026 SALAHEDDINE and contributors.
