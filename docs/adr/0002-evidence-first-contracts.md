# ADR-0002: Evidence-first domain contracts

- **Status:** Accepted
- **Date:** 2026-12-22

## Context

Extraction outputs are only useful for technical documents if a reviewer can
check where each value came from. A plain `{field: value}` JSON result hides
uncertainty and makes hallucinated or OCR-corrupted values indistinguishable
from verified ones. Storing page/bbox data only inside the parser's native
format would prevent swapping engines.

## Decision

All adapters emit one canonical Pydantic domain model:

- `Document -> Page -> Block` with normalized bounding boxes and engine provenance.
- `ExtractedField` carries value, confidence, status, and a list of
  `EvidenceSpan` values.
- `EvidenceSpan` points to a `block_id`, page, and character offsets; `quote`
  is a display/audit copy, not the source of truth.
- Review decisions are explicit domain records, separate from extraction output.

## Consequences

- Every extraction result can be audited and rendered back to the page.
- Adapters must translate their native output, which is upfront work but keeps
  the core engine-independent.
- Evidence verification becomes a deterministic, testable step.
- Blocks may contain additional engine-specific metadata, so the schema can
  evolve without leaking engine types.
