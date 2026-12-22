"""Shared exception hierarchy for Snail."""


class SnailError(Exception):
    """Base class for expected, user-facing Snail errors."""


class DocumentParseError(SnailError):
    """Raised when a parser cannot read a source document."""


class UnsupportedMediaTypeError(SnailError):
    """Raised when no parser handles the supplied media type."""


class SchemaError(SnailError):
    """Raised when an extraction schema is invalid."""


class ArtifactIntegrityError(SnailError):
    """Raised when a stored blob does not match its SHA-256 digest."""


class FileTooLargeError(SnailError):
    """Raised when an input exceeds the configured upload limit."""
