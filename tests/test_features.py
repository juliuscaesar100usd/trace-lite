"""Transaction-level, account-level and original feature tests."""

from __future__ import annotations

import pandas as pd
import pytest

from analytics.account_features import calculate_account_features
from analytics.transaction_features import calculate_transaction_features
from conftest import make_row, normalized_df


def _features(rows: list[dict], config=None) -> pd.DataFrame:
    tx = normalized_df(rows)
    return calculate_transaction_features(tx, config)


def test_amount_deviation_uses_sender_median_baseline():
    rows = [
        make_row("T1", timestamp="2026-12-01 10:00:00", sender="S", receiver="R1", amount=100),
        make_row("T2", timestamp="2026-12-01 11:00:00", sender="S", receiver="R2", amount=100),
        make_row("T3", timestamp="2026-12-01 12:00:00", sender="S", receiver="R3", amount=500),
        make_row("T4", timestamp="2026-12-01 13:00:00", sender="Z", receiver="R4", amount=900),
    ]
    f = _features(rows)
    s = f[f["sender_account"] == "S"].set_index("transaction_id")
    # Leave-one-out median excludes the current transaction: for T1 the other
    # S transfers are [100, 500] -> median 300; for T3 they are [100, 100] -> 100.
    assert s.loc["T1", "sender_median_outgoing_amount"] == pytest.approx(300)
    assert s.loc["T1", "amount_deviation_ratio"] == pytest.approx(100 / 300)
    assert s.loc["T3", "sender_median_outgoing_amount"] == pytest.approx(100)
    assert s.loc["T3", "amount_deviation_ratio"] == pytest.approx(5.0)
    # Single-transaction sender has no baseline -> ratio 1.0, never a deviation.
    assert f.loc[f["transaction_id"] == "T4", "amount_deviation_ratio"].iloc[0] == pytest.approx(1.0)
    assert f.loc[f["transaction_id"] == "T4", "sender_baseline_confidence"].iloc[0] == pytest.approx(0.0)


def test_nighttime_flag_and_rapid_outgoing_window():
    rows = [
        make_row("T1", timestamp="2026-12-01 02:10:00", sender="S", receiver="R1", amount=100),
        make_row("T2", timestamp="2026-12-01 02:25:00", sender="S", receiver="R2", amount=200),
        make_row("T3", timestamp="2026-12-01 02:40:00", sender="S", receiver="R3", amount=300),
        make_row("T4", timestamp="2026-12-01 09:00:00", sender="S", receiver="R4", amount=400),
    ]
    f = _features(rows).set_index("transaction_id")
    assert bool(f.loc["T1", "is_nighttime"]) is True
    assert bool(f.loc["T4", "is_nighttime"]) is False
    # T3 trailing 60 min [01:40, 02:40] contains T1, T2, T3 => count 3, sum 600
    assert int(f.loc["T3", "rapid_outgoing_count_window"]) == 3
    assert f.loc["T3", "rapid_outgoing_amount_window"] == pytest.approx(600)
    # T4's trailing window [08:00, 09:00] contains only T4
    assert int(f.loc["T4", "rapid_outgoing_count_window"]) == 1


def test_new_recipient_is_chronological_and_immune_to_row_order():
    rows = [
        # Intentionally shuffled: later chronological transaction appears first.
        make_row("T3", timestamp="2026-12-01 12:00:00", sender="S", receiver="A", amount=100),
        make_row("T1", timestamp="2026-12-01 10:00:00", sender="S", receiver="A", amount=100),
        make_row("T2", timestamp="2026-12-01 11:00:00", sender="S", receiver="B", amount=100),
        make_row("T4", timestamp="2026-12-01 09:00:00", sender="S", receiver="B", amount=100),
    ]
    f = _features(rows).set_index("transaction_id")
    # Chronological order: 09:00 B (new), 10:00 A (new), 11:00 B (known), 12:00 A (known)
    assert bool(f.loc["T4", "is_new_recipient"]) is True
    assert bool(f.loc["T1", "is_new_recipient"]) is True
    assert bool(f.loc["T2", "is_new_recipient"]) is False
    assert bool(f.loc["T3", "is_new_recipient"]) is False
    assert int(f.loc["T2", "new_recipient_prior_count"]) == 1
    assert f.loc["T2", "hours_since_last_to_recipient"] == pytest.approx(2.0)


