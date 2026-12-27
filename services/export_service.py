"""Canonical results.csv generation and validation.

The root-level ``results.csv`` has EXACTLY two columns::

    transaction_id,risk_score

Scores are written from the single canonical analysis result; the UI displays
the exact same integer scores. Validation runs before writing and again after
reading the file back from disk.
"""

from __future__ import annotations

import csv
import io
import math
from pathlib import Path
from typing import Any

import pandas as pd

from core.exceptions import ExportValidationError

RESULTS_COLUMNS = ["transaction_id", "risk_score"]


def _canonical_arrays(transactions_df: pd.DataFrame) -> tuple[list[str], list[int]]:
    if transactions_df is None or len(transactions_df) == 0:
        raise ExportValidationError("Cannot export an empty transaction table.")
    missing = [c for c in RESULTS_COLUMNS if c not in transactions_df.columns]
    if missing:
        raise ExportValidationError(
            "Canonical analysis is missing required export columns: "
            + ", ".join(missing)
        )
    ids = transactions_df["transaction_id"].astype(str).str.strip().tolist()
    if any(not x for x in ids):
        raise ExportValidationError("Canonical analysis contains a missing transaction_id.")
    if len(set(ids)) != len(ids):
        raise ExportValidationError(
            "Canonical analysis contains duplicate transaction IDs; refusing export."
        )
    scores: list[int] = []
    for raw in transactions_df["risk_score"].tolist():
        try:
            value = float(raw)
        except (TypeError, ValueError) as exc:
            raise ExportValidationError(
                f"Non-numeric risk score in canonical analysis: {raw!r}"
            ) from exc
        if not math.isfinite(value) or value < 0 or value > 100:
            raise ExportValidationError(
                f"Risk score out of range in canonical analysis: {raw!r}"
            )
        if abs(value - round(value)) > 1e-9:
            raise ExportValidationError(
                f"Canonical risk score must be an integer 0-100, got {raw!r}"
            )
        scores.append(int(round(value)))
    return ids, scores


def results_csv_bytes(transactions_df: pd.DataFrame) -> bytes:
    """Serialize canonical results to exact CSV bytes (no index, no extras)."""

    ids, scores = _canonical_arrays(transactions_df)
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(RESULTS_COLUMNS)
    for tx_id, score in zip(ids, scores):
        writer.writerow([tx_id, score])
    return buffer.getvalue().encode("utf-8")


