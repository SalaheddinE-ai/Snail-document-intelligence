# ADR-0006: M1 baseline — PDFium text, rule extraction, and local storage

- **Status:** Accepted for M1
- **Date:** 2026-12-22

## Context

The foundation PR established canonical contracts, a sequential pipeline runner,
and adapter protocols. M1 must prove the evidence chain end to end on a local
digital PDF: ingest and hash the file, parse pages with coordinates, reconstruct
a baseline reading order, extract schema-defined fields with source spans,
verify evidence deterministically, persist the run, and export JSON. M1 also
needs a reproducible evaluation baseline without shipping confidential or
unlicensed documents.

## Decision

1. **Use `pypdfium2` for the M1 digital-PDF parser.** It exposes per-character
   text and bounding boxes through a BSD-3-Clause/Apache-2.0 licensed package
   and PDFium (BSD-3-Clause), works offline on Windows/Linux/macOS, and avoids
   AGPL dependencies such as PyMuPDF. The adapter builds normalized line blocks
   with a top-left-origin `BBox` in `[0, 1]` and records `pypdfium2:text` plus
   the installed version as provenance.
2. **Ship a deterministic layout baseline.** Reading order is computed from
   block geometry: full-width blocks act as segment anchors; segments are
   clustered by horizontal gaps and emitted column-by-column only when every
   cluster has at least two blocks; otherwise row-by-row. Unpositioned blocks
   keep input order at the end. This is testable and explainable, and will be
   replaced or extended by a benchmarked layout engine for complex pages.
3. **Start schema-driven extraction with regex rules.** A JSON Schema property
   opts in with `x-snail-extract: {strategy: "regex", pattern, flags?}`. Values
   are only produced from matches, trimmed to the value group, and paired with
   exact `EvidenceSpan` offsets. Required fields with no match become explicit
   abstentions (`value = null`, `status = "needs_review"`); conflicting matches
   are marked `needs_review` with every candidate and span. The same schema
   contract is the target for future VLM extractors.
4. **Verify evidence deterministically.** A span is accepted only if it points
   to an existing block on the recorded page, has in-range offsets, and quotes
   the exact source slice. Any failure demotes the field to `needs_review` with
   verification errors.
5. **Persist locally.** Source files are stored atomically by SHA-256 under
   `<data-dir>/blobs/` and verified on read. Metadata (documents, runs, stage
   records, fields, review items) is stored in SQLite via SQLAlchemy Core with
   `PRAGMA user_version = 1`. Exports are JSON containing document, fields,
   review items, and run metadata.
6. **Evaluate on a generated synthetic corpus.** Corpus v0 contains ten
   in-code synthetic PDFs (40 expected fields) covering field order, multi-page
   documents, simple columns, distractors, and headers/footers. The harness runs
   the real pipeline and reports field precision/recall/F1, evidence accuracy,
   and unverified-proposed rate.

## Consequences

- M1 has no AGPL runtime dependency and no committed binary/document fixtures.
- The 100% score on the synthetic corpus is only a regression baseline; it must
  not be presented as real-world quality.
- OCR, table extraction, complex reading order, grounded VLM extraction, the
  review policy engine/UI, and schema-validated exports beyond domain models
  remain follow-up milestones.
- Choosing a richer layout/OCR/VLM engine later requires benchmarking and a
  license audit before adoption.
