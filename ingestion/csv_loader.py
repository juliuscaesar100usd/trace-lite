"""Safe CSV loading for TRACE Lite."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import pandas as pd

from core.constants import DEFAULT_MAX_UPLOAD_MB
from core.exceptions import EmptyDatasetError, FileTooLargeError, ValidationError
from ingestion.normalizer import normalize_column_names


def _read_source_bytes(source: Any, max_upload_mb: float) -> tuple[bytes, str]:
    max_bytes = int(max_upload_mb * 1024 * 1024)
    name = "uploaded.csv"

    if isinstance(source, (str, Path)):
        path = Path(source)
        name = path.name
        if not path.exists() or not path.is_file():
            raise ValidationError(f"CSV file was not found: {path}")
        size = path.stat().st_size
        if size > max_bytes:
            raise FileTooLargeError(
                f"File is {size / (1024 * 1024):.2f} MB; the limit is "
                f"{max_upload_mb:.1f} MB."
            )
        return path.read_bytes(), name

    if isinstance(source, (bytes, bytearray)):
        data = bytes(source)
        if len(data) > max_bytes:
            raise FileTooLargeError(
                f"File is {len(data) / (1024 * 1024):.2f} MB; the limit is "
                f"{max_upload_mb:.1f} MB."
            )
        return data, name

    if hasattr(source, "getvalue"):
        data = source.getvalue()
        name = getattr(source, "name", name) or name
    elif hasattr(source, "read"):
        data = source.read()
        name = getattr(source, "name", name) or name
    else:
        raise ValidationError(
            "Unsupported upload source. Provide a path, bytes, or file-like object."
        )

    if isinstance(data, str):
        data = data.encode("utf-8")
    if not isinstance(data, (bytes, bytearray)):
        raise ValidationError("Uploaded object did not produce bytes.")
    data = bytes(data)
    if len(data) > max_bytes:
        raise FileTooLargeError(
            f"File is {len(data) / (1024 * 1024):.2f} MB; the limit is "
            f"{max_upload_mb:.1f} MB."
        )
    return data, name


def _decode(data: bytes) -> str:
    if b"\x00" in data:
        raise ValidationError(
            "The uploaded file appears to be binary, not a CSV text file."
        )
    for encoding in ("utf-8-sig", "utf-8", "cp1251", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValidationError("Could not decode the uploaded file as text/CSV.")


def load_transactions(
    source: Any, max_upload_mb: float = DEFAULT_MAX_UPLOAD_MB
) -> pd.DataFrame:
    """Load a CSV file as raw strings with normalized headers.

    Loading never executes uploaded content and never trusts the filename
    extension alone: bytes are always parsed as CSV.
    """

    data, _name = _read_source_bytes(source, max_upload_mb)
    if not data.strip():
        raise EmptyDatasetError("The uploaded CSV file is empty.")

    text = _decode(data)
    try:
        df = pd.read_csv(
            io.StringIO(text),
            dtype=str,
            keep_default_na=False,
            na_filter=False,
        )
    except pd.errors.EmptyDataError as exc:
        raise EmptyDatasetError("The uploaded CSV file contains no data.") from exc
    except Exception as exc:  # malformed CSV syntax
        raise ValidationError(f"CSV parsing failed: {exc}") from exc

    if df.shape[1] == 0 or len(df.columns) == 0:
        raise EmptyDatasetError("The uploaded CSV file has no columns.")

    original_columns = [str(c) for c in df.columns]
    normalized = normalize_column_names(df.columns)
    if len(set(normalized)) != len(normalized):
        raise ValidationError(
            "Column names become duplicated after normalization; please use "
            "unique headers matching the documented schema."
        )
    df.columns = normalized
    df.attrs["original_columns"] = original_columns
    if len(df) == 0:
        raise EmptyDatasetError("The uploaded CSV file has a header but no rows.")
    return df
