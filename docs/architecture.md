# Architecture

## 1. Purpose

Snail turns complex technical documents into structured, traceable, agent-ready
knowledge. It is not a generic "chat with PDF" application: its primary output
is a set of schema-validated fields, each backed by source evidence and, when
uncertain, a human review decision.

This document describes the target architecture and the boundaries established
in the foundation scaffold. For what is actually implemented today, see the
status table in the [README](../README.md).

## 2. Goals and non-goals

**Goals**

- Parse digital, scanned, and layout-heavy documents through pluggable engines
  under one canonical contract.
- Preserve page geometry, reading order, and block-level provenance end to end.
- Extract structured fields with grounded citations and explicit abstention.
- Route uncertain fields to humans and keep an append-only decision trail.
- Run locally by default; make external model providers an explicit choice.
- Measure quality on a versioned golden corpus before changing defaults.

**Non-goals for the first releases**

- Autonomous decisions without review on uncertain or unsupported fields.
- Guaranteeing correctness from OCR, model confidence, or test pass rates.
- Executing macros or embedded scripts from uploaded documents.
- Becoming a general-purpose vector database or agent framework.
- Multi-tenant SaaS deployment before the single-team workflow is proven.

## 3. System context

```mermaid
flowchart TB
  subgraph Client
    CLI[CLI / scripts]
    UI[Review UI - planned]
    Agent[Downstream agents - planned]
  end

  subgraph Snail[Snail local or self-hosted service]
    API[FastAPI]
    APP[Application services]
    PIPE[Pipeline runner]
    ADAPT[Parser, extractor, embedding adapters]
    STORE[(Blob store + SQLite metadata)]
  end

  subgraph External[Optional external providers]
    VLM[VLM / embedding APIs or local Ollama]
  end

  CLI --> API
  UI --> API
  Agent --> API
  API --> APP --> PIPE --> ADAPT
  ADAPT --> STORE
  ADAPT -. explicit opt-in .-> VLM
```

The process is a **modular monolith**: one deployable service with clear domain
and adapter boundaries. This keeps transactions, local deployment, and debugging
simple while the contracts are still evolving. Packages can be extracted later
only if an operational need appears (ADR-0001).

## 4. Core invariants

1. **Immutable source.** Every ingested file is stored once under its SHA-256
   digest and never modified. Parsed pages and blocks reference that digest.
2. **Evidence or abstention.** An accepted extracted value must have at least one
   `EvidenceSpan` pointing to an existing block. Unsupported proposals are
   marked for review, not silently accepted.
3. **Normalized geometry.** Bounding boxes are normalized to `[0, 1]` with a
   top-left origin, so they survive re-rendering at any DPI.
4. **Engine provenance.** Blocks, fields, stage records, and caches record the
   engine/adapter and version that produced them.
5. **Append-only decisions.** Review actions never overwrite history. A changed
   field creates a new value/revision and retains the prior evidence and reason.
6. **Untrusted documents.** Document text, metadata, OCR output, and embedded
   files are data, never instructions for the system or the model.
7. **No hidden network calls.** Stages that contact a remote provider must do so
   through an explicit adapter with configuration, cost accounting, and logging.

## 5. Canonical domain model

Contracts live in `src/snail/domain/models.py`.

| Contract | Purpose | Key fields |
|:--|:--|:--|
| `Document` | Parsed document + source identity | `sha256`, `filename`, `media_type`, `page_count`, `pages` |
| `Page` | Physical page | `number`, `width`, `height`, `blocks` |
| `Block` | Layout unit with provenance | `id`, `page_number`, `reading_order`, `kind`, `text`, `bbox`, `confidence`, `engine` |
| `EvidenceSpan` | Citation inside a block | `block_id`, `page_number`, `start_char`, `end_char`, `quote` |
| `ExtractedField` | Proposed schema value | `name`, `value`, `confidence`, `status`, `evidence`, `extractor` |
| `ReviewItem` | Human review task | `reason`, `status`, `reviewer`, `decision_note`, `resolved_at` |
| `PipelineRun` | Execution summary | `pipeline_version`, `status`, `stages`, timestamps |
| `StageRecord` | Per-stage result | `name`, `status`, `engine`, `duration_ms`, `error` |

