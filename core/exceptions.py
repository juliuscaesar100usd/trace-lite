"""Domain exceptions for TRACE Lite."""

from __future__ import annotations


class TraceLiteError(Exception):
    """Base class for all controlled TRACE Lite errors."""


class ValidationError(TraceLiteError):
    """Raised when a dataset cannot be accepted (schema or file problems)."""

    def __init__(self, message: str, details: dict | None = None):
        super().__init__(message)
        self.details = details or {}


class EmptyDatasetError(ValidationError):
    """Raised when a dataset is empty or has no valid rows to analyse."""


class FileTooLargeError(ValidationError):
    """Raised when an uploaded file exceeds the configured size limit."""


class ExportValidationError(TraceLiteError):
    """Raised when an exported results.csv fails validation."""

    def __init__(self, message: str, issues: list[str] | None = None):
        super().__init__(message)
        self.issues = issues or []
