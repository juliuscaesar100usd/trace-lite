"""Milestone 2A regression tests: patterns, temporal network, scoring, roles."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from analytics.explanations import (
    generate_account_explanations,
    generate_transaction_explanations,
)
from analytics.risk_scoring import (
    classify_risk_level,
    score_indicators_with_breakdown,
    score_from_indicators,
)
from core.config import DEFAULT_CONFIG
from core.constants import (
    ACCOUNT_ROLES,
    PATTERN_LIMITATIONS,
    PATTERN_TYPES,
    TEMPORAL_PATTERN_TYPES,
)
from conftest import make_row, normalized_df, rows_to_csv_bytes
from ingestion import ingest_transactions
from services.analysis_service import run_pipeline, run_analysis_from_transactions
from services.export_service import validate_results_csv


def _run(rows):
    ingestion = ingest_transactions(rows_to_csv_bytes(rows))
    return run_analysis_from_transactions(
        ingestion.transactions,
        config=DEFAULT_CONFIG,
        ingestion_quality=ingestion.quality,
        rejected=ingestion.rejected,
    )


def _pattern_types(result):
    return [p["pattern_type"] for p in result.patterns]


def test_linear_flow_pattern_schema_roles_and_chain_conversion():
    rows = [
        make_row("L1", timestamp="2026-12-01 10:00:00", sender="SRC", receiver="M1", amount=100000),
        make_row("L2", timestamp="2026-12-01 10:15:00", sender="M1", receiver="M2", amount=95000, age=12),
        make_row("L3", timestamp="2026-12-01 10:35:00", sender="M2", receiver="DST", amount=90000, age=15),
    ]
    result = _run(rows)
    linear = [p for p in result.patterns if p["pattern_type"] == "linear"]
    assert len(linear) == 1
    p = linear[0]
    required = {
        "pattern_id", "pattern_type", "accounts", "transaction_ids",
        "directed_relations", "timestamps", "amounts", "duration_minutes",
        "consistency", "strength", "roles", "explanation", "limitations", "overlap",
    }
    assert required.issubset(p.keys())
    assert p["pattern_id"].startswith("PAT-LIN-")
    assert p["accounts"] == ["SRC", "M1", "M2", "DST"]
    assert p["transaction_ids"] == ["L1", "L2", "L3"]
    assert p["roles"]["M1"] == ["intermediary"]
    assert p["roles"]["SRC"] == ["source"]
    assert p["roles"]["DST"] == ["destination"]
    assert p["limitations"] == PATTERN_LIMITATIONS["linear"]
    # Legacy chain view mirrors the linear pattern with hop evidence.
    assert len(result.chains) == 1
    chain = result.chains[0]
    assert chain["pattern_id"] == p["pattern_id"]
    assert chain["transaction_ids"] == ["L1", "L2", "L3"]
    assert chain["intermediary_accounts"] == ["M1", "M2"]
    assert "forwarded" in chain["explanation"].lower()
    assert len(chain["reasons"]) >= 2
    # Strong 3-hop chain reaches High under final scoring.
    assert (result.transactions["risk_score"] >= 70).any()


def test_circular_flow_detected_and_overlap_disclosed():
    rows = [
        make_row("C1", timestamp="2026-12-01 10:00:00", sender="A", receiver="B", amount=200000),
        make_row("C2", timestamp="2026-12-01 11:00:00", sender="B", receiver="C", amount=198000),
        make_row("C3", timestamp="2026-12-01 12:00:00", sender="C", receiver="A", amount=196000),
    ]
    result = _run(rows)
    circular = [p for p in result.patterns if p["pattern_type"] == "circular"]
    assert len(circular) == 1
    p = circular[0]
    assert p["pattern_id"].startswith("PAT-CIR-")
    assert p["accounts"] == ["A", "B", "C"]
    assert set(p["transaction_ids"]) == {"C1", "C2", "C3"}
    assert all(v == ["circular"] for v in p["roles"].values())
    assert p["consistency"]["retention_ratio"] == pytest.approx(0.98, abs=1e-6)
    assert p["strength"] >= 0.7
    # Overlap block is populated for patterns sharing transactions.
    for other in result.patterns:
        assert "pattern_ids" in other["overlap"]
        assert "shared_transaction_ids" in other["overlap"]


def test_aggregation_fan_in_outflow_uses_fifo_matching_and_collection_role():
    rows = [
        make_row("A1", timestamp="2026-12-01 09:00:00", sender="S1", receiver="HUB", amount=50000),
        make_row("A2", timestamp="2026-12-01 09:20:00", sender="S2", receiver="HUB", amount=50000),
        make_row("A3", timestamp="2026-12-01 09:40:00", sender="S3", receiver="HUB", amount=50000),
        make_row("A4", timestamp="2026-12-01 10:00:00", sender="S4", receiver="HUB", amount=50000),
        make_row("A5", timestamp="2026-12-01 11:00:00", sender="HUB", receiver="DST", amount=195000),
    ]
    result = _run(rows)
    agg = [p for p in result.patterns if p["pattern_type"] == "aggregation"]
    assert len(agg) == 1
    p = agg[0]
    assert p["pattern_id"].startswith("PAT-AGG-")
    assert p["roles"]["HUB"] == ["collection"]
    ev = p["supporting_evidence"]
    assert ev["distinct_matched_senders"] >= 4
    assert ev["matched_inflow_amount"] <= 200000 + 1e-6
    assert ev["outflow_total_amount"] == pytest.approx(195000)
    assert len(ev["matched_flows"]) >= 1
    hub = result.accounts[result.accounts["account"] == "HUB"].iloc[0]
    assert "collection" in list(hub["account_roles"])
    assert hub["risk_score"] >= 40


def test_split_flow_detected_with_distribution_role():
    rows = [
        make_row("SP1", timestamp="2026-12-01 10:00:00", sender="SRC", receiver="HUB", amount=300000),
        make_row("SP2", timestamp="2026-12-01 10:10:00", sender="HUB", receiver="D1", amount=100000),
        make_row("SP3", timestamp="2026-12-01 10:20:00", sender="HUB", receiver="D2", amount=95000),
        make_row("SP4", timestamp="2026-12-01 10:30:00", sender="HUB", receiver="D3", amount=95000),
    ]
    result = _run(rows)
    split = [p for p in result.patterns if p["pattern_type"] == "split"]
    assert len(split) == 1
    p = split[0]
    assert p["pattern_id"].startswith("PAT-SPL-")
    assert p["roles"]["HUB"] == ["distribution"]
    assert p["supporting_evidence"]["distinct_recipients"] == 3
    assert p["supporting_evidence"]["forwarded_ratio"] >= 0.5
    hub = result.accounts[result.accounts["account"] == "HUB"].iloc[0]
    assert "distribution" in list(hub["account_roles"])


def test_repeated_near_identical_round_amounts_detected_and_scored():
    rows = [
        make_row("R1", timestamp="2026-12-01 10:00:00", sender="S", receiver="R", amount=50000),
        make_row("R2", timestamp="2026-12-01 10:45:00", sender="S", receiver="R", amount=49900),
        make_row("R3", timestamp="2026-12-01 11:30:00", sender="S", receiver="R", amount=50000),
        make_row("R4", timestamp="2026-12-01 12:15:00", sender="S", receiver="R", amount=49800),
        make_row("R5", timestamp="2026-12-01 13:00:00", sender="S", receiver="R", amount=49900),
    ]
    result = _run(rows)
    rep = [p for p in result.patterns if p["pattern_type"] == "repeated_transfer"]
    assert len(rep) == 1
    assert rep[0]["supporting_evidence"]["transfer_count"] == 5
    assert rep[0]["supporting_evidence"]["near_round_amounts"] is True
    burst = result.transactions[result.transactions["transaction_id"].isin(["R1", "R2", "R3", "R4", "R5"])]
    assert (burst["risk_score"] >= 40).all()
    assert all("repeated_near_identical" in list(x) for x in burst["triggered_features"])
    assert any("structuring_round_amounts" in list(x) for x in burst["triggered_features"])
    sender = result.accounts[result.accounts["account"] == "S"].iloc[0]
    assert "repeated_transfer_activity" in list(sender["triggered_features"])
    assert "structuring_round_activity" in list(sender["triggered_features"])
    assert sender["risk_score"] >= 40


def test_coordinated_multi_sender_amount_similarity_detected():
    rows = [
        make_row(f"K{i+1}", f"2026-12-01 10:{i*10:02d}:00", f"S{i+1}", "COLLECT", 5000)
        for i in range(5)
    ]
    result = _run(rows)
    cam = [p for p in result.patterns if p["pattern_type"] == "coordinated_amount"]
    assert len(cam) == 1
    p = cam[0]
    assert p["roles"]["COLLECT"] == ["collection"]
    assert p["supporting_evidence"]["distinct_senders"] == 5
    collector = result.accounts[result.accounts["account"] == "COLLECT"].iloc[0]
    assert "collection" in list(collector["account_roles"])
    assert "coordinated_amount_collection" in list(collector["triggered_features"])
    assert collector["risk_score"] >= 40


def test_takeover_night_burst_detected_and_not_proof_wording():
    rows = [
        make_row("P0a", timestamp="2026-12-01 10:00:00", sender="VICTIM", receiver="FRIEND1", amount=12000),
        make_row("P0b", timestamp="2026-12-01 11:00:00", sender="VICTIM", receiver="FRIEND2", amount=9000),
        make_row("P1", timestamp="2026-12-02 03:00:00", sender="VICTIM", receiver="NEW1", amount=22000, age=900),
        make_row("P2", timestamp="2026-12-02 03:03:00", sender="VICTIM", receiver="NEW2", amount=25000, age=900),
        make_row("P3", timestamp="2026-12-02 03:06:00", sender="VICTIM", receiver="NEW3", amount=24000, age=900),
        make_row("P4", timestamp="2026-12-02 03:09:00", sender="VICTIM", receiver="NEW4", amount=23000, age=900),
        make_row("P5", timestamp="2026-12-02 03:12:00", sender="VICTIM", receiver="NEW5", amount=21000, age=900),
    ]
    result = _run(rows)
    tob = [p for p in result.patterns if p["pattern_type"] == "takeover_burst"]
    assert len(tob) == 1
    p = tob[0]
    assert p["supporting_evidence"]["transfer_count"] == 5
    assert p["supporting_evidence"]["night_fraction"] >= 0.5
    assert "not proof" in p["explanation"].lower()
    burst_tx = result.transactions[result.transactions["transaction_id"].isin(["P1", "P2", "P3", "P4", "P5"])]
    assert (burst_tx["risk_score"] >= 40).all()
    acct = result.accounts[result.accounts["account"] == "VICTIM"].iloc[0]
    assert "account_takeover_burst" in list(acct["triggered_features"])


def test_negative_controls_do_not_create_patterns_or_high_scores():
    negative_sets = {
        "monthly_rent": [
            make_row(f"M{i+1}", f"2026-{i+1:02d}-01 10:00:00", "TENANT", "LANDLORD", 70000)
            for i in range(6)
        ],
        "slow_passthrough": [
            make_row("S1", "2026-12-01 10:00:00", "A", "B", 100000),
            make_row("S2", "2026-12-03 10:00:00", "B", "C", 95000, age=10),
        ],
        "partial_forwarding": [
            make_row("PF1", "2026-12-01 10:00:00", "A", "B", 100000),
            make_row("PF2", "2026-12-01 10:10:00", "B", "C", 30000, age=10),
        ],
        "identical_timestamps": [
            make_row("TS1", "2026-12-01 10:00:00", "A", "B", 100000),
            make_row("TS2", "2026-12-01 10:00:00", "B", "C", 95000),
        ],
        "two_node_refund": [
            make_row("RF1", "2026-12-01 10:00:00", "A", "B", 100000),
            make_row("RF2", "2026-12-01 12:00:00", "B", "A", 100000),
        ],
        "isolated_large": [
            make_row("BIG1", "2026-12-01 10:00:00", "WHALE", "R", 4200000),
        ],
        "self_transfer": [
            make_row("SELF1", "2026-12-01 02:00:00", "SAME", "SAME", 500000),
        ],
    }
    for name, rows in negative_sets.items():
        result = _run(rows)
        types = _pattern_types(result)
        if name in {"monthly_rent"}:
            assert "repeated_transfer" not in types
        if name in {"slow_passthrough", "partial_forwarding", "identical_timestamps"}:
            assert "linear" not in types
        if name in {"two_node_refund"}:
            assert "circular" not in types
        if name in {"isolated_large", "self_transfer"}:
            for ptype in TEMPORAL_PATTERN_TYPES:
                assert ptype not in types
        if name == "self_transfer":
            assert result.transactions.iloc[0]["risk_score"] == 0
            assert result.accounts.iloc[0]["risk_score"] == 0
        else:
            assert result.transactions["risk_level"].eq("High").sum() == 0, name
        if name == "isolated_large":
            feats = set(result.transactions.iloc[0]["triggered_features"])
            assert "amount_deviation" not in feats


def test_legit_high_frequency_daytime_account_stays_low():
    rows = [
        make_row(
            f"H{i+1}",
            f"2026-12-01 10:{i*4:02d}:00",
            "BUSY",
            f"PAYEE{i+1}",
            1000 + (i % 4) * 750,
        )
        for i in range(12)
    ]
    result = _run(rows)
    assert result.transactions["risk_level"].eq("High").sum() == 0
    assert result.transactions["risk_score"].max() < 40
    busy = result.accounts[result.accounts["account"] == "BUSY"].iloc[0]
    assert busy["risk_level"] == "Low"
    assert _pattern_types(result) == []


def test_row_order_invariance_on_organizer_shuffled(organizer_path, organizer_result):
    raw = pd.read_csv(organizer_path, dtype=str)
    shuffled = raw.sample(frac=1.0, random_state=42)
    shuffled_bytes = shuffled.to_csv(index=False).encode("utf-8")
    shuffled_result = run_pipeline(shuffled_bytes)
    tx1 = organizer_result.transactions.set_index("transaction_id").sort_index()
    tx2 = shuffled_result.transactions.set_index("transaction_id").sort_index()
    assert (tx1["risk_score"].astype(int) == tx2["risk_score"].astype(int)).all()
    for col in (
        "is_nighttime", "is_new_recipient", "is_fast_forward", "is_funded_forward",
        "is_receiver_forwarded", "is_layering_match", "is_coordinated_fanin",
        "repeated_transfer_severity", "coordinated_amount_severity",
        "takeover_burst_severity",
    ):
        assert (tx1[col].fillna(-1) == tx2[col].fillna(-1)).all(), col
    a1 = organizer_result.accounts.set_index("account").sort_index()
    a2 = shuffled_result.accounts.set_index("account").sort_index()
    assert (a1["risk_score"].astype(int) == a2["risk_score"].astype(int)).all()
    assert (a1["primary_role"] == a2["primary_role"]).all()
    assert [c["transaction_ids"] for c in organizer_result.chains] == [
        c["transaction_ids"] for c in shuffled_result.chains
    ]
    assert [
        (p["pattern_id"], p["transaction_ids"]) for p in organizer_result.patterns
    ] == [
        (p["pattern_id"], p["transaction_ids"]) for p in shuffled_result.patterns
    ]


def test_scoring_contribution_reconstruction_and_family_diminishing(organizer_result):
    for _, row in organizer_result.transactions.iterrows():
        triggered = [ind for ind in row["indicators"] if ind["triggered"]]
        eff_sum = sum(float(ind["effective_contribution"]) for ind in triggered)
        expected = min(100, int(np.floor(eff_sum + 0.5)))
        assert expected == int(row["risk_score"])
        assert abs(sum(float(ind["contribution"]) for ind in triggered) - eff_sum) < 0.1
        for ind in triggered:
            assert ind["evidence_family"]
            assert ind["trigger"].strip()
            assert "related_ids" in ind and isinstance(ind["related_ids"], list)
            assert "pattern_ids" in ind and isinstance(ind["pattern_ids"], list)
        assert classify_risk_level(row["risk_score"]) == row["risk_level"]
    # Family diminishing returns reduce correlated same-family stacking.
    fake = [
        {"feature": "fast_forwarding", "triggered": True, "severity": 1.0, "weight": 34, "evidence": {}, "evidence_family": "flow_dynamics"},
        {"feature": "layering_similarity", "triggered": True, "severity": 1.0, "weight": 26, "evidence": {}, "evidence_family": "flow_dynamics"},
    ]
    additive = score_indicators_with_breakdown(fake, "transaction", method="weighted_additive")
    family = score_indicators_with_breakdown(fake, "transaction", method="evidence_family", family_decay=0.5)
    assert additive["score"] == 60
    assert family["score"] == 47  # 34 + 0.5*26 = 47
    assert score_from_indicators(fake + [{"feature": "x", "triggered": True, "severity": 0.5, "weight": 20}]) == 70


def test_organizer_pattern_coverage_roles_and_legit_controls(organizer_result):
    result = organizer_result
    types = set(_pattern_types(result))
    assert {
        "linear", "circular", "aggregation", "split",
        "repeated_transfer", "coordinated_amount", "takeover_burst",
    }.issubset(types)
    assert len(result.chains) >= 10
    tx_ids = set(result.transactions["transaction_id"].astype(str))
    account_ids = set(result.accounts["account"].astype(str))
    for p in result.patterns:
        assert p["pattern_id"].startswith("PAT-")
        assert p["pattern_type"] in PATTERN_TYPES
        assert set(p["transaction_ids"]).issubset(tx_ids)
        assert set(p["accounts"]).issubset(account_ids)
        assert 0.0 <= p["strength"] <= 1.0
        assert p["limitations"].strip()
        for acct, roles in p["roles"].items():
            assert set(roles).issubset(ACCOUNT_ROLES)
        assert p["explanation"].strip()
        assert p["overlap"]["pattern_ids"] == sorted(set(p["overlap"]["pattern_ids"]))
        # JSON serializable export contract.
        json.dumps(p, default=str)
    # Every account receives a valid role from the vocabulary.
    for roles, primary in zip(result.accounts["account_roles"], result.accounts["primary_role"]):
        assert len(roles) >= 1
        assert set(roles).issubset(ACCOUNT_ROLES)
        assert primary in ACCOUNT_ROLES
    # Accounts whose only triggered indicator is rapid_activity_burst (legit
    # high-frequency controls) remain Low; exposure context alone cannot raise
    # an account to High.
    single_burst = result.accounts[
        result.accounts["triggered_features"].map(lambda x: list(x) == ["rapid_activity_burst"])
    ]
    assert len(single_burst) >= 1
    assert (single_burst["risk_level"] == "Low").all()
    exposure_only = result.accounts[
        result.accounts["triggered_features"].map(lambda x: list(x) == ["transaction_risk_exposure"])
    ]
    assert (exposure_only["risk_score"] < 40).all()
    for _, row in result.accounts.iterrows():
        for ind in row["indicators"]:
            if ind["feature"] == "transaction_risk_exposure" and ind["triggered"]:
                assert float(ind["contribution"]) <= 4.0 + 1e-6


def test_explanations_include_structured_evidence_and_pattern_links(organizer_result):
    result = organizer_result
    for _, row in result.transactions.iterrows():
        reasons = list(row["reasons"])
        assert 1 <= len(reasons) <= 3
        assert len(row["explanation"]) > 15
        for ind in row["indicators"]:
            for key in (
                "feature", "trigger", "severity", "evidence", "contribution",
                "evidence_family", "related_ids", "pattern_ids", "explanation",
            ):
                assert key in ind
    pattern_tx = next(
        p for p in result.patterns if p["pattern_type"] == "circular"
    )
    tx_id = pattern_tx["transaction_ids"][0]
    tx_row = result.transactions[result.transactions["transaction_id"] == tx_id].iloc[0]
    assert pattern_tx["pattern_id"] in list(tx_row["pattern_ids"])
    joined = " ".join(list(tx_row["reasons"]))
    assert pattern_tx["pattern_id"] in joined
    assert "proof" in joined.lower()
    for _, row in result.accounts.iterrows():
        reasons = list(row["reasons"])
        assert 1 <= len(reasons) <= 3
        assert isinstance(row["account_roles"], list) and len(row["account_roles"]) >= 1
    forbidden = ["confirmed fraud", "guilty", "criminal account", "proven fraud"]
    for _, row in pd.concat([result.transactions[["explanation"]], result.accounts[["explanation"]]]).iterrows():
        low = str(row["explanation"]).lower()
        for phrase in forbidden:
            assert phrase not in low


def test_ui_app_defaults_to_organizer_dataset_and_all_pages_run(organizer_path):
    from streamlit.testing.v1 import AppTest
    from pathlib import Path

    repo_root = Path(__file__).resolve().parents[1]
    at = AppTest.from_file(str(repo_root / "app.py"), default_timeout=180)
    at.run()
    assert len(at.exception) == 0, [e.message for e in at.exception]
    sidebar_text = " ".join(
        str(getattr(m, "value", m)) for m in at.markdown
    )
    assert "Organizer dataset (default)" in sidebar_text
    for page in [
        "Overview",
        "Transaction Analysis",
        "Account Investigation",
        "Network Analysis",
        "Export",
    ]:
        at.radio(key="nav_page").set_value(page).run()
        assert len(at.exception) == 0, (
            page,
            [e.message for e in at.exception],
        )
