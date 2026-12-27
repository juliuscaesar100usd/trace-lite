"""Ingestion, validation and normalization tests."""

from __future__ import annotations

import pandas as pd
import pytest

from conftest import make_row, rows_to_csv_bytes
from core.exceptions import EmptyDatasetError, FileTooLargeError, ValidationError
from ingestion import (
    ingest_transactions,
    load_transactions,
    normalize_transactions,
    validate_transactions,
)


def test_valid_organizer_schema_dataset_loaded_completely(sample_path):
    result = ingest_transactions(sample_path)
    assert len(result.transactions) == 1000
    assert result.quality["total_rows"] == 1000
    assert result.quality["accepted_rows"] == 1000
    assert result.quality["rejected_rows"] == 0
    assert list(result.transactions.columns[:8]) == [
        "transaction_id",
        "timestamp",
        "sender_account",
        "receiver_account",
        "amount",
        "channel",
        "city",
        "sender_account_age_days",
    ]
    assert result.transactions["transaction_id"].is_unique
    assert str(result.transactions["timestamp"].dtype).startswith("datetime64")
    assert (result.transactions["amount"] > 0).all()


def test_missing_required_column_raises_clear_error():
    rows = [make_row("T1")]
    df = pd.DataFrame(rows).drop(columns=["amount"])
    with pytest.raises(ValidationError) as exc_info:
        validate_transactions(df)
    assert "amount" in str(exc_info.value)
    assert "Missing required column" in str(exc_info.value)


def test_negative_amount_is_rejected_and_reported():
    rows = [
        make_row("T1", amount=1000),
        make_row("T2", timestamp="2026-12-01 11:00:00", amount=-50),
    ]
    result = validate_transactions(pd.DataFrame(rows))
    assert result.quality["accepted_rows"] == 1
    assert result.quality["rejected_rows"] == 1
    assert result.quality["rejection_reason_counts"]["non_positive_amount"] == 1
    assert result.rejected_df.iloc[0]["transaction_id"] == "T2"
    assert "non_positive_amount" in result.rejected_df.iloc[0]["rejection_reasons"]


def test_non_numeric_amount_rejected():
    rows = [
        make_row("T1", amount=1000),
        {**make_row("T2"), "amount": "not-a-number"},
    ]
    result = validate_transactions(pd.DataFrame(rows))
    assert result.quality["accepted_rows"] == 1
    assert result.quality["rejection_reason_counts"]["invalid_amount"] == 1


def test_duplicate_transaction_ids_detected_and_reported():
    rows = [
        make_row("T1", timestamp="2026-12-01 10:00:00", amount=1000),
        make_row("T2", timestamp="2026-12-01 10:05:00", amount=2000),
        make_row("T1", timestamp="2026-12-01 10:10:00", amount=3000),
    ]
    result = validate_transactions(pd.DataFrame(rows))
    assert result.quality["accepted_rows"] == 2
    assert result.quality["rejected_rows"] == 1
    assert result.quality["duplicate_transaction_id_count"] == 1
    assert result.quality["duplicate_transaction_id_rows_rejected"] == 1
    assert result.quality["rejection_reason_counts"]["duplicate_transaction_id"] == 1
    assert list(result.valid_df["transaction_id"]) == ["T1", "T2"]


def test_missing_account_identifier_handled_safely():
    rows = [
        make_row("T1"),
        {**make_row("T2", timestamp="2026-12-01 11:00:00"), "sender_account": ""},
        {**make_row("T3", timestamp="2026-12-01 12:00:00"), "receiver_account": "   "},
    ]
    result = validate_transactions(pd.DataFrame(rows))
    assert result.quality["accepted_rows"] == 1
    assert result.quality["rejected_rows"] == 2
    reasons = result.quality["rejection_reason_counts"]
    assert reasons["missing_sender_account"] == 1
    assert reasons["missing_receiver_account"] == 1
    assert result.quality["missing_identifier_rows"] == 2


def test_invalid_timestamp_and_missing_channel_rejected():
    rows = [
        make_row("T1"),
        {**make_row("T2"), "timestamp": "not-a-date"},
        {**make_row("T3"), "channel": ""},
    ]
    result = validate_transactions(pd.DataFrame(rows))
    assert result.quality["accepted_rows"] == 1
    assert result.quality["invalid_timestamp_rows"] == 1
    assert result.quality["rejection_reason_counts"]["missing_channel"] == 1


