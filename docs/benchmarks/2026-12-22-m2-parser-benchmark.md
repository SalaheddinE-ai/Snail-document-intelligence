# Snail parser benchmark

- Generated: `2026-12-22T02:49:03.183373+00:00`
- Snail version: `0.1.0`
- Python: `3.14.3`
- Platform: `Windows-11-10.0.26300-SP0`
- Processor: Intel64 Family 6 Model 140 Stepping 1, GenuineIntel
- Corpus: `synthetic-golden-v0` (10 documents, 12 pages, 40 expected fields; synthetic fixtures only)

## Scenario results

| Scenario | Corpus | Parser | Field P | Field R | Field F1 | Evidence acc. | Unverified proposed | Fallbacks | Parse mean ms | Pipeline mean ms | Peak MB | Failed docs |
|:--|:--|:--|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| digital:pypdfium2 | digital | pypdfium2:text | 1.000 | 1.000 | 1.000 | 1.000 | 0.000 | 0 | 39.7 | 67.8 | 0.7 | 0 |
| digital:parser-router | digital | parser-router | 1.000 | 1.000 | 1.000 | 1.000 | 0.000 | 0 | 30.9 | 43.6 | 0.1 | 0 |
| scanned:rapidocr | scanned | rapidocr:ocr | 1.000 | 0.975 | 0.987 | 0.975 | 0.000 | 0 | 4110.8 | 4154.6 | 85.8 | 0 |
| scanned:parser-router | scanned | parser-router | 1.000 | 0.975 | 0.987 | 0.975 | 0.000 | 12 | 3248.2 | 3304.4 | 84.4 | 0 |

## Engines and licenses

| Engine | Strategy | Version | License |
|:--|:--|:--|:--|
| pypdfium2:text | digital | 5.13.0 | BSD-3-Clause / Apache-2.0 (PDFium BSD-3-Clause) |
| rapidocr:ocr | ocr | 1.2.3 | Apache-2.0 (bundled PP-OCR models Apache-2.0) |

## Notes

- Quality metrics are computed against the synthetic golden corpus and are not a claim about real-world document accuracy.
- Scanned fixtures are rasterized from the synthetic digital PDFs at scale 2.0; OCR language metadata is reported as `auto`.
- Latency is wall-clock time with `tracemalloc` enabled for peak memory capture, so absolute numbers are indicative and most useful for relative comparison in the same environment.
- Peak memory is the maximum Python traced allocation during one document run.
