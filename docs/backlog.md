# Backlog and milestones

This is the working backlog for the first usable Snail releases. IDs are stable
so they can be mapped to GitHub issues once this foundation PR is merged.

Priorities:

- **P0** — required for the first end-to-end vertical slice (M1).
- **P1** — required for a credible, reviewable product (M2–M5).
- **P2** — hardening, scale, and release polish (M6).

Estimates are intentionally expressed as relative size (`S`, `M`, `L`), not
dates.

## Decisions needed before building

These questions need alignment between the maintainers and shape M1–M3:

1. **Document domains and schemas.** Which 2–3 document types and fields do we
   target first (for example standards, datasheets, contracts, reports)?
2. **Golden corpus source.** What synthetic or properly licensed real documents
   can be committed as fixtures, and where do private evaluation documents live?
3. **Privacy policy.** Confirm local-only default and which remote providers, if
   any, are acceptable, for which documents.
4. **Local model runtime.** Which hardware (CPU/GPU) should the first local VLM
   and embedding tutorials target, and is Ollama the default local server?
5. **Reviewer UI.** Is Streamlit acceptable for the first internal review
   workspace, or is a dedicated frontend expected?
6. **Deployment target.** Single-user local tool first, or shared team service
   from the start?

Until these are answered, M1/M2 can proceed on synthetic fixtures and a
local-first assumption.

## M0 — Foundation (this PR)

- [x] Canonical domain contracts: `Document`, `Page`, `Block`, `EvidenceSpan`,
      `ExtractedField`, `ReviewItem`, `PipelineRun`, `StageRecord`.
- [x] `Stage` protocol and sequential `PipelineRunner` with failure records.
- [x] Parser, extractor, artifact-store adapter protocols.
- [x] Package skeleton for layout, semantics, review, storage, API.
- [x] CLI (`snail version`, `snail doctor`), settings via `SNAIL_*`.
- [x] FastAPI health endpoint, unit tests, CI (ruff + mypy strict + pytest).
- [x] Architecture, technical choices, ADRs, security and contribution guides.

## M1 — First end-to-end vertical slice

Exit criteria: one command takes a digital PDF from disk, stores and hashes it,
parses pages/blocks with coordinates, applies basic layout ordering, extracts a
small schema with evidence, and writes schema-validated JSON with a persisted
run record.

| ID | Pri | Size | Task | Acceptance criteria |
|:--|:--|:--|:--|:--|
| SNL-101 | P0 | S | Local artifact store implementation | Content-addressed SHA-256 paths, atomic writes, digest verification on read, tests for duplicates/corruption |
| SNL-102 | P0 | M | SQLite metadata repository (SQLAlchemy 2.0) | Documents, runs, stage records, fields, and review items persist; migrations/init tested; no secrets stored |
| SNL-103 | P0 | M | Digital PDF parser adapter | Uses a license-approved engine; emits `Document`/`Page`/`Block` with normalized bbox and engine provenance; corrupt/empty PDFs fail explicitly |
| SNL-104 | P0 | S | Baseline layout ordering | Stable reading order per page (top-to-bottom, column-aware baseline); deterministic tests on synthetic pages |
| SNL-105 | P0 | M | Schema-driven rules extractor | Extracts an initial small schema with `EvidenceSpan`; evidence quotes resolve to block text; unsupported values not produced |
| SNL-106 | P0 | M | CLI `snail parse <pdf> --out` | Runs ingest -> parse -> layout -> extract, persists run, writes JSON export with fields, evidence, and run metadata |
| SNL-107 | P0 | M | Golden corpus v0 + eval harness | 10 synthetic documents with expected fields/spans; metrics script reports field precision/recall and evidence accuracy; runs in CI or on demand |
| SNL-108 | P0 | S | Evidence verifier utility | Rejects spans whose block is missing, offsets out of range, or quote mismatches; zero unverified auto-accepted fields in tests |

## M2 — Multi-engine parsing and layout

Exit criteria: router selects per-page strategies, scans and multi-column docs
have measured quality, and parser choices are backed by benchmark reports.