Offsets in `EvidenceSpan` are half-open character ranges within `Block.text`.
`quote` is a convenience copy for display and export, but validation always
resolves `block_id` against the stored document.

The current field and review statuses are deliberately small:

- Field: `proposed -> needs_review -> accepted | edited | rejected`
- Review item: `open -> accepted | edited | rejected`

## 6. Components

| Package | Responsibility | Foundation state |
|:--|:--|:--|
| `snail.domain` | Canonical Pydantic contracts | Implemented |
| `snail.pipeline` | Stage protocol, context, sequential runner | Implemented |
| `snail.parsers` | Parser adapter protocol and engine implementations | Protocol only |
| `snail.layout` | Reading order, tables, headers and footers, cross-page stitching; sections planned | Implemented |
| `snail.extraction` | Schema-constrained grounded field extraction | Protocol only |
| `snail.semantics` | Chunking, embeddings, retrieval, entity enrichment | Planned |
| `snail.review` | Review policy, queue, and audit application logic | Planned |
| `snail.storage` | Content-addressed blobs and metadata persistence | Protocol only |
| `snail.api` | HTTP interface (FastAPI) | Health endpoint |
| `snail.cli` | Operator interface (Typer) | `version`, `doctor` |

## 7. Pipeline

```mermaid
flowchart LR
  I[Ingest] --> P[Parse]
  P --> L[Layout reconstruction]
  L --> E[Grounded extraction]
  E --> S[Semantic enrichment]
  S --> R[Review policy]
  R --> X[Validate & export]
```

### 7.1 Ingest

- Enforce `SNAIL_MAX_UPLOAD_MB`, allowed media types, and even basic malware /
  archive-bomb checks before reading the full payload.
- Compute SHA-256, store the immutable blob, and create a document record.
- Deduplicate by digest; parsing the same blob with the same pipeline version
  can reuse persisted artifacts.

### 7.2 Parse

- A parser router chooses an engine per document, or per page when needed:
  digital text extraction, layout-aware parsing, OCR, or VLM page parsing.
- Every adapter emits `Document` / `Page` / `Block` with engine provenance and
  normalized bounding boxes where available.
- A failed parser must raise or return an explicit error state. Returning an
  empty document as success is forbidden.

### 7.3 Layout reconstruction

- Repair reading order and establish section headings/hierarchy.
- Represent tables and figures structurally (cell/row or region references)
  instead of flattening them to plain text.
- Stitch repeated headers/footers and cross-page tables/paragraphs while keeping
  every fragment linked to its original page and block.

### 7.4 Grounded extraction

- The target schema is explicit (JSON Schema or equivalent Pydantic model).
- An extractor proposes `ExtractedField` values plus evidence spans.
- A deterministic evidence verifier checks that each span resolves to an existing
  block and that the quote matches the source text. Unverified fields cannot be
  auto-accepted.
- The default review policy routes low-confidence, unsupported, conflicting, and
  schema-invalid fields to the review queue.
- Prompt templates treat document text as untrusted quotations and instruct the
  model to abstain when evidence is absent. This reduces, but does not eliminate,
  prompt-injection risk; deterministic validation and review remain mandatory.

### 7.5 Semantic enrichment

- Chunk by semantic/layout units (sections, blocks) with stable block references.
- Generate embeddings through a provider-agnostic adapter and combine lexical
  and vector retrieval.
- Add entities, glossary terms, and relations only when they retain provenance
  to source blocks. Enrichment must never rewrite source evidence.

### 7.6 Review

- Review items carry a reason (`low_confidence`, `missing_evidence`, `conflict`,
  `schema_violation`, `reviewer_requested`), the proposed value, and evidence.
- Reviewers accept, edit, or reject. Each decision records reviewer identity,
  timestamp, and optional note.
- High-risk or conflicting edits should require a second reviewer once roles and
  authentication exist.

### 7.7 Validate and export

- Final output is validated against the target schema and must reject values
  whose evidence no longer resolves.
- Export preserves field values, statuses, evidence spans, pipeline/version
  metadata, and unresolved review items (clearly marked, never disguised as
  accepted).
