"""Shared exception hierarchy for Snail."""


class SnailError(Exception):
    """Base class for expected, user-facing Snail errors."""


class DocumentParseError(SnailError):
    """Raised when a parser cannot read a source document."""


class OcrUnavailableError(DocumentParseError):
    """Raised when OCR is required but the optional engine is not installed."""


class VisionModelError(DocumentParseError):
    """Raised when a vision model cannot be reached or gives an unusable answer."""


class ParserRoutingError(DocumentParseError):
    """Raised when no parser in the router can produce usable pages."""


class UnsupportedMediaTypeError(SnailError):
    """Raised when no parser handles the supplied media type."""


class SchemaError(SnailError):
    """Raised when an extraction schema is invalid."""


class ArtifactIntegrityError(SnailError):
    """Raised when a stored blob does not match its SHA-256 digest."""


class DecisionError(SnailError):
    """Raised when a review decision cannot be recorded as it is."""

    def __init__(self, message: str, *, code: str, candidates: tuple[object, ...] = ()) -> None:
        super().__init__(message)
        self.code = code
        self.candidates = candidates


class DecisionConflictError(SnailError):
    """Raised when somebody else decided on the same field first."""


class FileTooLargeError(SnailError):
    """Raised when an input exceeds the configured upload limit."""