def validate_results_csv(
    path: str | Path | bytes | str,
    expected_transaction_ids: list[str] | None = None,
    expected_scores: list[int] | None = None,
) -> dict[str, Any]:
    """Validate a results.csv file (or raw bytes) and return a report dict.

    Checks: exact header/columns, two fields per row, numeric scores in
    0..100, no missing or duplicate transaction IDs, completeness against the
    canonical transaction list when provided, and exact score equality.
    """

    issues: list[str] = []
    if isinstance(path, (bytes, bytearray)):
        text = bytes(path).decode("utf-8")
    elif isinstance(path, str) and "\n" in path:
        text = path
    else:
        p = Path(path)
        if not p.exists():
            return {
                "valid": False,
                "issues": [f"File not found: {p}"],
                "row_count": 0,
                "column_names": [],
                "columns_exact": False,
                "unique_ids": False,
                "scores_in_range": False,
                "scores_match_canonical": False,
                "ids_match_canonical": False,
                "missing_ids": [],
                "unexpected_ids": [],
                "duplicate_ids": [],
            }
        text = p.read_text(encoding="utf-8")

    rows = list(csv.reader(io.StringIO(text)))
    # Drop a single trailing empty row caused by a final newline, but flag any
    # other blank lines.
    if rows and rows[-1] == []:
        rows = rows[:-1]
    if not rows:
        return {
            "valid": False,
            "issues": ["File is empty."],
            "row_count": 0,
            "column_names": [],
            "columns_exact": False,
            "unique_ids": False,
            "scores_in_range": False,
            "scores_match_canonical": False,
            "ids_match_canonical": False,
            "missing_ids": [],
            "unexpected_ids": [],
            "duplicate_ids": [],
        }

    header = rows[0]
    columns_exact = header == RESULTS_COLUMNS
    if not columns_exact:
        issues.append(
            f"Header must be exactly {','.join(RESULTS_COLUMNS)}; got {header!r}."
        )

    data_rows = rows[1:]
    row_count = len(data_rows)
    ids: list[str] = []
    scores: list[float] = []
    for idx, row in enumerate(data_rows, start=2):
        if len(row) != 2:
            issues.append(f"Line {idx}: expected 2 fields, got {len(row)}.")
            continue
        tx_id = row[0].strip()
        score_text = row[1].strip()
        ids.append(tx_id)
        if not tx_id:
            issues.append(f"Line {idx}: empty transaction_id.")
        try:
            score_val = float(score_text)
            if not math.isfinite(score_val):
                raise ValueError("non-finite")
            scores.append(score_val)
            if score_val < 0 or score_val > 100:
                issues.append(f"Line {idx}: score {score_val} outside 0-100.")
        except ValueError:
            issues.append(f"Line {idx}: non-numeric score {score_text!r}.")

    scores_in_range = bool(len(scores) == row_count) and all(
        0 <= s <= 100 for s in scores
    )
    duplicate_ids = sorted({x for x in ids if ids.count(x) > 1})
    unique_ids = len(set(ids)) == len(ids) and len(ids) == row_count
    if duplicate_ids:
        issues.append(f"Duplicate transaction IDs: {duplicate_ids[:5]}.")

    missing_ids: list[str] = []
    unexpected_ids: list[str] = []
    ids_match_canonical = True
    scores_match_canonical = True
    if expected_transaction_ids is not None:
        expected_ids = [str(x) for x in expected_transaction_ids]
        if len(expected_ids) != row_count:
            issues.append(
                f"Row count {row_count} does not match expected {len(expected_ids)}."
            )
            ids_match_canonical = False
        missing_ids = sorted(set(expected_ids) - set(ids))
        unexpected_ids = sorted(set(ids) - set(expected_ids))
        if missing_ids:
            issues.append(f"Missing transaction IDs: {missing_ids[:5]}.")
            ids_match_canonical = False
        if unexpected_ids:
            issues.append(f"Unexpected transaction IDs: {unexpected_ids[:5]}.")
            ids_match_canonical = False
        if len(set(ids)) != len(ids):
            ids_match_canonical = False

        if expected_scores is not None:
            if len(expected_scores) != len(expected_ids):
                scores_match_canonical = False
                issues.append("Canonical expected scores length mismatch.")
            else:
                expected_map = {
                    str(i): float(s)
                    for i, s in zip(expected_ids, expected_scores)
                }
                if len(scores) == row_count:
                    for tx_id, score_val in zip(ids, scores):
                        if tx_id not in expected_map:
                            scores_match_canonical = False
                            continue
                        if abs(score_val - expected_map[tx_id]) > 1e-9:
                            issues.append(
                                f"Score mismatch for {tx_id}: file={score_val}, "
                                f"canonical={expected_map[tx_id]}."
                            )
                            scores_match_canonical = False
                            break
                else:
                    scores_match_canonical = False

    valid = (
        columns_exact
        and len(issues) == 0
        and row_count > 0
        and scores_in_range
        and unique_ids
        and ids_match_canonical
        and scores_match_canonical
    )
    return {
        "valid": bool(valid),
        "issues": issues,
        "row_count": int(row_count),
        "column_names": header,
        "columns_exact": bool(columns_exact),
        "unique_ids": bool(unique_ids),
        "scores_in_range": bool(scores_in_range),
        "scores_match_canonical": bool(scores_match_canonical),
        "ids_match_canonical": bool(ids_match_canonical),
        "missing_ids": missing_ids,
        "unexpected_ids": unexpected_ids,
        "duplicate_ids": duplicate_ids,
        "min_score": min(scores) if scores else None,
        "max_score": max(scores) if scores else None,
    }


def generate_results_csv(
    transactions_df: pd.DataFrame, output_path: str | Path
) -> dict[str, Any]:
    """Write canonical results.csv atomically, then read it back and validate."""

    ids, scores = _canonical_arrays(transactions_df)
    content = results_csv_bytes(transactions_df)
    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_suffix(out_path.suffix + ".tmp")
    tmp_path.write_bytes(content)
    tmp_path.replace(out_path)

    report = validate_results_csv(
        out_path,
        expected_transaction_ids=ids,
        expected_scores=scores,
    )
    if not report["valid"]:
        raise ExportValidationError(
            "Exported results.csv failed validation: "
            + "; ".join(report["issues"][:5]),
            issues=report["issues"],
        )
    report["path"] = str(out_path.resolve())
    report["row_count"] = len(ids)
    return report


def validate_canonical_against_file(
    transactions_df: pd.DataFrame, path: str | Path
) -> dict[str, Any]:
    ids, scores = _canonical_arrays(transactions_df)
    return validate_results_csv(
        path, expected_transaction_ids=ids, expected_scores=scores
    )