def test_fast_forwarding_uses_timing_and_forwarded_ratio():
    rows = [
        make_row("T1", timestamp="2026-12-01 10:00:00", sender="A", receiver="B", amount=10000),
        make_row("T2", timestamp="2026-12-01 10:10:00", sender="B", receiver="C", amount=9500),
    ]
    f = _features(rows).set_index("transaction_id")
    # Incoming T1: receiver B forwarded 95% within 10 minutes.
    assert bool(f.loc["T1", "is_fast_forward"]) is True
    assert f.loc["T1", "receiver_forwarded_ratio"] == pytest.approx(0.95)
    assert f.loc["T1", "receiver_forward_first_delay_minutes"] == pytest.approx(10.0)
    assert f.loc["T1", "receiver_fast_forward_severity"] == pytest.approx(0.95)
    # Outgoing T2: sender B received 10000 ten minutes earlier and forwarded 95%.
    assert bool(f.loc["T2", "is_funded_forward"]) is True
    assert f.loc["T2", "recent_inflow_total"] == pytest.approx(10000)
    assert f.loc["T2", "sender_fast_forward_severity"] == pytest.approx(0.95, abs=0.01)


def test_fast_forwarding_not_triggered_for_slow_or_small_transfers():
    slow = _features(
        [
            make_row("T1", timestamp="2026-12-01 10:00:00", sender="A", receiver="B", amount=10000),
            make_row("T2", timestamp="2026-12-02 18:00:00", sender="B", receiver="C", amount=9500),
        ]
    ).set_index("transaction_id")
    assert bool(slow.loc["T1", "is_fast_forward"]) is False
    assert bool(slow.loc["T2", "is_fast_forward"]) is False

    small = _features(
        [
            make_row("T1", timestamp="2026-12-01 10:00:00", sender="A", receiver="B", amount=10000),
            make_row("T2", timestamp="2026-12-01 10:10:00", sender="B", receiver="C", amount=4000),
        ]
    ).set_index("transaction_id")
    assert bool(small.loc["T1", "is_fast_forward"]) is False
    assert bool(small.loc["T2", "is_fast_forward"]) is False


def test_layering_similarity_original_feature():
    near = _features(
        [
            make_row("T1", timestamp="2026-12-01 10:00:00", sender="A", receiver="B", amount=10000),
            make_row("T2", timestamp="2026-12-01 10:15:00", sender="B", receiver="C", amount=9500),
        ]
    ).set_index("transaction_id")
    # 5% relative difference <= 10% threshold, both directions of the hop flagged.
    assert bool(near.loc["T1", "is_layering_match"]) is True
    assert bool(near.loc["T2", "is_layering_match"]) is True
    assert near.loc["T1", "layering_forward_diff"] == pytest.approx(0.05)
    assert near.loc["T1", "layering_forward_matched_tx"] == "T2"
    assert near.loc["T2", "layering_backward_matched_tx"] == "T1"
    assert near.loc["T1", "layering_similarity_severity"] > 0.8

    far = _features(
        [
            make_row("T1", timestamp="2026-12-01 10:00:00", sender="A", receiver="B", amount=10000),
            make_row("T2", timestamp="2026-12-01 10:15:00", sender="B", receiver="C", amount=6000),
        ]
    ).set_index("transaction_id")
    assert bool(far.loc["T1", "is_layering_match"]) is False
    assert bool(far.loc["T2", "is_layering_match"]) is False


def test_coordinated_fanin_original_feature():
    rows = [
        make_row("T1", timestamp="2026-12-01 10:00:00", sender="S1", receiver="HUB", amount=100),
        make_row("T2", timestamp="2026-12-01 10:20:00", sender="S2", receiver="HUB", amount=120),
        make_row("T3", timestamp="2026-12-01 10:40:00", sender="S1", receiver="HUB", amount=130),
        make_row("T4", timestamp="2026-12-01 11:00:00", sender="S3", receiver="HUB", amount=140),
        make_row("T5", timestamp="2026-12-02 12:00:00", sender="S4", receiver="HUB", amount=150),
    ]
    f = _features(rows).set_index("transaction_id")
    # T3 window has distinct senders S1,S2 => 2 (not triggered)
    assert int(f.loc["T3", "receiver_distinct_senders_window"]) == 2
    assert bool(f.loc["T3", "is_coordinated_fanin"]) is False
    # T4 window has S1,S2,S3 => 3 distinct senders (triggered)
    assert int(f.loc["T4", "receiver_distinct_senders_window"]) == 3
    assert bool(f.loc["T4", "is_coordinated_fanin"]) is True
    assert f.loc["T4", "receiver_window_inflow_total"] == pytest.approx(490)
    # T5 outside 24h window from previous inflows -> 1 sender
    assert int(f.loc["T5", "receiver_distinct_senders_window"]) == 1