def test_unexpected_channel_and_missing_optional_fields_reported_as_warnings():
    rows = [
        make_row("T1"),
        {
            **make_row("T2", timestamp="2026-12-01 11:00:00", channel="crypto"),
            "city": "",
            "sender_account_age_days": "",
        },
    ]
    result = validate_transactions(pd.DataFrame(rows))
    assert result.quality["accepted_rows"] == 2
    assert result.quality["unexpected_channels"] == {"crypto": 1}
    assert result.quality["warning_counts"]["unexpected_channel"] == 1
    assert result.quality["warning_counts"]["missing_city"] == 1
    assert result.quality["warning_counts"]["missing_account_age"] == 1
    normalized = normalize_transactions(result.valid_df)
    assert str(normalized.loc[1, "city"]) == "Unknown"
    assert pd.isna(normalized.loc[1, "sender_account_age_days"])


def test_negative_account_age_rejected():
    rows = [
        make_row("T1"),
        {**make_row("T2"), "sender_account_age_days": -4},
    ]
    result = validate_transactions(pd.DataFrame(rows))
    assert result.quality["rejection_reason_counts"]["negative_account_age"] == 1


def test_normalization_preserves_amounts_ids_and_naive_timestamps():
    rows = [
        {
            **make_row("T1", timestamp="2026-12-01 10:15:30", amount="12345.67"),
            "channel": "Mobile_App",
        }
    ]
    normalized = normalize_transactions(
        validate_transactions(pd.DataFrame(rows)).valid_df
    )
    assert normalized.loc[0, "transaction_id"] == "T1"
    assert normalized.loc[0, "amount"] == pytest.approx(12345.67)
    assert normalized.loc[0, "channel"] == "mobile"
    assert normalized.loc[0, "timestamp"] == pd.Timestamp("2026-12-01 10:15:30")
    assert normalized["timestamp"].dt.tz is None
    assert "wall-clock" in normalized.attrs.get("timezone_policy", "")


def test_timezone_aware_timestamps_converted_consistently():
    rows = [
        {**make_row("T1", timestamp="2026-12-01T10:00:00+05:00")},
        {**make_row("T2", timestamp="2026-12-01T05:30:00Z", sender="B", receiver="C")},
    ]
    normalized = normalize_transactions(
        validate_transactions(pd.DataFrame(rows)).valid_df
    )
    assert normalized.loc[0, "timestamp"] == pd.Timestamp("2026-12-01 05:00:00")
    assert normalized.loc[1, "timestamp"] == pd.Timestamp("2026-12-01 05:30:00")


def test_empty_dataset_and_header_only_file_raise_controlled_errors():
    with pytest.raises(EmptyDatasetError):
        ingest_transactions(b"")
    header_only = (
        b"transaction_id,timestamp,sender_account,receiver_account,amount,"
        b"channel,city,sender_account_age_days\n"
    )
    with pytest.raises(EmptyDatasetError):
        ingest_transactions(header_only)
    empty_df = pd.DataFrame(
        columns=[
            "transaction_id",
            "timestamp",
            "sender_account",
            "receiver_account",
            "amount",
            "channel",
            "city",
            "sender_account_age_days",
        ]
    )
    with pytest.raises(EmptyDatasetError):
        validate_transactions(empty_df)


def test_all_rows_invalid_raises_controlled_empty_dataset_error():
    rows = [make_row("T1", amount=-1)]
    with pytest.raises(EmptyDatasetError) as exc_info:
        ingest_transactions(rows_to_csv_bytes(rows))
    assert "No valid transactions" in str(exc_info.value)


def test_file_size_limit_and_binary_content_rejected():
    content = rows_to_csv_bytes([make_row("T1")])
    with pytest.raises(FileTooLargeError):
        load_transactions(content, max_upload_mb=0.000001)
    with pytest.raises(ValidationError):
        load_transactions(b"\x00\x01\x02binary")


def test_excel_style_column_headers_normalized_by_loader():
    csv = (
        "Transaction ID,Timestamp,Sender Account,Receiver Account,Amount,"
        "Channel,City,Sender Account Age Days\n"
        "T1,2026-12-01 10:00:00,A,B,1000,web,Aktobe,100\n"
    ).encode()
    raw = load_transactions(csv)
    assert list(raw.columns) == [
        "transaction_id",
        "timestamp",
        "sender_account",
        "receiver_account",
        "amount",
        "channel",
        "city",
        "sender_account_age_days",
    ]
    result = ingest_transactions(csv)
    assert len(result.transactions) == 1
