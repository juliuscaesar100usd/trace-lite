"""Risk scoring, calibration, determinism and explanation tests."""

from __future__ import annotations

import pandas as pd
import pytest

from analytics.anomaly_detection import (
    detect_transaction_anomalies,
    detect_account_anomalies,
)
from analytics.explanations import (
    generate_account_explanations,
    generate_transaction_explanations,
)
from analytics.risk_scoring import (
    calculate_account_risk,
    calculate_transaction_risk,
    classify_risk_level,
    score_from_indicators,
)
from analytics.transaction_features import calculate_transaction_features
from conftest import make_row, normalized_df
from core.constants import ACCOUNT_WEIGHTS, TRANSACTION_WEIGHTS
from services.analysis_service import run_analysis_from_transactions, run_pipeline


@pytest.mark.parametrize(
    "score,level",
    [
        (0, "Low"),
        (39, "Low"),
        (40, "Medium"),
        (69, "Medium"),
        (70, "High"),
        (100, "High"),
    ],
)
def test_risk_level_boundaries(score, level):
    assert classify_risk_level(score) == level


def test_risk_level_rejects_out_of_range_scores():
    with pytest.raises(ValueError):
        classify_risk_level(-1)
    with pytest.raises(ValueError):
        classify_risk_level(101)


def test_high_risk_requires_multiple_indicators_by_design():
    tx_weights = sorted(TRANSACTION_WEIGHTS.values(), reverse=True)
    acct_weights = sorted(ACCOUNT_WEIGHTS.values(), reverse=True)
    assert tx_weights[0] + tx_weights[1] < 70
    assert acct_weights[0] + acct_weights[1] < 70


def test_single_weak_indicator_never_produces_high_score():
    rows = [
        # Only nighttime: no other pattern (single sender outgoing, first recipient).
        make_row("T1", timestamp="2026-12-01 02:00:00", sender="S", receiver="R", amount=1000),
    ]
    tx = normalized_df(rows)
    scored = generate_transaction_explanations(
        detect_transaction_anomalies(calculate_transaction_features(tx))
    )
    scored["risk_score"] = scored["indicators"].map(
        lambda inds: calculate_transaction_risk({"indicators": inds})
    )
    row = scored.iloc[0]
    assert row["risk_score"] < 40
    # Only weak indicators fire (nighttime + trivial first-recipient context);
    # neither can push the transaction to Medium/High on its own.
    assert row["risk_score"] <= int(TRANSACTION_WEIGHTS["nighttime_activity"]) + 14
    assert "nighttime" in row["explanation"].lower()


def test_score_from_indicators_exact_and_clamped():
    indicators = [
        {"feature": "a", "triggered": True, "severity": 1.0, "weight": 40},
        {"feature": "b", "triggered": True, "severity": 0.5, "weight": 20},
        {"feature": "c", "triggered": False, "severity": 1.0, "weight": 100},
    ]
    assert score_from_indicators(indicators) == 50
    heavy = [{"feature": "x", "triggered": True, "severity": 1.0, "weight": 90}] * 2
    assert score_from_indicators(heavy) == 100
    assert score_from_indicators([]) == 0


def test_explanation_describes_triggered_feature_with_actual_evidence():
    rows = [
        make_row("T1", timestamp="2026-12-01 10:00:00", sender="S", receiver="R1", amount=100),
        make_row("T2", timestamp="2026-12-01 11:00:00", sender="S", receiver="R2", amount=100),
        make_row("T3", timestamp="2026-12-01 12:00:00", sender="S", receiver="R3", amount=900),
    ]
    tx = normalized_df(rows)
    scored = detect_transaction_anomalies(calculate_transaction_features(tx))
    explained = generate_transaction_explanations(scored)
    row = explained[explained["transaction_id"] == "T3"].iloc[0]
    assert 1 <= len(list(row["reasons"])) <= 3
    assert "9.0 times" in row["explanation"]
    assert "900 KZT" in row["explanation"] or "900" in row["explanation"]
    assert "median" in row["explanation"].lower()
    ind = next(i for i in row["indicators"] if i["feature"] == "amount_deviation")
    assert ind["triggered"] is True
    assert ind["evidence"]["deviation_ratio"] == pytest.approx(9.0)
    assert ind["evidence"]["transaction_amount"] == pytest.approx(900)


