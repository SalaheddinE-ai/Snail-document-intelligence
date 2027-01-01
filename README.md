<div align="center">

<img src="docs/assets/snail-mascot.gif" width="320" alt="Animated Snail mascot reading a document, eating it, and hugging a glowing blue heart">

# Snail — Document Intelligence

**Slow enough to check every source. Smart enough to show you where it found it.**

Evidence-first document intelligence: parse complex technical documents, reconstruct their layout,<br>
extract schema-validated fields with source citations, and keep humans in control of every uncertain value.

[![CI](https://img.shields.io/github/actions/workflow/status/SalaheddinE-ai/Snail-document-intelligence/ci.yml?branch=main&style=flat-square&label=CI&logo=githubactions&logoColor=white)](https://github.com/SalaheddinE-ai/Snail-document-intelligence/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/python-3.11%2B-1f6feb?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![Status](https://img.shields.io/badge/status-M2%20implemented-e8a35c?style=flat-square)](docs/backlog.md)
[![License](https://img.shields.io/badge/license-MIT-0b3d91?style=flat-square)](LICENSE)

[Quick start](#quick-start) &nbsp;•&nbsp;
[Architecture](#architecture) &nbsp;•&nbsp;
[CLI](#cli) &nbsp;•&nbsp;
[Benchmark](#parser-benchmark) &nbsp;•&nbsp;
[Roadmap](#roadmap) &nbsp;•&nbsp;
[Contributing](#contributing)

</div>

---

> **Project status — M1 complete, M2 implemented (v0.1.0).**
> Digital and scanned PDFs work end to end: ingest and hash, per-page parsing with
> OCR fallback, reading order, tables, content that runs over a page break,
> evidence-backed rule extraction, a local review workspace, SQLite persistence,
> JSON export, evaluation, and parser benchmarking. An optional vision model can
> read the pages that OCR cannot; its quality is not measured yet. VLM field
> extraction, semantic enrichment, login, and production hardening are not
> implemented. Nothing here is production-ready.

## Table of contents

- [Why Snail](#why-snail)
- [What works today](#what-works-today)
- [Architecture](#architecture)
- [Quick start](#quick-start)
- [CLI](#cli)
- [Schemas and evidence](#schemas-and-evidence)
- [Output format](#output-format)
- [Tables and page breaks](#tables-and-page-breaks)
- [Vision model for hard pages](#vision-model-for-hard-pages)
- [Real public documents](#real-public-documents)
- [Realistic documents](#realistic-documents)
- [Parser benchmark](#parser-benchmark)
- [Storage and privacy](#storage-and-privacy)
- [Configuration](#configuration)
- [Quality and testing](#quality-and-testing)
- [Roadmap](#roadmap)
- [Known limitations](#known-limitations)
- [Contributing](#contributing)
- [License](#license)

## Why Snail

Technical documents — specifications, standards, datasheets, contracts, audit
reports — are where useful organisational knowledge usually gets stuck. A
single parser breaks on scans, multi-column layouts, tables, and diagrams. A
generic LLM answer is hard to audit because it is disconnected from the page
and sentence it came from. A manual review queue quickly becomes another
spreadsheet nobody trusts.

Snail is built around a different contract:

> **Every extracted value must be traceable to a source page and span, or
> explicitly marked as unverified.**

That contract drives the architecture:

| Problem | Snail approach |
|:--|:--|
| One parser cannot handle every document | Per-page parser router with recorded digital → OCR fallback and a pluggable adapter contract |
| Answers are detached from the source | Every field carries page, block, character span, and quote evidence |
| Missing values become hallucinations | Missing or conflicting values abstain into `needs_review`, never auto-accepted |
| Model confidence is treated as proof | Deterministic evidence verification; evaluation on a versioned golden corpus |
| Sensitive documents leave the machine | Local-first storage and local OCR; external providers must be explicit opt-ins |
| Quality claims are anecdotal | `snail evaluate` and `snail benchmark` produce reproducible reports |

## What works today

| Capability | State |
|:--|:--|
| Canonical domain contracts (`Document`, `Page`, `Block`, `EvidenceSpan`, `ExtractedField`, `ReviewItem`, `PipelineRun`) | Implemented and tested |
| Sequential pipeline runner with persisted stage records | Implemented and tested |
| Content-addressed local blob store (SHA-256, atomic writes, integrity checks) | Implemented and tested |
| SQLite/SQLAlchemy repository for documents, runs, stages, fields, review items | Implemented and tested |
| Digital PDF parser (`pypdfium2`) with normalized bounding boxes and engine provenance | Implemented and tested on synthetic PDFs |
| Per-page parser router with recorded fallback | Implemented and tested |
| Local OCR adapter (`rapidocr-onnxruntime`, optional `ocr` extra) | Implemented; synthetic scanned-PDF tests |
| Baseline reading order (top-to-bottom, simple columns, full-width spanners) | Implemented and tested |
| Ruled tables with merged and nested cells; aligned tables marked as a guess | Implemented and tested |
| Headers and footers; tables and paragraphs that run over a page break | Implemented and tested |
| Vision model for pages that OCR cannot read (optional, always reviewed) | Implemented; tested with a simulated server only |
| Schema-driven extractor: labels (English and French), title blocks, values on several lines, regex | Implemented; measured on 36 real public documents |
| Values checked against the JSON Schema (type, date, range, pattern), with a time limit per rule | Implemented and tested |
| Scanned pictures inside digital pages | Read by OCR, or reported as unread |
| Review queue filled with a reason for every uncertain field (`snail review`) | Implemented and tested |
| Review workspace (`snail serve`): a shell of documents, a trail from each value to its place on the page | Implemented; tested in a browser |
| Decisions: accept, correct, confirm an absence, undo; append-only log and export | Implemented and tested |
| Deterministic evidence verifier (the quotes must say the value) | Implemented and tested |
| SQLite persistence and JSON export with full provenance | Implemented and tested |
| CLI (`version`, `doctor`, `parse`, `review`, `serve`, `evaluate`, `benchmark`) | Implemented |
| Synthetic golden corpus v0 + evaluation harness (10 documents, 40 fields) | Implemented |
| Parser benchmark (quality, latency, memory, licenses) | Implemented; synthetic fixtures only |
| FastAPI: documents, page pictures, decisions, export | Implemented; this computer only, no login |
| VLM field extraction, semantic search, auth | Designed, not implemented |

### What Snail is not (yet)

- A generic "chat with your PDF" application.
- A fully autonomous extraction system that accepts uncertain values without review.
- A figure reconstruction engine, or one that reads every table without lines.
- A multi-format office document parser.
- A production-ready multi-user service.

## Architecture

```mermaid
flowchart LR
  A[PDF / scan] --> B[Ingest and SHA-256]
  B --> C{Per-page parser router}
  C -->|usable digital text| D[pypdfium2 text + coordinates]
  C -->|weak / empty page| E[Local RapidOCR fallback]
  E -.->|still unread, if configured| V[Vision model]
  D --> F[Reading order, tables,<br/>page breaks]
  E --> F
  V -.-> F
  F --> G[Schema-driven extraction<br/>rules today, VLM planned]
  G --> H[Deterministic evidence verification]
  H --> I{Uncertain?}
  I -->|no| J[Proposed field with evidence]
  I -->|yes| K[needs_review / review queue]
  J --> L[SQLite + JSON export]
  K --> L
```

The traceable chain is the product:

`source blob (SHA-256) -> page + bbox -> block + quote -> extracted field -> review decision -> export`

Detailed design lives in [`docs/architecture.md`](docs/architecture.md).
Technical choices and license audits live in
[`docs/technical-choices.md`](docs/technical-choices.md). Architecture decisions
are recorded under [`docs/adr/`](docs/adr/).

## Quick start

Requires **Python 3.11+**.

```bash
git clone https://github.com/SalaheddinE-ai/Snail-document-intelligence.git
cd Snail-document-intelligence

python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate

pip install -e ".[dev,api,ocr]"

snail doctor
snail evaluate
snail benchmark --digital-only
pytest -q
```

The `ocr` extra is optional. Without it, digital PDFs still work; scanned pages
fail explicitly with an instruction to install the extra. OCR runs locally
through ONNX Runtime and bundled PP-OCR models; it does not call a remote
service. The scanned benchmark fixtures are rasterized on the fly from synthetic
PDFs, so no binary documents are committed.

### Parse a document

The built-in schema reads the reference, title, revision and issue date of a
technical document, in English or French, written as `Label: value` lines or in a
title block.

```bash
snail parse path/to/spec.pdf --out result.json --data-dir .snail

# Scanned PDF: the router tries digital text first, then local OCR.
snail parse path/to/scan.pdf --out scan.json --data-dir .snail

# Custom schema with x-snail-extract rules.
snail parse path/to/spec.pdf --out result.json --schema schema.json
```

Every parse stores the source blob under `<data-dir>/blobs/`, persists the
document, run, stages, and fields in `<data-dir>/snail.sqlite3`, and writes a
JSON export containing the document, fields, evidence spans, review items, and
run metadata.

### Review the doubts

```bash
snail serve --data-dir .snail
# then open http://127.0.0.1:8000
```

![The shell: one chamber per document, one band per field, doubts in red](docs/assets/review-shell.png)

Each document is a chamber of the shell and each field a band. Red means a doubt;
white means that somebody decided. An empty shell offers the 30 fictional
documents of the repository.

![The trail goes from the value to the place where it was read](docs/assets/review-trace.png)

Open a chamber to settle its doubts: accept, correct, confirm that the value is
absent, or click the right line on the page. Snail checks the value, links it to
its place and records who decided and when. Nothing is overwritten: *Undo* adds a
revision, and the export holds the proposals, the decisions and what is still
unresolved. The interface is in English and French.

The server only answers on this computer, because there is no login yet. The
reviewer is `SNAIL_REVIEWER`, or the name of the computer account.

The JSON API is described at `http://127.0.0.1:8000/openapi.json`:

```bash
# GET http://127.0.0.1:8000/health
```

Only the health endpoint exists today. Document, run, review, and export
endpoints are planned behind explicit authentication and size limits.

## CLI

| Command | Purpose |
|:--|:--|
| `snail version` | Print the installed version. |
| `snail doctor` | Print runtime/configuration diagnostics as JSON. |
| `snail parse <pdf> --out <json>` | Ingest, parse, order, extract, persist, and export one PDF. |
| `snail review` | List the open review items with their reason, value and quotes. |
| `snail evaluate [--realistic] [--out <json>]` | Report extraction metrics on the synthetic corpus, or on the realistic held-out documents. |
| `snail benchmark [--out <json>] [--markdown <md>] [--digital-only]` | Compare parser scenarios on quality, latency, memory, and licenses. |

`snail parse` accepts `--schema <json>` and `--data-dir <dir>`. The command
returns a compact JSON summary on stdout and writes the full export to `--out`.

## Schemas and evidence

Extraction rules are ordinary JSON Schema properties extended with
`x-snail-extract`. There are two strategies.

**`label`** looks for a wording, then reads the value on the same line, in the
cell on the right, or in the cell below:

```json
"pressure": {
  "type": "number",
  "maximum": 400,
  "x-snail-extract": {
    "strategy": "label",
    "labels": {"en": ["design pressure"], "fr": ["pression de service"]}
  }
}
```

An optional `pattern` must match the whole value. `"fallback": "heading"`
suggests the largest text of the first page, always for review.

**`regex`** applies one pattern to every line. A pattern must expose a named group `value`, otherwise
capturing group 1 or the whole match is used, so the evidence span can target
the exact value inside the source block.

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "required": ["reference", "revision"],
  "properties": {
    "reference": {
      "type": "string",
      "x-snail-extract": {
        "strategy": "regex",
        "pattern": "Document ID:\\s*(?P<value>[A-Z]{2,5}-\\d{4}-\\d{3})",
        "flags": "i"
      }
    },
    "revision": {
      "type": "string",
      "x-snail-extract": {
        "strategy": "regex",
        "pattern": "Revision:\\s*(?P<value>\\d+(?:\\.\\d+)*)",
        "flags": "i"
      }
    }
  }
}
```

In both cases the value must satisfy the property itself. Dates with
`"format": "date"` are written as `YYYY-MM-DD`, and `metadata.raw_value` keeps
the text of the document. A value on several lines has one evidence span per
line, numbered by `part`. A rule that takes more than two seconds is stopped.

Rules are intentionally deterministic in M1/M2. The schema and evidence
contract is the boundary that later VLM extractors must also satisfy.

### Field statuses

| Status | Meaning |
|:--|:--|
| `proposed` | A value with verified evidence, ready for downstream use or review policy. |
| `needs_review` | See `metadata.reason`: `missing_evidence`, `conflict`, `schema_violation`, `ambiguous` (such as 03/04/2026), `possibly_truncated`, `unread_content`, `low_confidence` or `rule_timeout`. |
| `accepted` / `edited` / `rejected` | Reserved for the human review workflow. |

Missing required fields become `value: null` with
`metadata.reason = "missing_evidence"`. Conflicting matches keep every
candidate and span, set `metadata.conflict = true`, and remain `needs_review`.
The verifier rejects spans whose block is missing, whose page is wrong, whose
offsets are out of range, or whose quote does not match the source slice. It also
refuses a value that its quotes do not say.

## Output format

A successful export is shaped like this (abridged):

```json
{
  "document": {
    "id": "…",
    "filename": "spec.pdf",
    "sha256": "…",
    "page_count": 1,
    "pages": [
      {
        "number": 1,
        "width": 612.0,
        "height": 792.0,
        "blocks": [
          {
            "id": "…",
            "page_number": 1,
            "reading_order": 0,
            "kind": "paragraph",
            "text": "Document ID: SPC-2026-101",
            "bbox": {"x0": 0.117, "y0": 0.09, "x1": 0.35, "y1": 0.1},
            "engine": "pypdfium2:text"
          }
        ]
      }
    ]
  },
  "fields": [
    {
      "name": "reference",
      "value": "SPC-2026-101",
      "status": "proposed",
      "extractor": "rules:regex",
      "evidence": [
        {
          "block_id": "…",
          "page_number": 1,
          "start_char": 13,
          "end_char": 25,
          "quote": "SPC-2026-101"
        }
      ]
    }
  ],
  "review_items": [],
  "run": {
    "status": "succeeded",
    "stages": [
      {"name": "parse", "engine": "parser-router", "status": "succeeded"},
      {"name": "layout", "status": "succeeded"},
      {"name": "extract", "status": "succeeded"}
    ]
  }
}
```

The `parse` stage details and `document.metadata["routing"]` record every
attempt and the selected engine per page, including fallback counts. This makes
OCR routing observable instead of implicit.

## Tables and page breaks

The export describes tables in `document.tables`. Nothing is moved: each cell names
the blocks that its text comes from.

```json
{
  "method": "ruled",
  "row_count": 61,
  "column_count": 3,
  "header_rows": 1,
  "cells": [
    {"row": 1, "column": 0, "row_span": 1, "column_span": 1, "text": "M8 bolt",
     "page_number": 2, "bbox": {"x0": 0.08, "y0": 0.61, "x1": 0.33, "y1": 0.64},
     "block_ids": ["…"]}
  ],
  "parts": [
    {"page_number": 2, "first_row": 0, "row_count": 20, "repeated_header": [],
     "row_may_be_cut": false, "bbox": {"…": 0}},
    {"page_number": 3, "first_row": 20, "row_count": 41, "repeated_header": ["…"],
     "row_may_be_cut": false, "bbox": {"…": 0}}
  ]
}
```

- `ruled` tables follow the printed lines, with merged cells and tables inside cells
  (`parent_id`). `aligned` tables have no lines and are a guess: at least three
  columns of short texts over three rows.
- A table that runs over several pages is one table. A header printed again is not a
  second row. `row_may_be_cut` warns that the page break may have cut a row in two.
- `document.passages` holds the paragraphs that a page break cuts.
- Headers and footers stay in the page, with `metadata.running`.
- `metadata.tables_not_read` lists the pages with too many lines to look for tables.

From Python, `table.grid()` gives the rows as lists of texts. Decisions and limits:
[ADR-0012](docs/adr/0012-tables-page-breaks-vision-model.md).

## Vision model for hard pages

Off by default. When a page is still unread after OCR, Snail can ask a vision model
behind any server that speaks the OpenAI chat format, for example a local Ollama:

```bash
SNAIL_VLM_URL=http://127.0.0.1:11434/v1
SNAIL_VLM_MODEL=name-of-a-vision-model
```

Only the unread pages are sent, one by one, and blank pages never are. A server on
another computer needs https and `SNAIL_VLM_ALLOW_REMOTE=true`, because it receives
pictures of your pages. The export records the model, the server, the time and the
tokens of each page. A model can invent text, so **every field it reads goes to
review**. It was tested with a simulated server: measure your own model first.

## Real public documents

36 documents published by the FAA, NASA, ANSSI, EDF, Brookhaven, Fermilab and
SLAC, from a typewritten procedure of 1965 to a specification of 2026. A person
read the four fields on the pages before the first run. Half of the documents
were set aside and measured once, after the corrections made on the other half.

| 18 documents set aside, 72 fields | Before | First run |
|:--|--:|--:|
| Proposed and right | 22 | 37 |
| Right value offered, one click to accept | 2 | 23 |
| Left to the person | 45 | 10 |
| Wrong value proposed as certain | 3 | 2 |
| Documents refused | 3 | 0 |

The two wrong values were then corrected; the same documents now give none, but
they can no longer count as unseen. The working half went from 25 to 36 right
fields, and from 2 to 32 offered. These figures cover the first five pages.

```bash
python -m snail.evaluation.public FOLDER             # downloads what is missing
python -m snail.evaluation.public FOLDER --pages 0   # whole documents, slower
```

The files stay with their publishers: the repository keeps their address, their
fingerprint and the expected values. Limits: the person who read the values also
wrote the rules and saw all the first pages; several documents share a publisher;
some covers print only a month, which is never completed into a date.
[Raw results](docs/benchmarks/2026-12-24-public-documents.json),
[decision](docs/adr/0011-real-public-documents.md).

## Realistic documents

The synthetic corpus writes the exact labels the rules look for, so its perfect
score only checks the wiring. A second corpus holds 30 fictional documents laid
out and printed by a browser: title blocks, French labels, wrapped titles, scans.
A wrong value that is *proposed* is counted apart, because nobody will check it.

| Held-out documents, first run | Before | After | Silent errors before | Silent errors after |
|:--|--:|--:|--:|--:|
| `test-01` to `test-10` | 18/40 | 32/40 | 1 | 0 |
| `test-11` to `test-20`, after more fixes | 11/40 | 35/40 | 0 | 0 |

A field that is absent or ambiguous counts as correct when no value is proposed.
Each set was written before the code it measures and run once; the first one then
joined the working documents. Those runs used `rapidocr-onnxruntime` 1.2.3.
Version 1.4.4, installed with Python 3.11, then showed three silent errors on
scans (words glued together, lines joined), since fixed: with both versions the
30 documents now give none. The same person wrote the documents and the rules,
and all are fictional: see the real documents above. Raw results:
[first run](docs/benchmarks/2026-12-24-realistic-first-run.json),
[second run](docs/benchmarks/2026-12-24-realistic-second-run.json).

## Parser benchmark

`snail benchmark` runs the real pipeline over the synthetic golden corpus in
four scenarios:

1. digital corpus + direct `pypdfium2`;
2. digital corpus + `ParserRouter`;
3. rasterized scanned corpus + direct local OCR;
4. rasterized scanned corpus + `ParserRouter` (digital → OCR fallback).

It reports field precision/recall/F1, evidence accuracy, unverified-proposed
rate, fallback count, parse/pipeline latency, peak traced memory, failures, and
engine version/license metadata. `--digital-only` skips OCR; `--out` writes JSON
and `--markdown` writes a human-readable summary.

Latest recorded run (local Windows CPU, 2026-12-22, synthetic fixtures only):

| Scenario | Fields | F1 | Evidence acc. | Unverified proposed | Fallbacks | Parse mean | Peak memory |
|:--|--:|--:|--:|--:|--:|--:|--:|
| digital + `pypdfium2` | 40/40 | 1.000 | 1.000 | 0.000 | 0 | 39.7 ms | 0.7 MB |
| digital + router | 40/40 | 1.000 | 1.000 | 0.000 | 0 | 30.9 ms | 0.1 MB |
| scanned + direct OCR | 39/40 | 0.987 | 0.975 | 0.000 | 0 | 4110.8 ms | 85.8 MB |
| scanned + router | 39/40 | 0.987 | 0.975 | 0.000 | 12/12 pages | 3248.2 ms | 84.4 MB |

Read the full report:
[`docs/benchmarks/2026-12-22-m2-parser-benchmark.md`](docs/benchmarks/2026-12-22-m2-parser-benchmark.md)
and JSON alongside it. These numbers validate wiring and relative synthetic
quality; they are **not** real-world OCR accuracy claims. Latency includes
`tracemalloc` overhead and is most useful for relative comparison in the same
environment.

Default choices remain `pypdfium2` first with `ParserRouter` digital → RapidOCR
fallback. New engines must pass the license audit and be added to this benchmark
before becoming defaults (ADR-0007, ADR-0008).

## Storage and privacy

- Source blobs are stored by SHA-256 under `<data-dir>/blobs/<2 hex>/<2 hex>/<sha256>`.
- Writes are atomic (`os.replace` + fsync) and reads verify the digest.
- Metadata lives in `<data-dir>/snail.sqlite3` using SQLite and SQLAlchemy Core.
- No document content is sent to a remote service by the default pipeline.
- OCR runs locally. The vision model is an opt-in that is visible in the
  configuration (`snail doctor`) and in the metadata of each document.
- Uploaded documents are treated as untrusted input. Snail does not execute
  macros or embedded scripts.
- Never commit confidential documents, personal data, or secrets to the
  repository. Tests and benchmarks use synthetic fixtures generated in code.

See [`SECURITY.md`](SECURITY.md) for the security policy and reporting process.

## Configuration

Settings use the `SNAIL_` prefix and can come from environment variables or a
local `.env` file (ignored by Git).

| Variable | Default | Purpose |
|:--|:--|:--|
| `SNAIL_DATA_DIR` | `.snail` | Root for blobs and the SQLite database. |
| `SNAIL_ENVIRONMENT` | `local` | Environment label used in diagnostics. |
| `SNAIL_LOG_LEVEL` | `INFO` | Application log level. |
| `SNAIL_REVIEWER` | computer account | Name recorded with each decision. |
| `SNAIL_MAX_UPLOAD_MB` | `200` | Maximum accepted upload size (1–10240 MB). |
| `SNAIL_VLM_URL`, `SNAIL_VLM_MODEL` | none | Server and name of the optional vision model. |
| `SNAIL_VLM_API_KEY` | none | Key of that server; never shown or stored. |
| `SNAIL_VLM_ALLOW_REMOTE` | `false` | Accept to send pages to another computer. |
| `SNAIL_VLM_TIMEOUT_SECONDS` | `120` | Longest wait for one page. |
| `SNAIL_VLM_MAX_PAGES` | `20` | Most pages sent for one document. |

`snail doctor` prints the resolved configuration without secrets.

## Quality and testing

- `ruff check src tests` for linting.
- `mypy src` in strict mode for typing.
- `pytest -q` for unit/integration tests on synthetic fixtures.
- CI runs the same checks on Python 3.11 and 3.12 for every push and pull request.
- `snail evaluate` measures field precision/recall/F1, evidence accuracy, and
  unverified-proposed rate on the versioned synthetic corpus.
- `snail benchmark` measures parser scenarios and records environment metadata.

Quality claims must be backed by a named benchmark or test, never by model
confidence alone. The definition of done for changes is documented in
[`docs/backlog.md`](docs/backlog.md).

## Roadmap

| Milestone | State | Focus |
|:--|:--|:--|
| M0 — Foundation | Complete | Contracts, pipeline runner, storage, CLI, CI, ADRs |
| M1 — Vertical slice | Complete | Digital PDF → layout → evidence-backed extraction → SQLite → JSON → evaluation |
| M2 — Multi-engine parsing | Implemented | Router, local OCR, benchmark, tables, page breaks, vision model adapter; a real vision model remains to be measured |
| M3 — Grounded VLM extraction | Planned | Provider protocol, local/OpenAI-compatible adapters, schema-grounded output, injection tests |
| M4 — Semantic enrichment | Planned | Block-aligned chunking, embeddings, hybrid retrieval, entities/glossary |
| M5 — Review and outputs | In progress | Local review workspace, decision log and export done; login and other formats planned |
| M6 — Hardening and release | Planned | Logging, threat model, limits, packaging, release notes, license gate |

The full task list and acceptance criteria live in
[`docs/backlog.md`](docs/backlog.md).

## Known limitations

- Digital PDFs are the primary path; scanned pages rely on local OCR.
- OCR language is reported as `auto`; multi-language quality is not measured.
- The parser benchmark covers synthetic fixtures on one recorded environment,
  not real-world or cross-platform documents.
- Layout reconstruction handles simple columns and full-width spanners; it does
  not reconstruct figures or complex multi-section layouts.
- Tables without lines are missed when they have two columns or wrapped cells. On
  scans, printed lines are not used, and OCR may miss a single digit in a cell.
- Fields are not extracted from the structure of tables yet.
- The vision model was never measured on real pages.
- Extraction is deterministic rules over one small schema; there is no VLM
  extractor yet.
- Covers without labels only give suggestions, which a person must accept.
- Old scans that carry a poor text layer are read from that layer, mistakes
  included. Pages scanned upside down (180°) are not turned.
- Long scanned documents are slow: up to seven minutes each on a laptop, with
  three read at the same time.
- Text drawn as vector outlines is neither read nor reported.
- The workspace is for one person on one computer. There is no
  authentication or multi-user deployment yet.
- Exports are JSON only.
- The 100% digital corpus score reflects synthetic fixtures and is not a claim
  about real documents.

## Contributing

Work happens on short-lived branches and goes through pull requests; `main`
stays reviewable. Before opening a PR:

```bash
ruff check src tests
mypy src
pytest -q
```

Read [`CONTRIBUTING.md`](CONTRIBUTING.md) for the workflow and review checklist.
Use synthetic or properly licensed fixtures only. New external dependencies
require a recorded license check, and durable design decisions need an ADR.
Security reports should follow [`SECURITY.md`](SECURITY.md).

## License

[MIT](LICENSE) © 2026 SALAHEDDINE and contributors.

Third-party components keep their own licenses. The current parser stack was
selected for compatibility with the MIT-licensed core; rejected and accepted
licenses are documented in [`docs/technical-choices.md`](docs/technical-choices.md).
