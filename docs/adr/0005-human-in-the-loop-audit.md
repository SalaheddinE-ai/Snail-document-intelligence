# ADR-0005: Human-in-the-loop review with an audit trail

- **Status:** Accepted
- **Date:** 2026-12-22

## Context

Technical documents often drive consequential decisions. Automated extraction
will produce uncertain or conflicting values, especially with OCR and VLM
output. Silently accepting the highest-confidence guess erodes trust and makes
errors hard to investigate. A simple mutable "approved: true" flag would lose
who changed what, why, and based on which evidence.

## Decision

- Fields start as proposals and follow explicit statuses:
  `proposed -> needs_review -> accepted | edited | rejected`.
- The review policy routes `low_confidence`, `missing_evidence`, `conflict`,
  `schema_violation`, and `reviewer_requested` items to a queue.
- A resolved review item must record the reviewer and resolution timestamp;
  edits also keep a note/reason and the new value.
- Review decisions are append-only audit events; changing a decision adds a new
  event and a new field revision rather than overwriting history.
- Exports include unresolved items and evidence statuses; unresolved fields are
  never presented as accepted.

## Consequences

- Reviewable outputs are slower than fully automated extraction by design.
- The data model supports defensible audits and future multi-reviewer flows.
- UI/API work must respect append-only history and never expose a direct
  "overwrite accepted value" shortcut.
- High-assurance workflows can later require two reviewers for edits/conflicts.