def test_account_aggregation_known_values():
    rows = [
        make_row("T1", timestamp="2026-12-01 10:00:00", sender="A", receiver="B", amount=1000),
        make_row("T2", timestamp="2026-12-01 11:00:00", sender="C", receiver="B", amount=2000),
        make_row("T3", timestamp="2026-12-01 12:00:00", sender="B", receiver="D", amount=1500),
        make_row("T4", timestamp="2026-12-01 13:00:00", sender="B", receiver="E", amount=500),
    ]
    tx = normalized_df(rows)
    features = calculate_transaction_features(tx)
    accounts = calculate_account_features(tx, features).set_index("account")
    assert set(accounts.index) == {"A", "B", "C", "D", "E"}

    b = accounts.loc["B"]
    assert int(b["incoming_count"]) == 2
    assert int(b["outgoing_count"]) == 2
    assert b["total_received"] == pytest.approx(3000)
    assert b["total_sent"] == pytest.approx(2000)
    assert b["median_incoming_amount"] == pytest.approx(1500)
    assert b["mean_incoming_amount"] == pytest.approx(1500)
    assert b["median_outgoing_amount"] == pytest.approx(1000)
    assert b["mean_outgoing_amount"] == pytest.approx(1000)
    assert int(b["unique_incoming_counterparties"]) == 2
    assert int(b["unique_outgoing_counterparties"]) == 2
    assert int(b["unique_counterparties"]) == 4
    assert b["pass_through_ratio"] == pytest.approx(2000 / 3000)
    assert b["avg_time_between_transactions_minutes"] == pytest.approx(60)

    # Accounts appearing on only one side are handled explicitly.
    assert int(accounts.loc["A", "incoming_count"]) == 0
    assert int(accounts.loc["A", "outgoing_count"]) == 1
    assert pd.isna(accounts.loc["A", "median_incoming_amount"])
    assert int(accounts.loc["D", "incoming_count"]) == 1
    assert int(accounts.loc["D", "outgoing_count"]) == 0
    assert accounts.loc["D", "total_sent"] == 0


def test_account_features_do_not_require_explicit_ftransaction_features():
    rows = [make_row("T1"), make_row("T2", timestamp="2026-12-01 11:00:00", sender="B", receiver="C")]
    tx = normalized_df(rows)
    accounts = calculate_account_features(tx)
    assert len(accounts) == 3
    assert "potential_intermediary" in accounts.columns


def test_leave_one_out_median_prevents_self_contamination_and_prior_baseline():
    rows = [
        make_row("T1", timestamp="2026-12-01 10:00:00", sender="S", receiver="R1", amount=100),
        make_row("T2", timestamp="2026-12-01 11:00:00", sender="S", receiver="R2", amount=300),
        make_row("T3", timestamp="2026-12-01 12:00:00", sender="S", receiver="R3", amount=900),
    ]
    f = _features(rows).set_index("transaction_id")
    # T3 excludes itself: median([100, 300]) = 200 -> ratio 4.5 (not 3.0 with median 300).
    assert f.loc["T3", "sender_median_outgoing_amount"] == pytest.approx(200)
    assert f.loc["T3", "amount_deviation_ratio"] == pytest.approx(4.5)
    # Strictly-earlier historical baseline for T3 is median([100, 300]) = 200.
    assert f.loc["T3", "sender_prior_median_outgoing_amount"] == pytest.approx(200)
    assert f.loc["T3", "sender_historical_prior_count"] == 2
    assert pd.isna(f.loc["T1", "sender_prior_median_outgoing_amount"])
    assert f.loc["T1", "sender_baseline_confidence"] == pytest.approx(1.0)


def test_single_history_baseline_uses_reduced_confidence():
    rows = [
        make_row("T1", timestamp="2026-12-01 10:00:00", sender="S", receiver="R1", amount=100),
        make_row("T2", timestamp="2026-12-01 11:00:00", sender="S", receiver="R2", amount=900),
    ]
    f = _features(rows).set_index("transaction_id")
    assert f.loc["T2", "amount_deviation_ratio"] == pytest.approx(9.0)
    assert f.loc["T2", "sender_baseline_confidence"] == pytest.approx(0.55)
    assert f.loc["T2", "amount_baseline_method"] == "leave_one_out_median_single_history"


