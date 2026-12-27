"""Normalization helpers for transaction data.

Design decisions
----------------
* Column names are lower-cased and non-alphanumeric runs become ``_``.
* Monetary amounts are parsed as plain decimals; thousands separators are
  removed only when they follow a standard ``1,234.56`` pattern. Amounts are
  never rescaled or modified.
* Timestamps without timezone information keep their original wall-clock
  values (documented assumption: dataset local time, no silent conversion).
  If any timestamp carries a timezone, all timestamps are converted to UTC
  and stored as timezone-naive UTC for consistent arithmetic.
* Account identifiers are stripped strings; their original spelling is kept.
"""

from __future__ import annotations

import re

import numpy as np
import pandas as pd

from core.constants import CHANNEL_ALIASES, REQUIRED_COLUMNS

_TZ_OFFSET_RE = re.compile(r"(?:Z|[+-]\d{2}:?\d{2})$", re.IGNORECASE)
_THOUSANDS_RE = re.compile(r"^\d{1,3}(,\d{3})+(\.\d+)?$")
_IDENTIFIER_RE = re.compile(r"^[^\s\x00-\x1f\x7f]{1,64}$")


def normalize_column_names(columns) -> list[str]:
    """Normalize headers to snake_case while preserving order."""

    normalized: list[str] = []
    for col in columns:
        name = str(col).strip().lower()
        name = re.sub(r"[^0-9a-z]+", "_", name).strip("_")
        normalized.append(name or "unnamed_column")
    return normalized


def parse_amount_value(value) -> float:
    """Parse one amount string to float. Returns NaN on failure."""

    if value is None:
        return float("nan")
    if isinstance(value, (int, float, np.number)):
        try:
            return float(value)
        except (TypeError, ValueError):
            return float("nan")
    text = str(value).strip()
    if text == "":
        return float("nan")
    if _THOUSANDS_RE.match(text):
        text = text.replace(",", "")
    else:
        text = text.replace(" ", "").replace("\u00a0", "")
    try:
        number = float(text)
    except (TypeError, ValueError):
        return float("nan")
    return number


def parse_amounts(series: pd.Series) -> pd.Series:
    """Vectorized amount parsing with strict numeric handling."""

    return series.map(parse_amount_value).astype("float64")


def parse_timestamps(series: pd.Series) -> tuple[pd.Series, str]:
    """Parse timestamps deterministically.

    Returns the parsed timezone-naive ``datetime64[ns]`` series and a short
    description of the timezone policy applied.
    """

    text = series.fillna("").astype(str).str.strip()
    has_tz = text.str.contains(_TZ_OFFSET_RE, regex=True).any()
    if has_tz:
        parsed = pd.to_datetime(text, errors="coerce", utc=True, format="mixed")
        parsed = parsed.dt.tz_localize(None)
        policy = (
            "Timezone-aware timestamps were converted to UTC and stored as "
            "timezone-naive UTC values."
        )
    else:
        parsed = pd.to_datetime(text, errors="coerce", format="mixed")
        policy = (
            "Naive timestamps were kept as dataset wall-clock time (no timezone "
            "conversion was applied)."
        )
    return parsed.astype("datetime64[ns]"), policy


def normalize_channels(series: pd.Series) -> pd.Series:
    def _one(value) -> str:
        raw = str(value).strip().lower()
        if raw in {"", "nan", "none", "null"}:
            return ""
        return CHANNEL_ALIASES.get(raw, raw)

    return series.map(_one).astype("string")


def normalize_transactions(df: pd.DataFrame) -> pd.DataFrame:
    """Convert a validated raw string DataFrame into typed, normalized data."""

    if "source_row" not in df.columns:
        work = df.copy()
        work["source_row"] = np.arange(len(work)) + 2
    else:
        work = df.copy()

    if "validation_warnings" not in work.columns:
        work["validation_warnings"] = ""

    out = pd.DataFrame(index=work.index)
    out["transaction_id"] = (
        work["transaction_id"].astype(str).str.strip().astype("string")
    )
    out["timestamp"], tz_policy = parse_timestamps(work["timestamp"])
    out["sender_account"] = (
        work["sender_account"].astype(str).str.strip().astype("string")
    )
    out["receiver_account"] = (
        work["receiver_account"].astype(str).str.strip().astype("string")
    )
    out["amount"] = parse_amounts(work["amount"])
    out["channel"] = normalize_channels(work["channel"])
    out["city"] = work["city"].astype(str).str.strip().astype("string")
    out.loc[out["city"].isin(["", "nan", "None", "null"]), "city"] = "Unknown"
    age = work["sender_account_age_days"].astype(str).str.strip()
    age = age.replace({"": np.nan, "nan": np.nan, "None": np.nan, "null": np.nan})
    out["sender_account_age_days"] = age.map(parse_amount_value).astype("float64")
    out["source_row"] = work["source_row"].astype(int)
    out["validation_warnings"] = work["validation_warnings"].fillna("").astype("string")

    # Keep the documented schema order, then provenance/warning helpers.
    ordered = REQUIRED_COLUMNS + ["source_row", "validation_warnings"]
    out = out[ordered]
    out = out.reset_index(drop=True)
    out.attrs["timezone_policy"] = tz_policy
    return out


def is_valid_identifier(value: str) -> bool:
    """Identifiers are non-empty printable tokens up to 64 characters."""

    return bool(_IDENTIFIER_RE.match(str(value).strip()))
