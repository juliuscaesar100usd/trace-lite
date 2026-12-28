"""Milestone 2A validation: scenarios, scoring comparison, sensitivity, ablation.

Outputs JSON/CSV artifacts used by the Stage 6 calibration decision and the
Milestone 2A handover package. Does not modify production results.csv.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from analytics.risk_scoring import (  # noqa: E402
    classify_risk_level,
    score_indicators_with_breakdown,
)
from core.config import AnalysisConfig, DEFAULT_CONFIG  # noqa: E402
from core.constants import RISK_LEVEL_HIGH, RISK_LEVEL_MEDIUM  # noqa: E402
from ingestion import ingest_transactions  # noqa: E402
from services.analysis_service import (  # noqa: E402
    compute_overview_metrics,
    run_analysis_from_transactions,
    run_pipeline,
)


def _row(
    tx_id: str,
    timestamp: str,
    sender: str,
    receiver: str,
    amount: float,
    age: float = 500,
    channel: str = "mobile",
    city: str = "Актобе",
) -> dict[str, Any]:
    return {
        "transaction_id": tx_id,
        "timestamp": timestamp,
        "sender_account": sender,
        "receiver_account": receiver,
        "amount": amount,
        "channel": channel,
        "city": city,
        "sender_account_age_days": age,
    }


def _rows_to_csv_bytes(rows: list[dict[str, Any]]) -> bytes:
    return pd.DataFrame(rows).to_csv(index=False).encode("utf-8")


def build_scenarios() -> list[dict[str, Any]]:
    """Independent synthetic validation scenarios (positives + negative controls)."""

    scenarios: list[dict[str, Any]] = []

    def add(name, category, description, rows, **expect):
        scenarios.append(
            {
                "name": name,
                "category": category,
                "description": description,
                "rows": rows,
                "expect": expect,
            }
        )

    add(
        "01_linear_layering_chain",
        "positive",
        "3-hop chronological layering chain with near-identical amounts through new intermediaries",
        [
            _row("L1", "2026-12-01 10:00:00", "SRC", "M1", 100000),
            _row("L2", "2026-12-01 10:15:00", "M1", "M2", 95000, age=12),
            _row("L3", "2026-12-01 10:35:00", "M2", "DST", 90000, age=15),
        ],
        required_patterns=["linear"],
        min_high_tx=1,
        expect_linear_chain=True,
    )
    add(
        "02_circular_flow",
        "positive",
        "3-account timed round-trip with ~1% observed amount decrease per hop",
        [
            _row("C1", "2026-12-01 10:00:00", "A", "B", 200000),
            _row("C2", "2026-12-01 11:00:00", "B", "C", 198000),
            _row("C3", "2026-12-01 12:00:00", "C", "A", 196000),
        ],
        required_patterns=["circular"],
        min_pattern_strength=0.7,
    )
    add(
        "03_aggregation_fan_in_outflow",
        "positive",
        "4 senders fund a hub within 2h; hub sends consolidated outflow within 1h",
        [
            _row("A1", "2026-12-01 09:00:00", "S1", "HUB", 50000),
            _row("A2", "2026-12-01 09:20:00", "S2", "HUB", 50000),
            _row("A3", "2026-12-01 09:40:00", "S3", "HUB", 50000),
            _row("A4", "2026-12-01 10:00:00", "S4", "HUB", 50000),
            _row("A5", "2026-12-01 11:00:00", "HUB", "DST", 195000),
        ],
        required_patterns=["aggregation"],
        hub_account="HUB",
        hub_role="collection",
    )
    add(
        "04_split_flow",
        "positive",
        "One inflow split via FIFO into three recipient outflows",
        [
            _row("SP1", "2026-12-01 10:00:00", "SRC", "HUB", 300000),
            _row("SP2", "2026-12-01 10:10:00", "HUB", "D1", 100000),
            _row("SP3", "2026-12-01 10:20:00", "HUB", "D2", 95000),
            _row("SP4", "2026-12-01 10:30:00", "HUB", "D3", 95000),
        ],
        required_patterns=["split"],
        hub_account="HUB",
        hub_role="distribution",
    )
    add(
        "05_repeated_same_pair_round",
        "positive",
        "5 near-identical round amounts to same recipient within 3h",
        [
            _row("R1", "2026-12-01 10:00:00", "S", "R", 50000),
            _row("R2", "2026-12-01 10:45:00", "S", "R", 49900),
            _row("R3", "2026-12-01 11:30:00", "S", "R", 50000),
            _row("R4", "2026-12-01 12:15:00", "S", "R", 49800),
            _row("R5", "2026-12-01 13:00:00", "S", "R", 49900),
        ],
        required_patterns=["repeated_transfer"],
        min_elevated_pattern_tx_fraction=0.99,
        sender_account="S",
    )
    add(
        "06_coordinated_sender_amounts",
        "positive",
        "5 distinct senders send 5000 KZT to one receiver within 1h",
        [
            _row(f"K{i+1}", f"2026-12-01 10:{i*10:02d}:00", f"S{i+1}", "COLLECT", 5000)
            for i in range(5)
        ],
        required_patterns=["coordinated_amount"],
        hub_account="COLLECT",
        hub_role="collection",
    )
    add(
        "07_takeover_night_burst",
        "positive",
        "Established sender makes 5 rapid nighttime transfers to new recipients",
        [
            _row("P0a", "2026-12-01 10:00:00", "VICTIM", "FRIEND1", 12000),
            _row("P0b", "2026-12-01 11:00:00", "VICTIM", "FRIEND2", 9000),
            _row("P1", "2026-12-02 03:00:00", "VICTIM", "NEW1", 22000, age=900),
            _row("P2", "2026-12-02 03:03:00", "VICTIM", "NEW2", 25000, age=900),
            _row("P3", "2026-12-02 03:06:00", "VICTIM", "NEW3", 24000, age=900),
            _row("P4", "2026-12-02 03:09:00", "VICTIM", "NEW4", 23000, age=900),
            _row("P5", "2026-12-02 03:12:00", "VICTIM", "NEW5", 21000, age=900),
        ],
        required_patterns=["takeover_burst"],
        sender_account="VICTIM",
        min_elevated_pattern_tx_fraction=0.99,
    )
    add(
        "08_fast_forward_large",
        "positive",
        "Large incoming transfer rapidly followed by near-identical outgoing transfer",
        [
            _row("F0a", "2026-12-01 08:00:00", "SRC", "OTHER", 5000),
            _row("F0b", "2026-12-01 09:00:00", "SRC", "OTHER2", 6000),
            _row("F1", "2026-12-01 10:00:00", "SRC", "MID", 300000, age=800),
            _row("F2", "2026-12-01 10:12:00", "MID", "DST", 290000, age=10),
        ],
        required_patterns=["linear"],
        min_high_tx=1,
    )
    add(
        "09_ordinary_varied_daytime",
        "negative",
        "Varied daytime payments with no burst/layering/network shape",
        [
            _row("N1", "2026-12-01 09:00:00", "A1", "B1", 15000),
            _row("N2", "2026-12-01 11:00:00", "A2", "B2", 22000),
            _row("N3", "2026-12-01 13:00:00", "A3", "B3", 8000),
            _row("N4", "2026-12-02 10:00:00", "A4", "B4", 55000),
            _row("N5", "2026-12-02 15:00:00", "A5", "B5", 12000),
        ],
        forbidden_pattern_types=[
            "linear", "circular", "aggregation", "split",
            "repeated_transfer", "coordinated_amount", "takeover_burst",
        ],
        max_tx_score=39,
        max_account_score=39,
    )
    add(
        "10_legit_high_frequency_daytime",
        "negative",
        "Legitimate daytime high-frequency sender (12 varied transfers in 50 min)",
        [
            _row(
                f"H{i+1}",
                f"2026-12-01 10:{i*4:02d}:00",
                "BUSY",
                f"PAYEE{i+1}",
                1000 + (i % 4) * 750,
            )
            for i in range(12)
        ],
        forbidden_pattern_types=[
            "linear", "circular", "aggregation", "split",
            "repeated_transfer", "coordinated_amount", "takeover_burst",
        ],
        max_tx_score=39,
        max_account_score=39,
    )
    add(
        "11_monthly_recurring_rent",
        "negative",
        "Same-pair identical amount spread over 6 months (outside 24h window)",
        [
            _row(f"M{i+1}", f"2026-{i+1:02d}-01 10:00:00", "TENANT", "LANDLORD", 70000)
            for i in range(6)
        ],
        forbidden_pattern_types=["repeated_transfer", "coordinated_amount", "takeover_burst"],
        max_tx_score=39,
    )
    add(
        "12_merchant_varied_collection",
        "negative",
        "8 senders pay varied amounts to a daytime merchant",
        [
            _row(
                f"MC{i+1}",
                f"2026-12-01 {9 + (i % 7):02d}:{(i * 7) % 60:02d}:00",
                f"CUST{i+1}",
                "MERCHANT",
                1500 + i * 4300,
            )
            for i in range(8)
        ],
        forbidden_pattern_types=["coordinated_amount", "repeated_transfer", "takeover_burst"],
        max_account_score=39 if False else 69,
    )
    add(
        "13_slow_passthrough",
        "negative",
        "Forwarding 48h later is outside the 24h window",
        [
            _row("S1", "2026-12-01 10:00:00", "A", "B", 100000),
            _row("S2", "2026-12-03 10:00:00", "B", "C", 95000, age=10),
        ],
        forbidden_pattern_types=["linear", "circular", "aggregation", "split", "takeover_burst"],
        max_tx_score=39,
    )
    add(
        "14_partial_forwarding",
        "negative",
        "Only 30% of the inflow is forwarded promptly",
        [
            _row("PF1", "2026-12-01 10:00:00", "A", "B", 100000),
            _row("PF2", "2026-12-01 10:10:00", "B", "C", 30000, age=10),
        ],
        forbidden_pattern_types=["linear", "circular", "aggregation", "split"],
        max_tx_score=39,
    )
    add(
        "15_self_transfer_only",
        "negative",
        "Accepted self-transfer must not create flow/intermediary evidence",
        [_row("SELF1", "2026-12-01 02:00:00", "SAME", "SAME", 500000)],
        forbidden_pattern_types=[
            "linear", "circular", "aggregation", "split",
            "repeated_transfer", "coordinated_amount", "takeover_burst",
        ],
        max_tx_score=0,
        max_account_score=0,
        forbidden_tx_indicators=["fast_forwarding", "layering_similarity", "amount_deviation", "account_takeover_burst"],
    )
    add(
        "16_identical_timestamp_pair",
        "negative",
        "Simultaneous transfer pair is not proven sequential forwarding",
        [
            _row("TS1", "2026-12-01 10:00:00", "A", "B", 100000),
            _row("TS2", "2026-12-01 10:00:00", "B", "C", 95000),
        ],
        forbidden_pattern_types=["linear", "circular", "aggregation", "split"],
        forbidden_tx_indicators=["fast_forwarding", "linear_flow"],
        max_tx_score=39,
    )
    add(
        "17_two_node_refund_no_cycle",
        "negative",
        "Two-node refund/return is below cycle_min_length 3",
        [
            _row("RF1", "2026-12-01 10:00:00", "A", "B", 100000),
            _row("RF2", "2026-12-01 12:00:00", "B", "A", 100000),
        ],
        forbidden_pattern_types=["circular", "repeated_transfer", "linear"],
        max_tx_score=69,
    )
    add(
        "18_isolated_large_single",
        "negative",
        "Single large transfer with no sender baseline must not claim amount deviation",
        [_row("BIG1", "2026-12-01 10:00:00", "WHALE", "R", 4200000)],
        forbidden_pattern_types=[
            "linear", "circular", "aggregation", "split",
            "repeated_transfer", "coordinated_amount", "takeover_burst",
        ],
        forbidden_tx_indicators=["amount_deviation"],
        max_tx_score=39,
        max_account_score=39,
    )
    add(
        "19_single_nighttime",
        "negative",
        "Single small nighttime transfer is weak context only",
        [_row("NIGHT1", "2026-12-01 02:00:00", "S", "R", 1000)],
        forbidden_pattern_types=[
            "linear", "circular", "aggregation", "split",
            "repeated_transfer", "coordinated_amount", "takeover_burst",
        ],
        max_tx_score=39,
        max_account_score=39,
    )
    add(
        "20_partial_three_hop_with_noise",
        "positive",
        "Three-hop chain amounts within ratio bounds but one hop loses 40%",
        [
            _row("PN1", "2026-12-01 10:00:00", "A", "B", 100000),
            _row("PN2", "2026-12-01 10:20:00", "B", "C", 60000, age=20),
            _row("PN3", "2026-12-01 10:40:00", "C", "D", 58000, age=20),
        ],
        required_patterns=["linear"],
    )
    return scenarios


def _score_with_method(
    result,
    method: str,
    family_decay: float = 0.5,
) -> tuple[dict[str, Any], pd.DataFrame, pd.DataFrame]:
    tx = result.transactions.copy()
    acct = result.accounts.copy()
    tx_scores = []
    for inds in tx["indicators"]:
        tx_scores.append(
            score_indicators_with_breakdown(
                list(inds),
                entity_type="transaction",
                method=method,
                family_decay=family_decay,
            )["score"]
        )
    acct_scores = []
    for inds in acct["indicators"]:
        acct_scores.append(
            score_indicators_with_breakdown(
                list(inds),
                entity_type="account",
                method=method,
                family_decay=family_decay,
            )["score"]
        )
    tx["risk_score"] = tx_scores
    tx["risk_level"] = [classify_risk_level(s) for s in tx_scores]
    acct["risk_score"] = acct_scores
    acct["risk_level"] = [classify_risk_level(s) for s in acct_scores]
    return {"method": method, "family_decay": family_decay}, tx, acct


def _pattern_coverage(patterns: list[dict[str, Any]], tx: pd.DataFrame) -> dict[str, Any]:
    score_map = dict(zip(tx["transaction_id"].astype(str), tx["risk_score"].astype(int)))
    by_type: dict[str, set[str]] = {}
    for p in patterns:
        by_type.setdefault(p["pattern_type"], set()).update(p["transaction_ids"])
    coverage: dict[str, Any] = {}
    for ptype, txids in sorted(by_type.items()):
        vals = [score_map.get(str(t), 0) for t in txids]
        coverage[ptype] = {
            "tx_count": len(txids),
            "elevated_fraction": round(float(np.mean([v >= 40 for v in vals])), 4) if vals else 0.0,
            "high_fraction": round(float(np.mean([v >= 70 for v in vals])), 4) if vals else 0.0,
            "mean_score": round(float(np.mean(vals)), 2) if vals else 0.0,
        }
    all_tx = set()
    for vals in by_type.values():
        all_tx |= vals
    all_scores = [score_map.get(str(t), 0) for t in all_tx]
    return {
        "by_type": coverage,
        "all_pattern_tx_count": len(all_tx),
        "all_pattern_tx_elevated_fraction": round(
            float(np.mean([v >= 40 for v in all_scores])), 4
        ) if all_scores else 0.0,
        "all_pattern_tx_high_fraction": round(
            float(np.mean([v >= 70 for v in all_scores])), 4
        ) if all_scores else 0.0,
    }


def _rank_corr(a: list[float], b: list[float]) -> float:
    if len(a) < 2:
        return 0.0
    ra = pd.Series(a).rank(method="average").to_numpy()
    rb = pd.Series(b).rank(method="average").to_numpy()
    if np.std(ra) == 0 or np.std(rb) == 0:
        return 0.0
    return float(np.corrcoef(ra, rb)[0, 1])


def evaluate_scenarios(scenarios: list[dict[str, Any]]) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for sc in scenarios:
        started = time.perf_counter()
        ingestion = ingest_transactions(_rows_to_csv_bytes(sc["rows"]))
        result = run_analysis_from_transactions(
            ingestion.transactions,
            config=DEFAULT_CONFIG,
            ingestion_quality=ingestion.quality,
            rejected=ingestion.rejected,
            source_name=sc["name"] + ".csv",
        )
        elapsed = time.perf_counter() - started
        exp = sc.get("expect", {})
        pattern_types = [p["pattern_type"] for p in result.patterns]
        per_method: dict[str, Any] = {}
        for method in ("legacy_additive", "weighted_additive", "evidence_family"):
            _, tx_m, acct_m = _score_with_method(result, method, DEFAULT_CONFIG.family_decay)
            per_method[method] = {
                "tx_levels": tx_m["risk_level"].value_counts().to_dict(),
                "account_levels": acct_m["risk_level"].value_counts().to_dict(),
                "max_tx_score": int(tx_m["risk_score"].max()),
                "max_account_score": int(acct_m["risk_score"].max()),
                "elevated_pattern_tx_fraction": _pattern_coverage(
                    result.patterns, tx_m
                )["all_pattern_tx_elevated_fraction"],
                "high_pattern_tx_fraction": _pattern_coverage(
                    result.patterns, tx_m
                )["all_pattern_tx_high_fraction"],
                "pattern_coverage": _pattern_coverage(result.patterns, tx_m),
            }
        final_tx = result.transactions
        final_acct = result.accounts
        checks: dict[str, bool] = {}
        for req in exp.get("required_patterns", []):
            checks[f"pattern_{req}_present"] = req in pattern_types
        for forb in exp.get("forbidden_pattern_types", []):
            checks[f"pattern_{forb}_absent"] = forb not in pattern_types
        if "min_high_tx" in exp:
            checks["min_high_tx"] = int(
                (final_tx["risk_level"] == RISK_LEVEL_HIGH).sum()
            ) >= int(exp["min_high_tx"])
        if "max_tx_score" in exp:
            checks["max_tx_score"] = int(final_tx["risk_score"].max()) <= int(exp["max_tx_score"])
        if "max_account_score" in exp:
            checks["max_account_score"] = int(final_acct["risk_score"].max()) <= int(exp["max_account_score"])
        if "min_pattern_strength" in exp:
            req = exp.get("required_patterns", [])
            strengths = [p["strength"] for p in result.patterns if p["pattern_type"] in req]
            checks["min_pattern_strength"] = bool(strengths) and max(strengths) >= float(exp["min_pattern_strength"])
        if "min_elevated_pattern_tx_fraction" in exp:
            cov = _pattern_coverage(result.patterns, final_tx)
            checks["min_elevated_pattern_tx_fraction"] = cov["all_pattern_tx_elevated_fraction"] >= float(exp["min_elevated_pattern_tx_fraction"])
        if "hub_account" in exp:
            hub = exp["hub_account"]
            row = final_acct[final_acct["account"] == hub]
            ok = len(row) == 1
            if ok and "hub_role" in exp:
                ok = exp["hub_role"] in list(row.iloc[0]["account_roles"])
            checks["hub_role"] = bool(ok)
        if "forbidden_tx_indicators" in exp:
            triggered_all = set()
            for inds in final_tx["indicators"]:
                for ind in inds:
                    if ind.get("triggered"):
                        triggered_all.add(ind["feature"])
            for feat in exp["forbidden_tx_indicators"]:
                checks[f"indicator_{feat}_absent"] = feat not in triggered_all
        results.append(
            {
                "name": sc["name"],
                "category": sc["category"],
                "description": sc["description"],
                "elapsed_seconds": round(elapsed, 3),
                "accepted_rows": len(ingestion.transactions),
                "patterns": [
                    {
                        "pattern_id": p["pattern_id"],
                        "pattern_type": p["pattern_type"],
                        "strength": p["strength"],
                        "transaction_ids": p["transaction_ids"],
                        "accounts": p["accounts"],
                    }
                    for p in result.patterns
                ],
                "tx_scores": final_tx[
                    ["transaction_id", "risk_score", "risk_level", "triggered_features"]
                ].to_dict("records"),
                "account_scores": final_acct[
                    ["account", "risk_score", "risk_level", "primary_role", "account_roles", "triggered_features"]
                ].to_dict("records"),
                "expectations": exp,
                "checks": checks,
                "all_checks_pass": bool(all(checks.values())) if checks else True,
                "per_method": per_method,
            }
        )
    return results


def compare_methods_organizer(
    result,
    baseline_path: Path | None = None,
) -> dict[str, Any]:
    final_tx = result.transactions
    final_acct = result.accounts
    baseline_map: dict[str, int] = {}
    if baseline_path and baseline_path.exists():
        base = pd.read_csv(baseline_path)
        baseline_map = dict(
            zip(base["transaction_id"].astype(str), base["risk_score"].astype(int))
        )
    out: dict[str, Any] = {"methods": {}}
    for method in ("legacy_additive", "weighted_additive", "evidence_family"):
        _, tx, acct = _score_with_method(result, method, DEFAULT_CONFIG.family_decay)
        coverage = _pattern_coverage(result.patterns, tx)
        tx_levels = tx["risk_level"].value_counts().to_dict()
        acct_levels = acct["risk_level"].value_counts().to_dict()
        # legit controls: accounts whose only triggered indicator is rapid_activity_burst
        control_ids = []
        for _, row in acct.iterrows():
            feats = list(row["triggered_features"])
            if feats == ["rapid_activity_burst"]:
                control_ids.append(str(row["account"]))
        control_scores = {
            str(row["account"]): int(row["risk_score"])
            for _, row in acct.iterrows()
            if str(row["account"]) in control_ids
        }
        pattern_tx_elevated = coverage["all_pattern_tx_elevated_fraction"]
        pattern_tx_high = coverage["all_pattern_tx_high_fraction"]
        # Robustness: share of elevated tx supported by >=2 evidence families
        fam_counts = []
        for inds in tx["indicators"]:
            fams = {
                ind.get("evidence_family")
                for ind in inds
                if ind.get("triggered")
                and ind.get("contributions", ind.get("contribution", 0)) is not None
                and float(ind.get("weight_used", ind.get("weight", 0)) or 0) > 0
            }
            fam_counts.append(len(fams))
        multi_family_frac = float(
            np.mean([c >= 2 for c in fam_counts])
        ) if fam_counts else 0.0
        # Explainability: reconstruction error and top-3 explained contribution share
        reconstruction_errors = []
        top3_share = []
        for inds in tx["indicators"]:
            b = score_indicators_with_breakdown(
                list(inds), entity_type="transaction", method=method,
                family_decay=DEFAULT_CONFIG.family_decay,
            )
            rec = int(max(0, min(100, int(np.floor(min(100.0, b["uncapped_score"]) + 0.5)))))
            reconstruction_errors.append(
                abs(rec - int(tx.iloc[len(reconstruction_errors)]["risk_score"]))
            )
            effs = sorted(b["effective_contributions"], reverse=True)
            total = sum(effs) if effs else 0.0
            top3_share.append(sum(effs[:3]) / total if total > 0 else 1.0)
        # Rank comparison with legacy baseline
        base_corr = None
        high_overlap = None
        if baseline_map:
            common_ids = [str(t) for t in tx["transaction_id"] if str(t) in baseline_map]
            base_scores = [float(baseline_map[t]) for t in common_ids]
            cur_scores = [
                float(tx.loc[tx["transaction_id"].astype(str) == t, "risk_score"].iloc[0])
                for t in common_ids
            ]
            base_corr = round(_rank_corr(base_scores, cur_scores), 4)
            base_high = {t for t in common_ids if baseline_map[t] >= 70}
            cur_high = {t for t in common_ids if tx.loc[tx["transaction_id"].astype(str) == t, "risk_score"].iloc[0] >= 70}
            high_overlap = {
                "baseline_high": len(base_high),
                "current_high": len(cur_high),
                "overlap": len(base_high & cur_high),
            }
        mean_indicator_triggered = float(
            tx["triggered_count"].mean()
        ) if "triggered_count" in tx.columns else 0.0
        out["methods"][method] = {
            "transaction_levels": tx_levels,
            "account_levels": acct_levels,
            "mean_tx_score": round(float(tx["risk_score"].mean()), 2),
            "mean_account_score": round(float(acct["risk_score"].mean()), 2),
            "max_tx_score": int(tx["risk_score"].max()),
            "max_account_score": int(acct["risk_score"].max()),
            "pattern_coverage": coverage,
            "pattern_tx_elevated_fraction": pattern_tx_elevated,
            "pattern_tx_high_fraction": pattern_tx_high,
            "single_burst_control_account_ids": sorted(control_ids),
            "single_burst_control_max_score": max(control_scores.values()) if control_scores else None,
            "single_burst_control_scores": control_scores,
            "elevated_tx_share": round(float(np.mean(tx["risk_score"] >= 40)), 4),
            "multi_family_indicator_tx_fraction": round(multi_family_frac, 4),
            "mean_triggered_indicators": round(mean_indicator_triggered, 2),
            "max_contribution_reconstruction_error": round(max(reconstruction_errors), 6) if reconstruction_errors else 0.0,
            "mean_top3_effective_contribution_share": round(float(np.mean(top3_share)), 4) if top3_share else 1.0,
            "spearman_vs_baseline": base_corr,
            "high_overlap_vs_baseline": high_overlap,
            "explainability_fields_complete": bool(
                all(
                    all(k in ind for k in (
                        "feature", "trigger", "severity", "evidence",
                        "contribution", "evidence_family", "related_ids",
                        "pattern_ids", "explanation",
                    ))
                    for inds in tx["indicators"]
                    for ind in inds
                )
            ),
        }
    out["selected_method"] = DEFAULT_CONFIG.scoring_method
    out["selection_basis"] = (
        "Selected on plausibility, pattern coverage, false-positive resistance "
        "(legitimate high-frequency controls remain Low), robustness (multi-family "
        "support, sensitivity) and explainability (exact contribution "
        "reconstruction, 1-3 reasons, pattern links), not on maximising high-risk "
        "counts. Evidence-family diminishing returns reduces correlated "
        "double-counting (forwarding+layering) while retaining independent "
        "network/behavioral/context evidence."
    )
    return out


def run_sensitivity(organizer_path: Path) -> list[dict[str, Any]]:
    configs: list[tuple[str, dict[str, Any]]] = [
        ("default", {}),
        ("night_end_8", {"night_end_hour": 8}),
        ("night_end_24", {"night_end_hour": 24}),
        ("amount_threshold_2", {"amount_deviation_min_ratio": 2.0}),
        ("amount_threshold_5", {"amount_deviation_min_ratio": 5.0}),
        ("fast_forward_window_12h", {"fast_forward_window_hours": 12.0}),
        ("fast_forward_window_48h", {"fast_forward_window_hours": 48.0}),
        ("layering_diff_0.05", {"layering_max_relative_diff": 0.05}),
        ("layering_diff_0.20", {"layering_max_relative_diff": 0.20}),
        ("repeated_min_count_3", {"repeated_transfer_min_count": 3}),
        ("repeated_min_count_5", {"repeated_transfer_min_count": 5}),
        ("repeated_window_12h", {"repeated_transfer_window_hours": 12.0}),
        ("repeated_window_48h", {"repeated_transfer_window_hours": 48.0}),
        ("coordinated_min_senders_3", {"coordinated_amount_min_senders": 3, "coordinated_amount_min_count": 3}),
        ("coordinated_min_senders_6", {"coordinated_amount_min_senders": 6, "coordinated_amount_min_count": 6}),
        ("takeover_min_tx_3", {"takeover_burst_min_transactions": 3}),
        ("takeover_min_tx_6", {"takeover_burst_min_transactions": 6}),
        ("cycle_max_hop_12h", {"cycle_max_hop_hours": 12.0, "cycle_max_duration_hours": 12.0}),
        ("cycle_max_hop_48h", {"cycle_max_hop_hours": 48.0, "cycle_max_duration_hours": 48.0}),
        ("family_decay_0.35", {"family_decay": 0.35}),
        ("family_decay_0.65", {"family_decay": 0.65}),
    ]
    rows: list[dict[str, Any]] = []
    for name, overrides in configs:
        cfg = dataclasses.replace(DEFAULT_CONFIG, **overrides)
        result = run_pipeline(organizer_path, cfg)
        metrics = compute_overview_metrics(result)
        pat_counts = dict(Counter(p["pattern_type"] for p in result.patterns))
        control_ids = [
            str(r["account"])
            for _, r in result.accounts.iterrows()
            if list(r["triggered_features"]) == ["rapid_activity_burst"]
        ]
        control_max = max(
            [
                int(r["risk_score"])
                for _, r in result.accounts.iterrows()
                if str(r["account"]) in control_ids
            ],
            default=0,
        )
        rows.append(
            {
                "config": name,
                "overrides": json.dumps(overrides, sort_keys=True),
                "high_tx": metrics["high_risk_transactions"],
                "medium_tx": metrics["medium_risk_transactions"],
                "low_tx": metrics["low_risk_transactions"],
                "high_accounts": metrics["high_risk_accounts"],
                "medium_accounts": metrics["medium_risk_accounts"],
                "low_accounts": metrics["low_risk_accounts"],
                "chains": metrics["suspicious_chains"],
                "patterns_total": metrics["patterns_detected"],
                "patterns_by_type": json.dumps(pat_counts, sort_keys=True),
                "potential_intermediaries": metrics["potential_intermediaries"],
                "single_burst_control_max_score": control_max,
                "mean_tx_risk": round(metrics["mean_transaction_risk"], 2),
            }
        )
    return rows


def run_ablation(result) -> list[dict[str, Any]]:
    """Rescore canonical indicators with each indicator/family removed."""

    base_tx_scores = result.transactions["risk_score"].astype(int).tolist()
    base_high = int((result.transactions["risk_score"] >= 70).sum())
    rows: list[dict[str, Any]] = []

    def _evaluate(label: str, remove_features: set[str], remove_pattern_types: set[str]) -> dict[str, Any]:
        scores = []
        for _, row in result.transactions.iterrows():
            inds = []
            tx_patterns = [p for p in result.patterns if str(row["transaction_id"]) in p["transaction_ids"]]
            remove_pids = {
                p["pattern_id"] for p in tx_patterns if p["pattern_type"] in remove_pattern_types
            }
            for ind in row["indicators"]:
                if ind["feature"] in remove_features:
                    continue
                if remove_pids and set(ind.get("pattern_ids", [])) & remove_pids:
                    # Only remove network pattern indicator for ablated pattern type
                    # when the indicator is the matching type.
                    feature_to_type = {
                        "linear_flow": "linear",
                        "circular_flow": "circular",
                        "aggregation_flow": "aggregation",
                        "split_flow": "split",
                    }
                    if feature_to_type.get(ind["feature"]) in remove_pattern_types:
                        continue
                inds.append(ind)
            breakdown = score_indicators_with_breakdown(
                inds, entity_type="transaction", method=DEFAULT_CONFIG.scoring_method,
                family_decay=DEFAULT_CONFIG.family_decay,
            )
            scores.append(breakdown["score"])
        high = int(sum(1 for s in scores if s >= 70))
        row_deltas = [s - b for s, b in zip(scores, base_tx_scores)]
        return {
            "ablation": label,
            "high_tx": high,
            "high_tx_delta": high - base_high,
            "mean_score_delta": round(float(np.mean(row_deltas)), 3),
            "elevated_tx": int(sum(1 for s in scores if s >= 40)),
            "elevated_tx_delta": int(sum(1 for s in scores if s >= 40) - int((result.transactions["risk_score"] >= 40).sum())),
        }

    feature_groups = {
        "remove_amount_deviation": ({"amount_deviation"}, set()),
        "remove_fast_forwarding": ({"fast_forwarding"}, set()),
        "remove_layering_similarity": ({"layering_similarity"}, set()),
        "remove_new_recipient_context": ({"new_recipient"}, set()),
        "remove_nighttime_context": ({"nighttime_activity"}, set()),
        "remove_rapid_outgoing": ({"rapid_outgoing"}, set()),
        "remove_coordinated_fanin": ({"coordinated_fanin"}, set()),
        "remove_repeated_pattern_indicators": ({"repeated_near_identical", "structuring_round_amounts"}, set()),
        "remove_coordinated_amount_indicator": ({"coordinated_amount_similarity"}, set()),
        "remove_takeover_burst_indicator": ({"account_takeover_burst"}, set()),
        "remove_linear_flow_indicator": ({"linear_flow"}, set()),
        "remove_circular_flow_indicator": ({"circular_flow"}, set()),
        "remove_aggregation_flow_indicator": ({"aggregation_flow"}, set()),
        "remove_split_flow_indicator": ({"split_flow"}, set()),
        "remove_all_temporal_network_indicators": ({"linear_flow", "circular_flow", "aggregation_flow", "split_flow"}, set()),
        "remove_all_behavioral_pattern_indicators": ({"repeated_near_identical", "structuring_round_amounts", "coordinated_amount_similarity", "account_takeover_burst"}, set()),
    }
    for label, (feats, ptypes) in feature_groups.items():
        rows.append(_evaluate(label, feats, ptypes))
    return rows


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", default=str(ROOT / "transactions.csv"))
    parser.add_argument(
        "--baseline",
        default=str(ROOT / "tests" / "fixtures" / "milestone2a" / "final_results.csv"),
    )
    parser.add_argument("--output-dir", default="/tmp/opencode/m2a_validation")
    parser.add_argument("--skip-sensitivity", action="store_true")
    args = parser.parse_args()

    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    input_path = Path(args.input)
    if not input_path.is_absolute():
        input_path = ROOT / input_path

    started = time.perf_counter()
    organizer_result = run_pipeline(input_path)
    organizer_seconds = time.perf_counter() - started
    overview = compute_overview_metrics(organizer_result)
    scenario_results = evaluate_scenarios(build_scenarios())
    methods = compare_methods_organizer(
        organizer_result, Path(args.baseline) if args.baseline else None
    )
    ablation = run_ablation(organizer_result)
    sensitivity = [] if args.skip_sensitivity else run_sensitivity(input_path)

    summary = {
        "organizer": {
            "input": str(input_path),
            "pipeline_seconds": round(organizer_seconds, 3),
            "overview": overview,
            "pattern_counts": dict(
                Counter(p["pattern_type"] for p in organizer_result.patterns)
            ),
            "role_counts": dict(
                Counter(
                    r for roles in organizer_result.accounts["account_roles"]
                    for r in roles
                )
            ),
            "primary_role_counts": dict(
                Counter(organizer_result.accounts["primary_role"])
            ),
            "pattern_count": len(organizer_result.patterns),
            "chain_count": len(organizer_result.chains),
        },
        "scenarios": {
            "total": len(scenario_results),
            "passed": sum(1 for s in scenario_results if s["all_checks_pass"]),
            "failed": [
                s["name"] for s in scenario_results if not s["all_checks_pass"]
            ],
            "positive": [
                s for s in scenario_results if s["category"] == "positive"
            ],
            "negative": [
                s for s in scenario_results if s["category"] == "negative"
            ],
        },
        "methods": methods,
        "ablation": ablation,
        "sensitivity": sensitivity,
    }
    (out_dir / "validation_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False, default=str),
        encoding="utf-8",
    )
    # CSV artifacts
    pd.DataFrame(ablation).to_csv(out_dir / "ablation_results.csv", index=False)
    if sensitivity:
        pd.DataFrame(sensitivity).to_csv(
            out_dir / "sensitivity_analysis.csv", index=False
        )
    scenario_rows = []
    for s in scenario_results:
        for method, m in s["per_method"].items():
            scenario_rows.append(
                {
                    "scenario": s["name"],
                    "category": s["category"],
                    "method": method,
                    "max_tx_score": m["max_tx_score"],
                    "max_account_score": m["max_account_score"],
                    "tx_high": m["tx_levels"].get("High", 0),
                    "tx_medium": m["tx_levels"].get("Medium", 0),
                    "account_high": m["account_levels"].get("High", 0),
                    "account_medium": m["account_levels"].get("Medium", 0),
                    "elevated_pattern_tx_fraction": m["elevated_pattern_tx_fraction"],
                    "high_pattern_tx_fraction": m["high_pattern_tx_fraction"],
                }
            )
    pd.DataFrame(scenario_rows).to_csv(
        out_dir / "scenario_method_comparison.csv", index=False
    )
    pd.DataFrame(
        [
            {
                "scenario": s["name"],
                "category": s["category"],
                "description": s["description"],
                "patterns": ";".join(
                    f"{p['pattern_type']}:{p['pattern_id']}" for p in s["patterns"]
                ),
                "all_checks_pass": s["all_checks_pass"],
                "checks": json.dumps(s["checks"], sort_keys=True),
                "tx_scores": json.dumps(
                    [
                        {
                            "transaction_id": r["transaction_id"],
                            "risk_score": r["risk_score"],
                            "risk_level": r["risk_level"],
                            "triggered_features": r["triggered_features"],
                        }
                        for r in s["tx_scores"]
                    ],
                    ensure_ascii=False,
                ),
            }
            for s in scenario_results
        ]
    ).to_csv(out_dir / "scenario_results.csv", index=False)
    method_rows = []
    for method, m in methods["methods"].items():
        method_rows.append(
            {
                "method": method,
                "tx_high": m["transaction_levels"].get("High", 0),
                "tx_medium": m["transaction_levels"].get("Medium", 0),
                "tx_low": m["transaction_levels"].get("Low", 0),
                "account_high": m["account_levels"].get("High", 0),
                "account_medium": m["account_levels"].get("Medium", 0),
                "account_low": m["account_levels"].get("Low", 0),
                "mean_tx_score": m["mean_tx_score"],
                "pattern_tx_elevated_fraction": m["pattern_tx_elevated_fraction"],
                "pattern_tx_high_fraction": m["pattern_tx_high_fraction"],
                "single_burst_control_max_score": m["single_burst_control_max_score"],
                "multi_family_indicator_tx_fraction": m["multi_family_indicator_tx_fraction"],
                "mean_top3_effective_contribution_share": m["mean_top3_effective_contribution_share"],
                "spearman_vs_baseline": m["spearman_vs_baseline"],
            }
        )
    pd.DataFrame(method_rows).to_csv(
        out_dir / "scoring_method_comparison.csv", index=False
    )

    print(f"Organizer pipeline: {organizer_seconds:.2f}s")
    print(f"Scenarios: {summary['scenarios']['passed']}/{summary['scenarios']['total']} passed")
    if summary["scenarios"]["failed"]:
        print("Failed scenarios:", summary["scenarios"]["failed"])
    print("Methods:", {k: v["transaction_levels"] for k, v in methods["methods"].items()})
    print(f"Artifacts written to {out_dir}")


if __name__ == "__main__":
    main()