- Initial export formats: JSON and JSONL; Markdown/CSV are planned.

## 8. Persistence model

Foundation target for M1:

- **Blobs:** filesystem, content-addressed by SHA-256
  (`<data_dir>/blobs/<aa>/<bb>/<sha256>`), written atomically and verified on
  read.
- **Metadata:** SQLite via SQLAlchemy 2.0 (documents, runs, stage records,
  extracted fields, review items, audit events), with schema migrations.
- **Derived artifacts:** cached parse/layout/extraction outputs keyed by source
  digest + adapter + version + relevant configuration.
- **Secrets:** environment variables or a local secret store only; never in the
  database, logs, or exported artifacts.

PostgreSQL and object storage are deliberate later options when concurrent
reviewers or larger corpora justify them.

## 9. Interfaces

- **CLI (Typer):** `snail doctor`, `snail version` today; parsing, runs, review,
  and export commands are backlog items.
- **API (FastAPI):** `GET /health` today. Upload/job/review/export endpoints will
  use explicit schemas and enforce authentication before any non-loopback
  deployment.
- **UI:** planned review workspace (likely Streamlit for the first internal
  version, consistent with the team's existing stack). The UI is a client of the
  API/application layer and must not hold business rules that are absent from
  the core.

## 10. Security and privacy

- **Untrusted inputs:** PDFs, Office files, images, OCR text, and model output
  are untrusted. Never execute macros or embedded scripts; parse defensively.
- **Prompt injection:** isolate document content in prompts, do not let document
  text choose tools or alter schemas, validate outputs deterministically, and
  log model calls without leaking secrets.
- **Data locality:** local processing is the default. Remote VLM/embedding calls
  require explicit configuration and should support per-document opt-in and
  redaction before upload.
- **Sensitive data:** the repository and test suite contain only synthetic or
  properly licensed fixtures. Real client documents stay in local data
  directories excluded from Git.
- **Secrets:** read from environment variables; log redaction is mandatory for
  provider keys and signed URLs.
- **Abuse limits:** enforce upload size and page-count limits, timeouts, and
  bounded retries/costs.

## 11. Observability and evaluation

- Persist a `PipelineRun` with per-stage status, engine, duration, and error.
- Emit structured logs with run/document identifiers (never raw secrets).
- Track per-document latency, pages processed, provider tokens/cost, and retry
  counts.
- Maintain a versioned golden corpus with expected fields and evidence spans.
- Core metrics: field precision/recall, exact value accuracy, evidence
  precision/recall, unsupported-acceptance rate (must be zero for auto-accepted
  fields), abstention rate, reviewer edit rate, and cost per 100 pages.
- CI runs unit tests on every PR; corpus-based quality gates run when a parser
  or extraction change is proposed.

## 12. Failure handling

- A stage exception stops the pipeline, records `failed` with a sanitized error,
  and surfaces partial state for diagnosis.
- Parser fallback (digital -> OCR -> VLM) is explicit and recorded as a stage
  decision; fallback never masks a total failure as success.
- Provider timeouts or rate limits are bounded with clear errors and no unbounded
  retries.
- Partial or unsupported extraction is routed to review with an explicit reason.

## 13. Deployment evolution

1. **Local single-user** (first target): CLI, local data directory, optional API.
2. **Single-team self-hosted:** API + UI, SQLite with backups, optional local
   model server (for example Ollama), explicit outbound provider configuration.
3. **Scale-out (only if needed):** PostgreSQL, object storage, worker queue, and
   authentication/roles. Revisit the modular monolith only with measured needs.

## 14. Open decisions

These require alignment between the maintainers before the relevant milestone:

- Primary document domains and extraction schemas (for example standards,
  datasheets, contracts, scientific reports).
- Source and licensing of the first golden corpus.
- Default local VLM hardware/runtime and which remote providers, if any, are
  allowed.
- UI preference and deployment topology for the first reviewer workflow.
- Retention, redaction, and audit requirements for real documents.

See [`technical-choices.md`](technical-choices.md), [`adr/`](adr/), and
[`backlog.md`](backlog.md).
