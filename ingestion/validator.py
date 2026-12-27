"""Transaction schema validation and ingestion orchestration.

Validation policy
------------------
Hard-invalid rows are **rejected** (never silently dropped, never scored):

* missing or empty ``transaction_id``
* repeated ``transaction_id`` (first occurrence is kept, subsequent rejected)
* missing or malformed sender/receiver account identifiers
* non-numeric, non-finite, zero or negative ``amount``
* unparseable ``timestamp``
* empty ``channel`` or malformed/negative ``sender_account_age_days``

Rows are **accepted with a warning** when:

* ``channel`` is not one of the documented values (reported explicitly)
* ``city`` is missing (normalized to ``Unknown``)
* ``sender_account_age_days`` is missing (kept as NaN; not used as a reason
  for high risk on its own)

Every rejected row is returned with one or more rejection reason codes so the
UI can show how many rows were accepted/rejected and why. The original upload
bytes/file are never modified.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from core.config import AnalysisConfig, DEFAULT_CONFIG
from core.constants import EXPECTED_CHANNELS, REQUIRED_COLUMNS
from core.exceptions import EmptyDatasetError, ValidationError
from ingestion.csv_loader import load_transactions
from ingestion.normalizer import (
    is_valid_identifier,
    normalize_channels,
    normalize_transactions,
    parse_amounts,
    parse_timestamps,
)

_NULL_TOKENS = {"", "nan", "none", "null", "na", "n/a"}


@dataclass
class ValidationResult:
    valid_df: pd.DataFrame
    rejected_df: pd.DataFrame
    quality: dict
    errors: list[str] = field(default_factory=list)


@dataclass
class IngestionResult:
    transactions: pd.DataFrame
    rejected: pd.DataFrame
    quality: dict
    source_name: str = "uploaded.csv"


def _is_missing_text(value: Any) -> bool:
    return str(value).strip().lower() in _NULL_TOKENS or not str(value).strip()


def _source_name(source: Any) -> str:
    if isinstance(source, (str, Path)):
        return Path(source).name
    if hasattr(source, "name"):
        try:
            return str(source.name)
        except Exception:
            pass
    return "uploaded.csv"


def validate_transactions(
    raw_df: pd.DataFrame, config: AnalysisConfig | None = None
) -> ValidationResult:
    """Validate raw transaction strings and return accepted/rejected splits."""

    _ = config or DEFAULT_CONFIG
    if raw_df is None:
        raise ValidationError("No dataset was provided.")

    missing_columns = [c for c in REQUIRED_COLUMNS if c not in raw_df.columns]
    if missing_columns:
        raise ValidationError(
            "Missing required column(s): "
            + ", ".join(missing_columns)
            + ". Required schema: "
            + ", ".join(REQUIRED_COLUMNS)
            + ".",
            details={"missing_columns": missing_columns},
        )

    if len(raw_df) == 0:
        raise EmptyDatasetError("The dataset contains no transaction rows.")

    work = raw_df.copy().reset_index(drop=True)
    if "source_row" not in work.columns:
        work["source_row"] = np.arange(len(work), dtype=int) + 2  # CSV line number

    n = len(work)
    reasons: list[list[str]] = [[] for _ in range(n)]
    warnings: list[list[str]] = [[] for _ in range(n)]

    tx_ids = work["transaction_id"].astype(str).str.strip()
    senders = work["sender_account"].astype(str).str.strip()
    receivers = work["receiver_account"].astype(str).str.strip()
    channels_raw = work["channel"].astype(str).str.strip()
    channels_norm = normalize_channels(work["channel"])
    cities_raw = work["city"].astype(str).str.strip()
    ages_raw = work["sender_account_age_days"].astype(str).str.strip()

    parsed_amounts = parse_amounts(work["amount"])
    parsed_timestamps, tz_policy = parse_timestamps(work["timestamp"])
    parsed_ages = parse_amounts(work["sender_account_age_days"])

    seen_ids: set[str] = set()
    tx_id_counts = (
        tx_ids[~tx_ids.str.lower().isin(_NULL_TOKENS)].value_counts().to_dict()
    )
    duplicate_ids = sorted([k for k, v in tx_id_counts.items() if v > 1])

    unexpected_channels: dict[str, int] = {}

    for i in range(n):
        tx_id = tx_ids.iloc[i]
        sender = senders.iloc[i]
        receiver = receivers.iloc[i]

        if _is_missing_text(tx_id):
            reasons[i].append("missing_transaction_id")
        else:
            if tx_id in seen_ids:
                reasons[i].append("duplicate_transaction_id")
            else:
                seen_ids.add(tx_id)

        if _is_missing_text(sender):
            reasons[i].append("missing_sender_account")
        elif not is_valid_identifier(sender):
            reasons[i].append("invalid_sender_account")

        if _is_missing_text(receiver):
            reasons[i].append("missing_receiver_account")
        elif not is_valid_identifier(receiver):
            reasons[i].append("invalid_receiver_account")

        amount = parsed_amounts.iloc[i]
        if not np.isfinite(amount):
            reasons[i].append("invalid_amount")
        elif amount <= 0:
            reasons[i].append("non_positive_amount")

        if pd.isna(parsed_timestamps.iloc[i]):
            reasons[i].append("invalid_timestamp")

        if _is_missing_text(channels_raw.iloc[i]):
            reasons[i].append("missing_channel")
        else:
            ch = str(channels_norm.iloc[i])
            if ch not in EXPECTED_CHANNELS:
                warnings[i].append("unexpected_channel")
                unexpected_channels[ch] = unexpected_channels.get(ch, 0) + 1

        if _is_missing_text(cities_raw.iloc[i]):
            warnings[i].append("missing_city")

        raw_age = ages_raw.iloc[i]
        if _is_missing_text(raw_age):
            warnings[i].append("missing_account_age")
        else:
            age = parsed_ages.iloc[i]
            if not np.isfinite(age):
                reasons[i].append("invalid_account_age")
            elif age < 0:
                reasons[i].append("negative_account_age")

    rejected_mask = np.array([len(r) > 0 for r in reasons])
    valid_mask = ~rejected_mask

    rejected_df = work.loc[rejected_mask].copy()
    if len(rejected_df) > 0:
        rejected_df["rejection_reasons"] = [
            "; ".join(reasons[i]) for i in range(n) if rejected_mask[i]
        ]
        rejected_df["validation_warnings"] = [
            "; ".join(warnings[i]) for i in range(n) if rejected_mask[i]
        ]
    else:
        rejected_df = pd.DataFrame(
            columns=list(work.columns) + ["rejection_reasons", "validation_warnings"]
        )

    valid_cols = REQUIRED_COLUMNS + ["source_row"]
    valid_df = work.loc[valid_mask, valid_cols].copy()
    valid_df["validation_warnings"] = [
        "; ".join(warnings[i]) for i in range(n) if valid_mask[i]
    ]

    rejection_reason_counts: dict[str, int] = {}
    for i in range(n):
        if rejected_mask[i]:
            for code in set(reasons[i]):
                rejection_reason_counts[code] = (
                    rejection_reason_counts.get(code, 0) + 1
                )

    warning_counts: dict[str, int] = {}
    for i in range(n):
        if valid_mask[i]:
            for code in set(warnings[i]):
                warning_counts[code] = warning_counts.get(code, 0) + 1

    missing_value_counts = {}
    for col in REQUIRED_COLUMNS:
        series = work[col].astype(str)
        missing_value_counts[col] = int(series.str.strip().str.lower().isin(_NULL_TOKENS).sum())

    original_columns = list(raw_df.attrs.get("original_columns", raw_df.columns))
    extra_columns = [c for c in raw_df.columns if c not in REQUIRED_COLUMNS]

    quality: dict[str, Any] = {
        "total_rows": int(n),
        "accepted_rows": int(valid_mask.sum()),
        "rejected_rows": int(rejected_mask.sum()),
        "rejection_reason_counts": dict(sorted(rejection_reason_counts.items())),
        "warning_counts": dict(sorted(warning_counts.items())),
        "unexpected_channels": dict(sorted(unexpected_channels.items())),
        "duplicate_transaction_id_count": int(len(duplicate_ids)),
        "duplicate_transaction_id_rows_rejected": int(
            rejection_reason_counts.get("duplicate_transaction_id", 0)
        ),
        "missing_value_counts": missing_value_counts,
        "invalid_timestamp_rows": int(rejection_reason_counts.get("invalid_timestamp", 0)),
        "invalid_amount_rows": int(rejection_reason_counts.get("invalid_amount", 0)),
        "non_positive_amount_rows": int(
            rejection_reason_counts.get("non_positive_amount", 0)
        ),
        "missing_identifier_rows": int(
            rejection_reason_counts.get("missing_sender_account", 0)
            + rejection_reason_counts.get("missing_receiver_account", 0)
            + rejection_reason_counts.get("invalid_sender_account", 0)
            + rejection_reason_counts.get("invalid_receiver_account", 0)
        ),
        "extra_columns": extra_columns,
        "original_columns": original_columns,
        "timezone_handling": tz_policy,
        "accepted_transaction_ids_unique": bool(
            valid_df["transaction_id"].astype(str).str.strip().is_unique
        ),
    }

    _validate_internal_consistency(valid_df, rejected_df, quality)

    errors: list[str] = []
    if quality["rejected_rows"] > 0:
        parts = [
            f"{code}: {count}"
            for code, count in quality["rejection_reason_counts"].items()
        ]
        errors.append(
            f"{quality['rejected_rows']} row(s) were rejected ({'; '.join(parts)})."
        )
    if unexpected_channels:
        errors.append(
            "Unexpected channel value(s) reported: "
            + ", ".join(f"{k} ({v})" for k, v in sorted(unexpected_channels.items()))
        )

    return ValidationResult(
        valid_df=valid_df.reset_index(drop=True),
        rejected_df=rejected_df.reset_index(drop=True),
        quality=quality,
        errors=errors,
    )


def _validate_internal_consistency(
    valid_df: pd.DataFrame, rejected_df: pd.DataFrame, quality: dict
) -> None:
    if len(valid_df) + len(rejected_df) != quality["total_rows"]:
        raise ValidationError(
            "Internal validation error: accepted + rejected rows do not equal "
            "the uploaded row count."
        )
    if len(valid_df) > 0 and not valid_df["transaction_id"].is_unique:
        raise ValidationError(
            "Internal validation error: duplicate transaction IDs remained in "
            "the accepted dataset."
        )


def ingest_transactions(
    source: Any, config: AnalysisConfig | None = None, max_upload_mb: float | None = None
) -> IngestionResult:
    """Load, validate and normalize a CSV in one controlled step."""

    cfg = config or DEFAULT_CONFIG
    limit = cfg.max_upload_mb if max_upload_mb is None else max_upload_mb
    raw = load_transactions(source, max_upload_mb=limit)
    validation = validate_transactions(raw, cfg)
    quality = dict(validation.quality)
    if len(validation.valid_df) == 0:
        raise EmptyDatasetError(
            "No valid transactions remain after validation. "
            f"Rejected {quality['rejected_rows']} of {quality['total_rows']} rows.",
            details={"quality": quality},
        )
    transactions = normalize_transactions(validation.valid_df)
    transactions.attrs["timezone_policy"] = transactions.attrs.get(
        "timezone_policy", quality.get("timezone_handling", "")
    )
    quality["timezone_handling"] = transactions.attrs.get(
        "timezone_policy", quality.get("timezone_handling", "")
    )
    return IngestionResult(
        transactions=transactions,
        rejected=validation.rejected_df,
        quality=quality,
        source_name=_source_name(source),
    )
