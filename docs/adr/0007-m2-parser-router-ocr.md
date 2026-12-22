# ADR-0007: M2 per-page parser routing and local OCR fallback

- **Status:** Accepted
- **Date:** 2026-12-22

## Context

M1 parsed digital PDFs with `pypdfium2`, but a page with no extractable text
(e.g. a scan or image-only page) could pass through as an empty page without a
clear failure or fallback. The M2 backlog asks for a parser router that picks
digital, OCR, or VLM strategies per document/page, records fallback in stage
details, and never turns a failure into a silent success. OCR must run locally
with MIT-compatible licensing and explicit confidence/language metadata.

## Decision

1. **Route per page with explicit fallback.** `ParserRouter` tries configured
   engines in order. The first engine that parses the source supplies base
   pages; each page needs at least `min_page_chars` non-whitespace characters
   (default 20) to be usable. Weak or empty pages are replaced by the first
   fallback engine that returns a usable page with the same page number.
2. **Add local OCR as an optional extra.** `RapidOcrParser` renders pages with
   `pypdfium2` (`render_scale = 2.0` by default) and runs
   `rapidocr-onnxruntime` locally with bundled models. It emits normalized
   `BBox` blocks, confidence scores, `engine = "rapidocr:ocr"`, and
   `language = "auto"`. The dependency is an `ocr` extra so the base install
   stays small; missing dependencies raise an actionable
   `OcrUnavailableError`.
3. **Make all routing observable.** Every attempt (usable, insufficient text,
   failed, missing page) and the selected engine are stored in
   `Document.metadata["routing"]`, persisted with the document, and copied into
   the `parse` stage details of the `PipelineRun`. Cached fallback documents
   avoid re-OCRing a multi-page PDF once per weak page.
4. **Fail loudly.** If all engines fail to parse, or no fallback yields usable
   text for a page, raise `ParserRoutingError`; never return an empty document
   as success. `allow_empty_pages=True` is available only as an explicit opt-in
   for known blank documents.
5. **Keep fallback slots generic.** The router accepts any `DocumentParser`
   implementation with a `strategy` property. Future VLM or layout engines can
   be appended without changing the router, and tests exercise digital → OCR
   → VLM ordering with synthetic adapters.
6. **Audit licenses.** `rapidocr-onnxruntime` (Apache-2.0; bundled PP-OCR
   models Apache-2.0), `onnxruntime` (MIT), `opencv-python` (Apache-2.0),
   `Pillow` (MIT-CMU/HPND), `Shapely` (BSD-3-Clause), and `pyclipper` (MIT) are
   compatible with the MIT core. No AGPL engine is introduced.

## Consequences

- Scanned PDFs can now be parsed locally and still produce evidence-backed
  fields through the existing extraction/verification pipeline.
- Parsed runs include a persisted `parse` stage plus per-page routing metadata;
  existing consumers of run stages must account for the new first stage.
- The OCR adapter adds an optional heavy dependency and changes CI to install
  the `ocr` extra.
- The synthetic scanned test validates wiring and evidence, not broad OCR
  accuracy; benchmarking multiple OCR/layout/VLM engines remains M2 follow-up.
- VLM fallback is supported by the router contract but no VLM adapter exists
  yet (SNL-203).
