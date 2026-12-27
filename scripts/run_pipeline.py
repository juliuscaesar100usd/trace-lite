"""Run the canonical TRACE Lite pipeline and export results.csv.

Usage:
    python scripts/run_pipeline.py
    python scripts/run_pipeline.py --input /path/to/organizer.csv --output results.csv
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pandas as pd

from core.config import DEFAULT_CONFIG
from core.exceptions import TraceLiteError
from services.analysis_service import compute_overview_metrics, run_pipeline
from services.export_service import generate_results_csv


def _write_processed(result, processed_dir: Path, export_report: dict) -> None:
    processed_dir.mkdir(parents=True, exist_ok=True)
    tx = result.transactions
    tx_out = tx[
        [
            "transaction_id",
            "timestamp",
            "sender_account",
            "receiver_account",
            "amount",
            "channel",
            "city",
            "sender_account_age_days",
            "risk_score",
            "risk_level",
            "triggered_features",
            "explanation",
        ]
    ].copy()
    tx_out["triggered_features"] = tx_out["triggered_features"].map(lambda x: "; ".join(x))
    tx_out.to_csv(processed_dir / "transactions_scored.csv", index=False)

    accounts_out = result.accounts[
        [
            "account",
            "risk_score",
            "risk_level",
            "incoming_count",
            "outgoing_count",
            "total_received",
            "total_sent",
            "unique_counterparties",
            "forwarded_volume_ratio",
            "min_forward_delay_minutes",
            "layering_event_count",
            "fan_in_24h_max",
            "is_new_account",
            "potential_intermediary",
            "triggered_features",
            "explanation",
        ]
    ].copy()
    accounts_out["triggered_features"] = accounts_out["triggered_features"].map(
        lambda x: "; ".join(x)
    )
    accounts_out.to_csv(processed_dir / "accounts_scored.csv", index=False)

    (processed_dir / "chains.json").write_text(
        json.dumps(result.chains, indent=2, ensure_ascii=False, default=str),
        encoding="utf-8",
    )
    (processed_dir / "quality_report.json").write_text(
        json.dumps(
            {
                "source_name": result.source_name,
                "quality": result.ingestion_quality,
                "rejected_count": int(len(result.rejected)),
                "rejected_examples": result.rejected.head(20).to_dict("records")
                if len(result.rejected)
                else [],
            },
            indent=2,
            ensure_ascii=False,
            default=str,
        ),
        encoding="utf-8",
    )
    summary = {
        "source_name": result.source_name,
        "overview": compute_overview_metrics(result),
        "results_csv_validation": export_report,
        "config": result.config.to_dict(),
        "provenance_note": (
            "The organizer CSV was not present in the workspace; results were "
            "generated from the bundled synthetic sample dataset unless a different "
            "--input was provided."
            if result.source_name == "sample_transactions.csv"
            else "Results generated from the provided input file."
        ),
    }
    (processed_dir / "analysis_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False, default=str),
        encoding="utf-8",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Run TRACE Lite canonical pipeline")
    parser.add_argument("--input", default=str(ROOT / "data" / "sample_transactions.csv"))
    parser.add_argument("--output", default=str(ROOT / "results.csv"))
    parser.add_argument("--processed-dir", default=str(ROOT / "data" / "processed"))
    parser.add_argument("--night-start-hour", type=int, default=None)
    parser.add_argument("--night-end-hour", type=int, default=None)
    parser.add_argument("--fast-forward-window-hours", type=float, default=None)
    parser.add_argument("--layering-max-relative-diff", type=float, default=None)
    parser.add_argument("--no-processed", action="store_true")
    args = parser.parse_args()

    overrides = {}
    if args.night_start_hour is not None:
        overrides["night_start_hour"] = args.night_start_hour
    if args.night_end_hour is not None:
        overrides["night_end_hour"] = args.night_end_hour
    if args.fast_forward_window_hours is not None:
        overrides["fast_forward_window_hours"] = args.fast_forward_window_hours
    if args.layering_max_relative_diff is not None:
        overrides["layering_max_relative_diff"] = args.layering_max_relative_diff
    config = dataclasses.replace(DEFAULT_CONFIG, **overrides)

    try:
        result = run_pipeline(args.input, config)
        export_report = generate_results_csv(result.transactions, args.output)
        if not args.no_processed:
            _write_processed(result, Path(args.processed_dir), export_report)
    except TraceLiteError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        details = getattr(exc, "details", None)
        if details:
            print(f"Details: {json.dumps(details, default=str)[:1500]}", file=sys.stderr)
        return 1
    except Exception as exc:  # unexpected error should still fail loudly and cleanly
        print(f"UNEXPECTED ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    metrics = compute_overview_metrics(result)
    print("TRACE Lite — canonical pipeline complete")
    print(f"  Input: {result.source_name}")
    print(
        f"  Rows: {metrics['total_rows']} total, {metrics['accepted_rows']} accepted, "
        f"{metrics['rejected_rows']} rejected"
    )
    print(
        f"  Transactions: {metrics['total_transactions']} | Accounts: "
        f"{metrics['unique_accounts']} | Volume: {metrics['total_volume']:,.0f} KZT"
    )
    print(
        f"  Risk (tx): High={metrics['high_risk_transactions']} "
        f"Medium={metrics['medium_risk_transactions']} "
        f"Low={metrics['low_risk_transactions']}"
    )
    print(
        f"  Risk (accounts): High={metrics['high_risk_accounts']} "
        f"Medium={metrics['medium_risk_accounts']} Low={metrics['low_risk_accounts']}"
    )
    print(
        f"  Candidate intermediaries: {metrics['potential_intermediaries']} | "
        f"Suspicious chains: {metrics['suspicious_chains']}"
    )
    print(
        f"  results.csv: {export_report['path']} "
        f"({export_report['row_count']} rows, valid={export_report['valid']}, "
        f"columns={export_report['column_names']})"
    )
    print(f"  Score consistency with canonical UI result: "
          f"{export_report['scores_match_canonical'] and export_report['ids_match_canonical']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
