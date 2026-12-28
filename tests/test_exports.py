"""results.csv export schema, completeness, consistency and validation tests."""

from __future__ import annotations

import csv
from pathlib import Path

import pandas as pd
import pytest

from core.exceptions import ExportValidationError
from services.export_service import (
    generate_results_csv,
    results_csv_bytes,
    validate_canonical_against_file,
    validate_results_csv,
)


def test_results_csv_schema_exact_two_columns(tmp_path, sample_result):
    out = tmp_path / "results.csv"
    report = generate_results_csv(sample_result.transactions, out)
    content = out.read_text(encoding="utf-8")
    reader = list(csv.reader(content.splitlines()))
    assert reader[0] == ["transaction_id", "risk_score"]
    assert all(len(row) == 2 for row in reader[1:])
    assert report["columns_exact"] is True
    assert report["valid"] is True
    assert set(report["column_names"]) == {"transaction_id", "risk_score"}


def test_results_csv_completeness_one_row_per_valid_transaction(tmp_path, sample_result):
    out = tmp_path / "results.csv"
    generate_results_csv(sample_result.transactions, out)
    df = pd.read_csv(out)
    assert len(df) == 1000
    assert df["transaction_id"].nunique() == 1000
    assert not df["transaction_id"].isna().any()
    assert set(df["transaction_id"]) == set(sample_result.transactions["transaction_id"])
    assert df["risk_score"].between(0, 100).all()


def test_results_csv_consistency_with_canonical_scores_exact(tmp_path, sample_result):
    out = tmp_path / "results.csv"
    generate_results_csv(sample_result.transactions, out)
    df = pd.read_csv(out)
    expected = sample_result.transactions[["transaction_id", "risk_score"]].copy()
    merged = expected.merge(df, on="transaction_id", suffixes=("_canonical", "_file"))
    assert len(merged) == len(expected)
    assert (merged["risk_score_canonical"] == merged["risk_score_file"]).all()
    report = validate_canonical_against_file(sample_result.transactions, out)
    assert report["valid"] is True
    assert report["scores_match_canonical"] is True
    assert report["ids_match_canonical"] is True


def test_results_csv_bytes_match_written_file(tmp_path, sample_result):
    out = tmp_path / "results.csv"
    generate_results_csv(sample_result.transactions, out)
    assert out.read_bytes() == results_csv_bytes(sample_result.transactions)
    assert not out.read_bytes().startswith(b",")


def test_validation_detects_extra_column_wrong_header_and_wrong_delimiter():
    good_ids = ["T1", "T2"]
    good_scores = [10, 80]
    bad_cases = [
        "transaction_id,risk_score,risk_level\nT1,10,Low\nT2,80,High\n",
        "id,score\nT1,10\nT2,80\n",
        "transaction_id;risk_score\nT1;10\nT2;80\n",
    ]
    for content in bad_cases:
        report = validate_results_csv(
            content.encode(), expected_transaction_ids=good_ids, expected_scores=good_scores
        )
        assert report["valid"] is False
        assert report["issues"]


def test_validation_detects_missing_duplicate_out_of_range_and_score_mismatch(tmp_path):
    ids = ["T1", "T2"]
    scores = [10, 80]
    # Missing row
    r = validate_results_csv(b"transaction_id,risk_score\nT1,10\n", ids, scores)
    assert r["valid"] is False and r["missing_ids"] == ["T2"]
    # Duplicate row
    r = validate_results_csv(
        b"transaction_id,risk_score\nT1,10\nT1,10\nT2,80\n", ["T1", "T2"], [10, 80]
    )
    assert r["valid"] is False and r["duplicate_ids"] == ["T1"]
    # Out of range
    r = validate_results_csv(
        b"transaction_id,risk_score\nT1,10\nT2,180\n", ids, scores
    )
    assert r["valid"] is False and r["scores_in_range"] is False
    # Non-numeric
    r = validate_results_csv(
        b"transaction_id,risk_score\nT1,abc\nT2,80\n", ids, scores
    )
    assert r["valid"] is False
    # Consistency mismatch
    r = validate_results_csv(
        b"transaction_id,risk_score\nT1,10\nT2,79\n", ids, scores
    )
    assert r["valid"] is False and r["scores_match_canonical"] is False
    # Missing file
    r = validate_results_csv(tmp_path / "does-not-exist-trace-results.csv")
    assert r["valid"] is False


def test_generate_results_csv_refuses_invalid_canonical_frame(tmp_path, sample_result):
    bad = sample_result.transactions.copy()
    bad.loc[bad.index[0], "risk_score"] = 150
    with pytest.raises(ExportValidationError):
        generate_results_csv(bad, tmp_path / "bad.csv")

    duplicate = pd.concat([sample_result.transactions.head(2), sample_result.transactions.head(1)])
    with pytest.raises(ExportValidationError):
        generate_results_csv(duplicate, tmp_path / "dup.csv")

    empty = sample_result.transactions.head(0)
    with pytest.raises(ExportValidationError):
        generate_results_csv(empty, tmp_path / "empty.csv")


def test_root_results_csv_exists_and_matches_organizer_canonical_analysis(
    repo_root: Path, organizer_result
):
    root_file = repo_root / "results.csv"
    assert root_file.exists(), "Root results.csv must be present"
    report = validate_canonical_against_file(
        organizer_result.transactions, root_file
    )
    assert report["valid"] is True, report["issues"]
    assert report["row_count"] == 1000
    assert report["columns_exact"] is True
    assert report["scores_in_range"] is True
    assert report["scores_match_canonical"] is True
    assert report["ids_match_canonical"] is True
    lines = root_file.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "transaction_id,risk_score"
    assert len(lines) == 1001
    # Every organizer ID is represented with integer scores 0-100.
    ids = [line.split(",")[0] for line in lines[1:]]
    scores = [int(line.split(",")[1]) for line in lines[1:]]
    assert set(ids) == {
        str(x) for x in organizer_result.transactions["transaction_id"]
    }
    assert all(0 <= s <= 100 for s in scores)


def test_organizer_canonical_results_export_is_deterministic(
    tmp_path, organizer_result
):
    out = tmp_path / "organizer_results.csv"
    report = generate_results_csv(organizer_result.transactions, out)
    assert report["valid"] is True
    assert report["row_count"] == 1000
    report_again = validate_canonical_against_file(
        organizer_result.transactions, out
    )
    assert report_again["valid"] is True
