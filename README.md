# Snail — Document Intelligence

**Evidence-first document intelligence: parse complex technical documents, reconstruct their layout, enrich them with multimodal AI, and keep humans in control of every uncertain field.**

![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![Status](https://img.shields.io/badge/status-foundation%20scaffold-orange)
![License](https://img.shields.io/badge/license-MIT-green)

> **Project status — foundation scaffold (v0.1.0).**
> This repository defines the problem, architecture, domain contracts, CI, and initial backlog. No extraction engine is wired yet, and nothing here is production-ready.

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
│   ├── parsers/       # Parser adapter interface (text, layout, OCR, VLM)
│   ├── layout/        # Reading order, sections, tables, cross-page stitching
│   ├── extraction/    # Grounded field extraction interfaces
│   ├── semantics/     # Chunking, embeddings, retrieval, entities
│   ├── review/        # Human-in-the-loop queue and audit decisions
│   ├── storage/       # Artifact and metadata persistence
│   ├── api/           # FastAPI application (health endpoint only for now)
│   ├── cli.py         # Typer CLI (`snail version`, `snail doctor`)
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
pip install -e ".[dev,api]"
snail doctor
pytest -q
```

Convenience commands (macOS/Linux, or Git Bash on Windows):

```bash
ruff check src tests
mypy src
pytest -q
```

## Current foundation status

| Area | State |
|:--|:--|
| Domain contracts (document, evidence, review, run) | Implemented and tested |
| Sequential pipeline runner with stage records | Implemented and tested |
| Parser and extractor interfaces | Defined; no engine wired yet |
| CLI (`snail version`, `snail doctor`) | Implemented |
| API (`GET /health`) | Implemented |
| Storage, OCR, layout, VLM, semantic enrichment, review UI | Designed, not implemented |
| Evaluation harness and golden corpus | Backlog (M1/M6) |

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