def test_every_transaction_and_account_has_1_to_3_reasons_and_ethical_language(sample_result):
    tx = sample_result.transactions
    accounts = sample_result.accounts
    forbidden = ["confirmed fraud", "criminal account", "guilty customer"]
    for reasons in list(tx["reasons"]) + list(accounts["reasons"]):
        assert 1 <= len(reasons) <= 3
        for reason in reasons:
            assert isinstance(reason, str) and len(reason) > 15
            lowered = reason.lower()
            for phrase in forbidden:
                assert phrase not in lowered
    for explanation in list(tx["explanation"]) + list(accounts["explanation"]):
        lowered = str(explanation).lower()
        for phrase in forbidden:
            assert phrase not in lowered


def test_scores_are_within_bounds_and_levels_consistent(sample_result):
    tx = sample_result.transactions
    accounts = sample_result.accounts
    assert tx["risk_score"].between(0, 100).all()
    assert accounts["risk_score"].between(0, 100).all()
    assert (tx["risk_score"].map(classify_risk_level) == tx["risk_level"]).all()
    assert (accounts["risk_score"].map(classify_risk_level) == accounts["risk_level"]).all()
    assert tx["risk_score"].dtype.kind in "iu"
    assert accounts["risk_score"].dtype.kind in "iu"


def test_deterministic_scoring_same_data_twice(sample_path):
    first = run_pipeline(sample_path)
    second = run_pipeline(sample_path)
    pd.testing.assert_frame_equal(
        first.transactions[["transaction_id", "risk_score", "risk_level"]],
        second.transactions[["transaction_id", "risk_score", "risk_level"]],
    )
    pd.testing.assert_frame_equal(
        first.accounts[["account", "risk_score", "risk_level"]],
        second.accounts[["account", "risk_score", "risk_level"]],
    )
    assert [c["transaction_ids"] for c in first.chains] == [
        c["transaction_ids"] for c in second.chains
    ]


def test_account_score_is_not_simply_max_transaction_score():
    rows = [
        make_row("T1", timestamp="2026-12-01 10:00:00", sender="A", receiver="B", amount=50000, age=10),
        make_row("T2", timestamp="2026-12-01 10:15:00", sender="B", receiver="C", amount=47500, age=10),
    ]
    tx = normalized_df(rows)
    result = run_analysis_from_transactions(tx)
    b = result.accounts[result.accounts["account"] == "B"].iloc[0]
    max_b_tx = result.transactions[
        (result.transactions["sender_account"] == "B")
        | (result.transactions["receiver_account"] == "B")
    ]["risk_score"].max()
    assert b["risk_score"] != max_b_tx
    assert any(i["feature"] == "intermediary_behavior" for i in b["indicators"])
    assert 1 <= len(b["reasons"]) <= 3


def test_suspicious_chain_transaction_reaches_high_with_multiple_indicators():
    rows = [
        # Sender has established baseline of 2 small transfers, then large night transfer to new mule.
        make_row("T1", timestamp="2026-12-01 10:00:00", sender="SRC", receiver="R1", amount=1000),
        make_row("T2", timestamp="2026-12-01 11:00:00", sender="SRC", receiver="R2", amount=1200),
        make_row("T3", timestamp="2026-12-02 02:00:00", sender="SRC", receiver="M1", amount=100000),
        make_row("T4", timestamp="2026-12-02 02:10:00", sender="M1", receiver="M2", amount=95000, age=10),
        make_row("T5", timestamp="2026-12-02 02:20:00", sender="M2", receiver="DST", amount=90000, age=10),
    ]
    result = run_analysis_from_transactions(normalized_df(rows))
    t3 = result.transactions[result.transactions["transaction_id"] == "T3"].iloc[0]
    assert t3["triggered_count"] >= 3
    assert t3["risk_score"] >= 70
    assert t3["risk_level"] == "High"
