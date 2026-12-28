"""Milestone 2B expanded adversarial/ambiguity diagnostics.

Challenges existing heuristic assumptions with legitimate-looking scenarios:
merchant equal-amount collections, same-day installments, payroll batches,
circular settlement/refunds, amount-matched unrelated transfers, sparse-history
accounts and overlapping aggregation/split flows. Reports detected patterns,
scores, High-risk counts, potential false-positive mechanisms and remaining
ambiguity. Does not recalibrate production scores or modify official artifacts.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.config import DEFAULT_CONFIG
from ingestion import ingest_transactions
from services.analysis_service import run_analysis_from_transactions


def _row(tx_id, ts, sender, receiver, amount, age=500, channel="mobile", city="Актобе"):
    return {
        "transaction_id": tx_id,
        "timestamp": ts,
        "sender_account": sender,
        "receiver_account": receiver,
        "amount": amount,
        "channel": channel,
        "city": city,
        "sender_account_age_days": age,
    }


def build_m2b_scenarios() -> list[dict[str, Any]]:
    scenarios: list[dict[str, Any]] = []
    # 1. Legitimate equal-amount merchant collection
    scenarios.append(
        {
            "name": "m2b_01_merchant_equal_amount_collection",
            "description": "20 customers each pay equal 5,000 KZT to a daytime merchant within 5 hours.",
            "rows": [
                _row(f"MC{i+1:02d}", f"2026-12-01 {9 + (i // 4):02d}:{(i % 4) * 12:02d}:00", f"CUST{i+1:02d}", "MERCHANT", 5000)
                for i in range(20)
            ],
            "potential_false_positive_mechanisms": [
                "Coordinated-amount similarity pattern intended for smurfing can match legitimate fixed-price merchant collections/subscriptions.",
            ],
            "remaining_ambiguity": "Without merchant context/KYC labels, equal-amount collections cannot be conclusively separated from structuring.",
        }
    )
    # 2. Legitimate same-day installment payments
    scenarios.append(
        {
            "name": "m2b_02_same_day_installments",
            "description": "Borrower makes 4 same-day installment payments of ~50,000 KZT to a lender (8h).",
            "rows": [
                _row("INS1", "2026-12-01 09:00:00", "BORROWER", "LENDER", 50000),
                _row("INS2", "2026-12-01 11:30:00", "BORROWER", "LENDER", 49900),
                _row("INS3", "2026-12-01 14:00:00", "BORROWER", "LENDER", 50000),
                _row("INS4", "2026-12-01 16:30:00", "BORROWER", "LENDER", 49800),
            ],
            "potential_false_positive_mechanisms": [
                "Repeated same-pair near-identical + round-amount structuring indicators can match legitimate same-day installment or fee payments.",
            ],
            "remaining_ambiguity": "Instalment schedules and structuring can share identical amount/timing shape; context/documents needed.",
        }
    )
    # 3. Legitimate payroll batch (funded then distributed)
    scenarios.append(
        {
            "name": "m2b_03_payroll_batch",
            "description": "Employer receives 350,000 KZT then pays 5 employees ~65,000 KZT each the same day.",
            "rows": [
                _row("PAY0", "2026-12-01 08:30:00", "CLIENT", "EMPLOYER", 350000),
                _row("PAY1", "2026-12-01 10:00:00", "EMPLOYER", "EMP1", 65000),
                _row("PAY2", "2026-12-01 10:05:00", "EMPLOYER", "EMP2", 65000),
                _row("PAY3", "2026-12-01 10:10:00", "EMPLOYER", "EMP3", 65000),
                _row("PAY4", "2026-12-01 10:15:00", "EMPLOYER", "EMP4", 65000),
                _row("PAY5", "2026-12-01 10:20:00", "EMPLOYER", "EMP5", 65000),
            ],
            "potential_false_positive_mechanisms": [
                "Split-flow reconstruction can match legitimate payroll/treasury disbursement of a received client payment.",
                "Repeated same-pair/rapid-outgoing heuristics may trigger on multiple similar employee salaries from one employer? (different recipients, so repeated same-pair should not).",
            ],
            "remaining_ambiguity": "Payroll and mule distribution can both split an inflow across recipients; employer/employee context is required.",
        }
    )
    # 4. Circular settlement / refund-like flow
    scenarios.append(
        {
            "name": "m2b_04_circular_settlement_refund",
            "description": "Three related business accounts move 150,000 -> 149,000 -> 148,000 back to origin within 4 hours (settlement/refund-like).",
            "rows": [
                _row("CIR1", "2026-12-01 09:00:00", "BIZ_A", "BIZ_B", 150000),
                _row("CIR2", "2026-12-01 10:30:00", "BIZ_B", "BIZ_C", 149000),
                _row("CIR3", "2026-12-01 13:00:00", "BIZ_C", "BIZ_A", 148000),
            ],
            "potential_false_positive_mechanisms": [
                "Circular-flow detector can match legitimate settlement corrections, refunds, netting or intercompany reconciliation.",
            ],
            "remaining_ambiguity": "Round-trip timing/amount consistency cannot distinguish layering from refunds/settlement without business records.",
        }
    )
    # 5. Amount-matched but unrelated transfers (no shared receiver/hub)
    scenarios.append(
        {
            "name": "m2b_05_amount_matched_unrelated",
            "description": "5 unrelated senders each send 10,000 KZT to 5 different recipients at similar daytime times.",
            "rows": [
                _row(f"UNR{i+1}", f"2026-12-01 1{i}:00:00", f"S{i+1}", f"R{i+1}", 10000)
                for i in range(5)
            ],
            "potential_false_positive_mechanisms": [
                "Equal amounts alone should not link unrelated parties; verify no false coordinated-amount/linear patterns are created.",
            ],
            "remaining_ambiguity": "If a recipient coincidentally repeats later, context changes; here parties are distinct.",
        }
    )
    # 6. Sparse-history accounts (no baseline)
    scenarios.append(
        {
            "name": "m2b_06_sparse_history_accounts",
            "description": "Two accounts with only one outgoing transfer each (large 750k and small 2k) — no sender baseline.",
            "rows": [
                _row("SP1", "2026-12-01 10:00:00", "NEW_RICH", "R1", 750000, age=5),
                _row("SP2", "2026-12-01 11:00:00", "NEW_SMALL", "R2", 2000, age=5),
            ],
            "potential_false_positive_mechanisms": [
                "No baseline means amount_deviation must not fire; new-account/context indicators should remain low and not overstate risk.",
            ],
            "remaining_ambiguity": "Sparse history limits confidence; absence of deviation evidence is not evidence of legitimacy.",
        }
    )
    # 7. Overlapping aggregation and split patterns sharing a hub account
    scenarios.append(
        {
            "name": "m2b_07_overlapping_aggregation_split_hub",
            "description": "Hub receives 300k from SRC (split to D1/D2/D3) plus 3x50k from S1-S3 consolidated to D4.",
            "rows": [
                _row("OV1", "2026-12-02 09:00:00", "SRC", "HUB2", 300000),
                _row("OV2", "2026-12-02 10:00:00", "HUB2", "D1", 100000),
                _row("OV3", "2026-12-02 10:10:00", "HUB2", "D2", 100000),
                _row("OV4", "2026-12-02 10:20:00", "HUB2", "D3", 100000),
                _row("OV5", "2026-12-02 11:00:00", "S1", "HUB2", 50000),
                _row("OV6", "2026-12-02 11:10:00", "S2", "HUB2", 50000),
                _row("OV7", "2026-12-02 11:20:00", "S3", "HUB2", 50000),
                _row("OV8", "2026-12-02 12:00:00", "HUB2", "D4", 145000),
            ],
            "potential_false_positive_mechanisms": [
                "A treasury hub can both split an incoming payment and consolidate multiple collections; overlapping patterns share the hub account and should not be counted as independent incidents.",
            ],
            "remaining_ambiguity": "FIFO allocation ordering determines which inflows match which outflows; allocation is a bounded hypothesis, not proof of provenance.",
        }
    )
    return scenarios


def run_diagnostics(output_dir: Path | None = None) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for sc in build_m2b_scenarios():
        csv_bytes = pd.DataFrame(sc["rows"]).to_csv(index=False).encode("utf-8")
        ingestion = ingest_transactions(csv_bytes)
        result = run_analysis_from_transactions(
            ingestion.transactions,
            config=DEFAULT_CONFIG,
            ingestion_quality=ingestion.quality,
            rejected=ingestion.rejected,
            source_name=sc["name"] + ".csv",
            source_sha256=__import__("hashlib").sha256(csv_bytes).hexdigest(),
        )
        tx = result.transactions
        acct = result.accounts
        patterns = [
            {
                "pattern_id": p["pattern_id"],
                "pattern_type": p["pattern_type"],
                "strength": p["strength"],
                "pattern_risk_score": p.get("pattern_risk_score"),
                "transaction_ids": p["transaction_ids"],
                "accounts": p["accounts"],
                "overlap_pattern_ids": (p.get("overlap", {}) or {}).get("pattern_ids", []),
            }
            for p in result.patterns
        ]
        results.append(
            {
                "scenario": sc["name"],
                "description": sc["description"],
                "detected_patterns": patterns,
                "detected_pattern_types": sorted({p["pattern_type"] for p in patterns}),
                "transaction_scores": [
                    {
                        "transaction_id": str(r["transaction_id"]),
                        "risk_score": int(r["risk_score"]),
                        "risk_level": str(r["risk_level"]),
                        "triggered_features": list(r["triggered_features"]),
                    }
                    for _, r in tx.iterrows()
                ],
                "account_scores": [
                    {
                        "account": str(r["account"]),
                        "risk_score": int(r["risk_score"]),
                        "risk_level": str(r["risk_level"]),
                        "primary_role": str(r["primary_role"]),
                        "triggered_features": list(r["triggered_features"]),
                    }
                    for _, r in acct.iterrows()
                ],
                "high_risk_tx_count": int((tx["risk_level"] == "High").sum()),
                "medium_risk_tx_count": int((tx["risk_level"] == "Medium").sum()),
                "low_risk_tx_count": int((tx["risk_level"] == "Low").sum()),
                "high_risk_account_count": int((acct["risk_level"] == "High").sum()),
                "medium_risk_account_count": int((acct["risk_level"] == "Medium").sum()),
                "low_risk_account_count": int((acct["risk_level"] == "Low").sum()),
                "max_tx_score": int(tx["risk_score"].max()),
                "max_account_score": int(acct["risk_score"].max()),
                "potential_false_positive_mechanisms": sc["potential_false_positive_mechanisms"],
                "remaining_ambiguity": sc["remaining_ambiguity"],
                "note": (
                    "Functional pattern detection is reported separately from classification at the "
                    "High-risk threshold (70). Synthetic scenario results do not establish real-world or "
                    "organizer detection accuracy; production scores are unchanged."
                ),
            }
        )
    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "m2b_scenario_results.json").write_text(
            json.dumps(results, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        rows = []
        for r in results:
            rows.append(
                {
                    "scenario": r["scenario"],
                    "detected_pattern_types": ";".join(r["detected_pattern_types"]),
                    "detected_pattern_count": len(r["detected_patterns"]),
                    "high_risk_tx": r["high_risk_tx_count"],
                    "medium_risk_tx": r["medium_risk_tx_count"],
                    "low_risk_tx": r["low_risk_tx_count"],
                    "high_risk_accounts": r["high_risk_account_count"],
                    "max_tx_score": r["max_tx_score"],
                    "max_account_score": r["max_account_score"],
                    "potential_false_positive_mechanisms": " | ".join(
                        r["potential_false_positive_mechanisms"]
                    ),
                    "remaining_ambiguity": r["remaining_ambiguity"],
                }
            )
        pd.DataFrame(rows).to_csv(
            output_dir / "m2b_scenario_results.csv", index=False
        )
    return results


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", default=None)
    args = parser.parse_args()
    out_dir = Path(args.output_dir) if args.output_dir else None
    results = run_diagnostics(out_dir)
    for r in results:
        print(
            f"{r['scenario']}: patterns={r['detected_pattern_types']} "
            f"HighTx={r['high_risk_tx_count']} HighAcct={r['high_risk_account_count']} "
            f"maxTx={r['max_tx_score']} maxAcct={r['max_account_score']}"
        )


if __name__ == "__main__":
    main()