Status: SNL-201 (per-page parser router, recorded fallback) and SNL-202 (local
RapidOCR adapter, optional `ocr` extra, synthetic scanned-PDF smoke test) are
implemented. SNL-206 is implemented as `snail benchmark` with a recorded
synthetic-fixture report under `docs/benchmarks/` (ADR-0008). SNL-207 license
evidence for the current engines is recorded in `docs/technical-choices.md` and
ADR-0007. SNL-203 (vision model adapter), SNL-204 (tables) and SNL-205 (reading
order and page breaks) are implemented (ADR-0012). Measuring a real vision model,
tables without lines, and real/multi-platform/multi-language benchmark comparisons
remain open.

| ID | Pri | Size | Task | Acceptance criteria |
|:--|:--|:--|:--|:--|
| SNL-201 | P1 | M | Parser router and fallback policy | Chooses digital/OCR/VLM per document/page; fallback recorded in stage details; endpoint failures never return success |
| SNL-202 | P1 | M | OCR adapter | Produces text, bbox, confidence, and language metadata for scanned pages; handles multi-language; benchmarked on scanned fixtures |
| SNL-203 (done, no real model measured) | P1 | M | VLM page parser adapter | Converts hard pages to blocks with coordinates; latency/cost recorded; output validated against canonical contract |
| SNL-204 (done for ruled tables) | P1 | M | Table extraction | Tables represented structurally (rows/cells with spans or block metadata); exports preserve structure; tested on nested/merged cells |
| SNL-205 (done) | P1 | M | Reading order and cross-page stitching | Column ordering, repeated header/footer handling, cross-page paragraph/table merge; every fragment retains page/block provenance |
| SNL-206 | P1 | M | Parser benchmark report | Compares candidate engines on golden corpus (quality, latency, memory, license); default choices recorded in technical choices/ADR |
| SNL-207 | P1 | S | License audit for parser dependencies | License of every added engine verified compatible with MIT; evidence recorded in docs |

## M3 — Grounded VLM extraction

Exit criteria: schema extraction runs behind a provider protocol locally,
citations are verified deterministically, and no field without valid evidence is
accepted.

| ID | Pri | Size | Task | Acceptance criteria |
|:--|:--|:--|:--|:--|
| SNL-301 | P1 | M | VLM provider protocol + local Ollama adapter | Provider interface covers request, response, model identifier, tokens, latency, errors; fake provider in tests; Ollama smoke test documented |
| SNL-302 | P1 | M | OpenAI-compatible adapter | Configurable base URL/model/key via env; timeout/retry bounds; errors sanitized; disabled unless explicitly configured |
| SNL-303 | P1 | M | Grounded schema extraction | Produces `ExtractedField` values with evidence spans; structured output validated against schema; invalid output rejected or marked `needs_review` |
| SNL-304 | P1 | M | Prompt-injection and input isolation | Document text treated as data; model cannot alter schema/tools; tests cover embedded instructions; limitations documented in SECURITY.md |
| SNL-305 | P1 | S | Extraction cache and cost accounting | Cache keyed by source hash + extractor/model version + schema; token/latency/cost recorded per run; repeated call reuses cache |
| SNL-306 | P1 | M | Extraction quality evaluation | Report per-field precision/recall, evidence accuracy, abstention, and unsupported-acceptance rate on golden corpus |

## M4 — Semantic enrichment

Exit criteria: documents can be queried by semantic and lexical search with
answers traceable to blocks; enrichment does not alter source evidence.

| ID | Pri | Size | Task | Acceptance criteria |
|:--|:--|:--|:--|:--|
| SNL-401 | P1 | M | Block-aligned chunking | Chunks never cross section boundaries without metadata; each chunk retains block IDs and page ranges; deterministic |
| SNL-402 | P1 | M | Embedding provider protocol + local adapter | Provider-agnostic interface with batching, caching, versioning; tests use fake provider; local default documented |
| SNL-403 | P1 | M | Hybrid lexical/vector retrieval | SQLite FTS5 baseline plus pluggable vector index; returns evidence snippets with block references; benchmarked on retrieval fixtures |
| SNL-404 | P2 | M | Entities, relations, and glossary | Extracted entities cite blocks; glossary terms linked to evidence; cannot rewrite source text |
| SNL-405 | P1 | M | Semantic evaluation report | Retrieval recall@k/MRR and grounded-answer citation accuracy on a versioned question set |

