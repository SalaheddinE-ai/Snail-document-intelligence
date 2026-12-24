# ADR-0009: Read title blocks, and count silent errors apart

- Status: accepted
- Date: 2026-12-24

## Context

The synthetic corpus scored 40/40, but on documents laid out like real ones a
wrapped title was cut and still proposed, a scanned picture under a line of text
was ignored, impossible dates were accepted and title blocks were not read.

## Decision

- Keep a corpus of documents printed by a browser, with a held-out part that is
  written before the code it measures.
- Judge a wrong proposed value (silent error) as worse than a missing one. CI
  fails on any silent error.
- Read values from their label and position. Use table borders and rows to know
  where a value ends; when the end is uncertain, ask for a review.
- Check every value with `jsonschema` (MIT) and run patterns with `regex`
  (Apache-2.0 and CNRI), whose time limit the standard library does not have.
- Read with OCR only the pages that need it: no text, or a large picture without
  a text layer. Report the page when it cannot be read.

## Consequences

Some correct values go to review, which is the intended side to err on. The
documents are fictional and written by the author of the rules: they do not
replace a measurement on real documents.
