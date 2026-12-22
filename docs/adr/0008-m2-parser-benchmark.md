# ADR-0008: M2 parser benchmark and default parser choices

- **Status:** Accepted
- **Date:** 2026-12-22

## Context

M2 introduced per-page parser routing and optional local OCR (ADR-0007). The
backlog requires parser choices to be backed by a benchmark report covering
quality, latency, memory, and license metadata rather than by assumptions or a
single smoke test. No real or confidential corpus may be committed, so the
benchmark must run on synthetic fixtures generated in code.

## Decision

1. **Add a reproducible benchmark harness (SNL-206).** `snail benchmark` runs
   the real pipeline over the synthetic golden corpus v0 in four scenarios:
   digital + direct `pypdfium2`, digital + `ParserRouter`, scanned + direct
   `RapidOcrParser`, and scanned + `ParserRouter`. Scanned fixtures are
   generated on the fly by rasterizing the synthetic digital PDFs at scale 2.0
   into image-only PDFs. `--digital-only` skips OCR scenarios; `--out` writes
   JSON and `--markdown` writes a human-readable summary.
2. **Measure per-scenario outcomes.** Each scenario records field
   precision/recall/F1, evidence accuracy, unverified-proposed rate, fallback
   count, parse and full-pipeline latency (total/mean/p95), peak traced memory
   (`tracemalloc`), per-document failures, and engine/version/license metadata
   plus Python/platform details.
3. **Keep defaults unchanged.** `pypdfium2` remains the primary digital parser
   and `ParserRouter` (digital → local RapidOCR fallback) remains the default
   pipeline parser. The OCR dependency stays an optional `ocr` extra; Pillow is
   listed explicitly there because scanned benchmark fixtures are rasterized.
4. **Record the first run.** The 2026-12-22 local Windows CPU run is stored in
   `docs/benchmarks/2026-12-22-m2-parser-benchmark.json` and `.md`:
   - digital scenarios: 40/40 fields, field F1 1.000, evidence accuracy 1.000,
     unverified-proposed rate 0.000, 0 fallbacks;
   - scanned/OCR scenarios: 39/40 fields, field F1 0.987, evidence accuracy
     0.975, unverified-proposed rate 0.000, 12/12 pages routed through OCR
     fallback, 0 failed documents;
   - OCR parse mean latency ~3.2–4.1 s/document and peak traced memory ~84–86 MB
     vs <1 MB for digital parsing in this synthetic environment.
5. **Treat benchmark results as scoped evidence.** Reports are synthetic-fixture
   measurements on one environment, with `tracemalloc` enabled during timing;
   they support relative comparison and regression tracking, not real-world
   accuracy or cross-platform performance claims. New parser/layout/VLM
   engines must be added to the benchmark matrix and license audit before they
   can become defaults.

## Consequences

- Parser changes have a repeatable report command and committed baseline report
  to compare against.
- Synthetic scanned fixtures exercise the OCR fallback end-to-end without
  committing binary documents or real data.
- Benchmark runs are intentionally not part of the default CI test job because
  OCR is slow and platform-dependent; unit tests cover report structure, JSON/
  Markdown output, CLI behavior, and a one-document scanned smoke benchmark when
  OCR dependencies are installed.
- Real-world, multi-language, and multi-platform parser benchmarks remain open
  follow-up work, along with layout/table quality metrics.