## M5 — Review, collaboration, and outputs

Exit criteria: a reviewer can resolve uncertain fields with an auditable trail
and export schema-validated results for downstream use.

| ID | Pri | Size | Task | Acceptance criteria |
|:--|:--|:--|:--|:--|
| SNL-501 (items opened, thresholds fixed) | P1 | S | Review policy engine | Opens review items for low confidence, missing evidence, conflicts, schema violations, and manual requests; thresholds configurable and tested |
| SNL-502 (done for one reviewer) | P1 | M | Review queue + append-only audit | Accept/edit/reject persist reviewer, time, note, and revision; history never overwritten; concurrency-safe enough for single-team use |
| SNL-503 (done) | P1 | M | Review workspace UI | Lists open items with proposed value, source quote/page, and evidence; supports accept/edit/reject; built on API not embedded business logic |
| SNL-504 (done for local use, without login) | P1 | M | API document, run, review, export endpoints | Typed request/response schemas; pagination for queues; explicit status/error contracts; auth enforced before non-loopback use |
| SNL-505 (reviewed JSON only) | P1 | S | Exports: JSON, JSONL, Markdown preview | Schema validation before export; unresolved fields clearly marked; includes provenance/version metadata; no secrets |
| SNL-506 | P1 | M | Basic authentication and reviewer identity | Local login or configured identity for audit records; API tokens/roles documented; default local mode cannot accidentally bind publicly without warning |
| SNL-507 | P2 | M | Audit export and retention controls | Audit log export; retention/deletion policy for blobs, runs, and reviews implemented and documented |

## M6 — Hardening and release

Exit criteria: v0.1 is documented, reproducible, measured, and has a reviewed
security posture for local/self-hosted use.

| ID | Pri | Size | Task | Acceptance criteria |
|:--|:--|:--|:--|:--|
| SNL-601 | P2 | M | Structured logging and run diagnostics | JSON logs with run/document IDs and redaction; stage timings visible; optional OpenTelemetry evaluated |
| SNL-602 | P2 | M | Threat model and security review | Assets, trust boundaries, prompt injection, malicious files, secret handling, and local server exposure reviewed and documented |
| SNL-603 | P2 | M | Performance and resource limits | Page/upload limits, timeouts, benchmark for large PDFs; memory/CPU behavior documented; graceful cancellation |
| SNL-604 | P2 | M | Packaging and container recipe | Clean install from wheel/source; optional Dockerfile/evaluated local model setup; reproducible dev environment |
| SNL-605 | P2 | M | Documentation and v0.1 release notes | Install, quickstart, sample schema, evaluation results, known limitations, and upgrade/migration notes |
| SNL-606 | P2 | S | Dependency and license audit gate | CI check or documented review for dependency licenses and vulnerabilities before release |

## Cross-cutting quality bar (Definition of Done)

Every issue should satisfy:

- [ ] Small, reviewable PR linked to the issue, with tests that fail before the
      change where practical.
- [ ] `ruff check src tests`, `mypy src`, and `pytest -q` pass locally and in CI.
- [ ] Synthetic or properly licensed fixtures only; no confidential documents,
      secrets, or personal data committed.
- [ ] New external dependencies have a recorded license check and purpose.
- [ ] Evidence/provenance fields are preserved; no unverified value is silently
      accepted.
- [ ] Failure paths are explicit and sanitized; stage details explain fallback
      or review routing.
- [ ] Docs updated (README, architecture, technical choices, ADR if a durable
      decision changed).
- [ ] Any quality claim is backed by a named benchmark or test, never by model
      confidence alone.