def test_self_transfer_excluded_from_flow_and_baseline_features():
    rows = [
        make_row("S1", timestamp="2026-12-01 02:00:00", sender="S", receiver="S", amount=500000),
        make_row("T1", timestamp="2026-12-01 10:00:00", sender="A", receiver="B", amount=10000),
    ]
    f = _features(rows).set_index("transaction_id")
    assert bool(f.loc["S1", "is_self_transfer"]) is True
    assert bool(f.loc["S1", "is_nighttime"]) is False
    assert int(f.loc["S1", "rapid_outgoing_count_window"]) == 0
    assert f.loc["S1", "fast_forward_severity"] == pytest.approx(0.0)
    assert f.loc["S1", "layering_similarity_severity"] == pytest.approx(0.0)
    assert f.loc["S1", "amount_deviation_ratio"] == pytest.approx(1.0)
    tx = normalized_df(rows)
    accounts = calculate_account_features(tx, f.reset_index()).set_index("account")
    assert int(accounts.loc["S", "self_transfer_count"]) == 1
    assert accounts.loc["S", "total_received"] == pytest.approx(0.0)
    assert accounts.loc["S", "total_sent"] == pytest.approx(0.0)
    assert accounts.loc["S", "forwarded_volume_ratio"] == pytest.approx(0.0)


def test_identical_timestamp_transfers_not_sequential_forwarding():
    rows = [
        make_row("T1", timestamp="2026-12-01 10:00:00", sender="A", receiver="B", amount=100000),
        make_row("T2", timestamp="2026-12-01 10:00:00", sender="B", receiver="C", amount=95000),
    ]
    f = _features(rows).set_index("transaction_id")
    assert f.loc["T1", "fast_forward_severity"] == pytest.approx(0.0)
    assert f.loc["T2", "fast_forward_severity"] == pytest.approx(0.0)
    assert bool(f.loc["T1", "is_layering_match"]) is False
    assert bool(f.loc["T2", "is_layering_match"]) is False


def test_fifo_matching_caps_double_counted_forwarding_amounts():
    rows = [
        make_row("T1", timestamp="2026-12-01 10:00:00", sender="A", receiver="B", amount=100000),
        make_row("T2", timestamp="2026-12-01 10:10:00", sender="B", receiver="C", amount=80000),
        make_row("T3", timestamp="2026-12-01 10:20:00", sender="B", receiver="D", amount=80000),
    ]
    f = _features(rows).set_index("transaction_id")
    # Only 100k flowed in, so matched forwarding cannot exceed 100k even though
    # the two outflows total 160k; receiver T1 ratio is capped at 1.0.
    assert f.loc["T1", "receiver_forwarded_amount"] == pytest.approx(100000)
    assert f.loc["T1", "receiver_forwarded_ratio"] == pytest.approx(1.0)
    tx = normalized_df(rows)
    accounts = calculate_account_features(tx, f.reset_index()).set_index("account")
    assert accounts.loc["B", "forwarded_matched_amount"] == pytest.approx(100000)
    assert accounts.loc["B", "forwarded_volume_ratio"] == pytest.approx(1.0)
    assert accounts.loc["B", "pass_through_ratio"] == pytest.approx(1.0)


def test_night_end_hour_24_covers_configured_window_endpoint():
    from core.config import DEFAULT_CONFIG
    import dataclasses

    config = dataclasses.replace(DEFAULT_CONFIG, night_start_hour=0, night_end_hour=24)
    rows = [
        make_row("N1", timestamp="2026-12-01 02:00:00", sender="A", receiver="B", amount=100),
        make_row("N2", timestamp="2026-12-01 13:00:00", sender="C", receiver="D", amount=100),
    ]
    f = _features(rows, config=config).set_index("transaction_id")
    assert bool(f.loc["N1", "is_nighttime"]) is True
    assert bool(f.loc["N2", "is_nighttime"]) is True
    config2 = dataclasses.replace(DEFAULT_CONFIG, night_start_hour=22, night_end_hour=24)
    rows2 = [
        make_row("N3", timestamp="2026-12-01 23:00:00", sender="A", receiver="B", amount=100),
        make_row("N4", timestamp="2026-12-01 01:00:00", sender="C", receiver="D", amount=100),
    ]
    f2 = _features(rows2, config=config2).set_index("transaction_id")
    assert bool(f2.loc["N3", "is_nighttime"]) is True
    assert bool(f2.loc["N4", "is_nighttime"]) is False
