"""OCR PDF parser adapter backed by RapidOCR (ONNX Runtime).

License audit: ``rapidocr-onnxruntime`` is Apache-2.0 and bundles PP-OCR models
under Apache-2.0; ``onnxruntime`` is MIT; OpenCV is Apache-2.0; Pillow is
MIT-CMU; Shapely is BSD-3-Clause; pyclipper is MIT. All are compatible with
the MIT-licensed core. The dependency is an optional ``ocr`` extra because its
runtime is heavier than the digital-text baseline.

Each PDF page is rendered with PDFium at ``render_scale`` and OCR runs locally
(no network calls or model downloads). Detected text boxes become normalized
``Block`` entries with engine provenance, bounding boxes, confidence, and an
explicit ``language = "auto"`` marker (RapidOCR's bundled model is multilingual
without per-line language identification).
"""

from __future__ import annotations

from collections.abc import Collection
from importlib.metadata import PackageNotFoundError, version
from typing import Any

import pypdfium2 as pdfium

from snail.domain.models import BBox, Block, Document, Page
from snail.errors import DocumentParseError, OcrUnavailableError
from snail.parsers.base import SourceBlob

ENGINE_NAME = "rapidocr:ocr"
ENGINE_DISTRIBUTION = "rapidocr-onnxruntime"


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, value))


def _package_version(distribution: str) -> str:
    try:
        return version(distribution)
    except PackageNotFoundError:  # pragma: no cover - package is a dependency
        return "unknown"


def _box_from_points(
    points: Any,
    *,
    image_width: float,
    image_height: float,
) -> BBox | None:
    try:
        coords = [(float(point[0]), float(point[1])) for point in points]
    except (TypeError, ValueError, IndexError):
        return None
    if not coords or image_width <= 0 or image_height <= 0:
        return None
    xs = [x for x, _ in coords]
    ys = [y for _, y in coords]
    x0 = _clamp(min(xs) / image_width)
    x1 = _clamp(max(xs) / image_width)
    y0 = _clamp(min(ys) / image_height)
    y1 = _clamp(max(ys) / image_height)
    if x1 <= x0 or y1 <= y0:
        return None
    return BBox(x0=x0, y0=y0, x1=x1, y1=y1)


def _blocks_from_result(
    result: Any,
    *,
    page_number: int,
    image_width: float,
    image_height: float,
) -> list[Block]:
    blocks: list[Block] = []
    if not result:
        return blocks
    for entry in result:
        if not isinstance(entry, (list, tuple)) or len(entry) < 3:
            continue
        points, raw_text, raw_score = entry[0], entry[1], entry[2]
        text = str(raw_text).strip()
        if not text:
            continue
        try:
            confidence = _clamp(float(raw_score))
        except (TypeError, ValueError):
            confidence = 0.0
        blocks.append(
            Block(
                page_number=page_number,
                kind="paragraph",
                text=text,
                bbox=_box_from_points(
                    points,
                    image_width=image_width,
                    image_height=image_height,
                ),
                confidence=confidence,
                engine=ENGINE_NAME,
                metadata={
                    "language": "auto",
                    "ocr_engine": "rapidocr_onnxruntime",
                },
            )
        )
    return blocks


class RapidOcrParser:
    """Parse PDF pages with local OCR via RapidOCR ONNX Runtime."""

    def __init__(self, *, render_scale: float = 2.0) -> None:
        if render_scale <= 0:
            raise ValueError("render_scale must be positive")
        self._render_scale = float(render_scale)
        self._ocr: Any | None = None

    @property
    def name(self) -> str:
        return ENGINE_NAME

    @property
    def strategy(self) -> str:
        return "ocr"

    @property
    def render_scale(self) -> float:
        return self._render_scale

    def supports(self, media_type: str) -> bool:
        return media_type.split(";", 1)[0].strip().lower() == "application/pdf"

    def _load_engine(self) -> Any:
        try:
            from rapidocr_onnxruntime import RapidOCR
        except ImportError as exc:
            raise OcrUnavailableError(
                "OCR dependencies are not installed; install the optional 'ocr' "
                "extra (for example: pip install -e '.[ocr]') to parse scanned PDFs"
            ) from exc
        if self._ocr is None:
            try:
                self._ocr = RapidOCR()
            except Exception as exc:
                raise DocumentParseError(
                    f"Could not initialise RapidOCR: {exc}"
                ) from exc
        return self._ocr

    def parse(self, source: SourceBlob) -> Document:
        document = self.parse_pages(source, None)
        if not any(page.blocks for page in document.pages):
            raise DocumentParseError(f"OCR produced no text for PDF {source.filename!r}")
        return document

    def parse_pages(self, source: SourceBlob, numbers: Collection[int] | None) -> Document:
        """Read only the pages in ``numbers`` (all of them for ``None``)."""

        ocr = self._load_engine()
        try:
            pdf = pdfium.PdfDocument(str(source.path))
        except Exception as exc:  # PDFium raises its own error hierarchy
            raise DocumentParseError(
                f"Could not open PDF {source.filename!r} for OCR: {exc}"
            ) from exc

        try:
            page_count = len(pdf)
            if page_count <= 0:
                raise DocumentParseError(f"PDF {source.filename!r} has no pages")
            pages: list[Page] = []
            for page_index in range(page_count):
                if numbers is not None and page_index + 1 not in numbers:
                    continue
                page = pdf[page_index]
                try:
                    width, height = (float(value) for value in page.get_size())
                    if width <= 0 or height <= 0:
                        raise DocumentParseError(
                            f"PDF {source.filename!r} page {page_index + 1} "
                            f"has invalid size"
                        )
                    blocks = self._ocr_page(
                        ocr,
                        page,
                        filename=source.filename,
                        page_number=page_index + 1,
                    )
                finally:
                    page.close()
                pages.append(
                    Page(
                        number=page_index + 1,
                        width=width,
                        height=height,
                        blocks=blocks,
                    )
                )
        except DocumentParseError:
            raise
        except Exception as exc:
            raise DocumentParseError(
                f"OCR failed for PDF {source.filename!r}: {exc}"
            ) from exc
        finally:
            pdf.close()

        return Document(
            source_uri=source.path.resolve().as_uri(),
            filename=source.filename,
            media_type=source.media_type,
            sha256=source.sha256,
            page_count=page_count,
            pages=pages,
            metadata={
                "parser": ENGINE_NAME,
                "parser_version": _package_version(ENGINE_DISTRIBUTION),
                "strategy": self.strategy,
                "render_scale": self._render_scale,
                "language": "auto",
            },
        )

    def _ocr_page(
        self,
        ocr: Any,
        page: Any,
        *,
        filename: str,
        page_number: int,
    ) -> list[Block]:
        try:
            import numpy as np
        except ImportError as exc:  # pragma: no cover - pulled in by rapidocr
            raise OcrUnavailableError(
                "numpy is required for OCR; install the 'ocr' extra"
            ) from exc

        bitmap = page.render(scale=self._render_scale)
        try:
            image = bitmap.to_pil().convert("RGB")
        finally:
            bitmap.close()
        image_width, image_height = (float(value) for value in image.size)
        try:
            try:
                result, _elapsed = ocr(np.asarray(image))
            except Exception as exc:
                raise DocumentParseError(
                    f"OCR engine failed on page {page_number} of {filename!r}: {exc}"
                ) from exc
        finally:
            image.close()
        return _blocks_from_result(
            result,
            page_number=page_number,
            image_width=image_width,
            image_height=image_height,
        )
