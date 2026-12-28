"""Run the canonical TRACE Lite pipeline with protected official publication.

Usage:
    # Official competition publication (explicit intent required; validated):
    python scripts/run_pipeline.py --input transactions.csv --publish-official

    # Non-official analysis export (safe paths; never overwrites official root):
    python scripts/run_pipeline.py --input data/sample_transactions.csv --output /tmp/sample_results.csv --no-processed
    python scripts/run_pipeline.py --input data/sample_transactions.csv

Without ``--publish-official``, the CLI never writes the repository-root
official ``results.csv`` or the official ``data/processed`` artifacts. It
refuses any explicit output/processed path resolving to those official paths.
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

from core.config import DEFAULT_CONFIG
from core.exceptions import TraceLiteError
from services.analysis_service import compute_overview_metrics, run_pipeline
from services.export_service import generate_results_csv
from services.publication_policy import (
    OFFICIAL_PROCESSED_DIR,
    OFFICIAL_RESULTS_PATH,
    ORGANIZER_PATH,
    PublicationPolicyError,
    is_default_config,
    is_official_processed_dir,
    is_official_results_path,
    is_verified_organizer_file,
    publish_official_results,
    resolve_path,
)


def _write_processed_non_official(result, processed_dir: Path, export_report: dict) -> None:
    processed_dir.mkdir(parents=True, exist_ok=True)
    tx = result.transactions
    tx_out = tx[
        [
            "transaction_id", "timestamp", "sender_account", "receiver_account",
            "amount", "channel", "city", "sender_account_age_days", "risk_score",
            "risk_level", "triggered_features", "pattern_ids", "explanation",
        ]
    ].copy()
    tx_out["triggered_features"] = tx_out["triggered_features"].map(lambda x: "; ".join(x))
    tx_out["pattern_ids"] = tx_out["pattern_ids"].map(
        lambda x: "; ".join(x) if isinstance(x, (list, tuple)) else str(x)
    )
    tx_out.to_csv(processed_dir / "transactions_scored.csv", index=False)

    accounts_out = result.accounts[
        [
            "account", "risk_score", "risk_level", "primary_role", "account_roles",
            "incoming_count", "outgoing_count", "total_received", "total_sent",
            "unique_counterparties", "forwarded_volume_ratio",
            "min_forward_delay_minutes", "layering_event_count", "fan_in_24h_max",
            "is_new_account", "potential_intermediary", "triggered_features",
            "pattern_ids", "explanation",
        ]
    ].copy()
    accounts_out["triggered_features"] = accounts_out["triggered_features"].map(
        lambda x: "; ".join(x)
    )
    for col in ("account_roles", "pattern_ids"):
        accounts_out[col] = accounts_out[col].map(
            lambda x: "; ".join(x) if isinstance(x, (list, tuple)) else str(x)
        )
    accounts_out.to_csv(processed_dir / "accounts_scored.csv", index=False)

    (processed_dir / "chains.json").write_text(
        json.dumps(result.chains, indent=2, ensure_ascii=False, default=str),
        encoding="utf-8",
    )
    (processed_dir / "patterns.json").write_text(
        json.dumps(result.patterns, indent=2, ensure_ascii=False, default=str),
        encoding="utf-8",
    )
    result.patterns_df.to_csv(processed_dir / "patterns.csv", index=False)
    (processed_dir / "quality_report.json").write_text(
        json.dumps(
            {
                "source_name": result.source_name,
                "quality": result.ingestion_quality,
                "rejected_count": int(len(result.rejected)),
                "rejected_examples": (
                    result.rejected.head(20).to_dict("records")
                    if len(result.rejected)
                    else []
                ),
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
            "Non-official analysis export generated from the provided input file."
            if result.source_name != "sample_transactions.csv"
            else "Non-official analysis export generated from the bundled synthetic demo sample."
        ),
        "official_publication": False,
        "pattern_counts": result.network_summary.get("pattern_counts", {}),
        "account_role_counts": {
            role: int(
                result.accounts["account_roles"].map(lambda x: role in (x or [])).sum()
            )
            for role in sorted(
                {r for roles in result.accounts["account_roles"] for r in (roles or [])}
            )
        },
    }
    (processed_dir / "analysis_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False, default=str),
        encoding="utf-8",
    )


def _build_config(args) -> tuple[object, dict]:
    overrides: dict = {}
    if args.night_start_hour is not None:
        overrides["night_start_hour"] = args.night_start_hour
    if args.night_end_hour is not None:
        overrides["night_end_hour"] = args.night_end_hour
    if args.fast_forward_window_hours is not None:
        overrides["fast_forward_window_hours"] = args.fast_forward_window_hours
    if args.layering_max_relative_diff is not None:
        overrides["layering_max_relative_diff"] = args.layering_max_relative_diff
    return dataclasses.replace(DEFAULT_CONFIG, **overrides), overrides


def main() -> int:
    parser = argparse.ArgumentParser(description="Run TRACE Lite canonical pipeline")
    default_input = ORGANIZER_PATH if ORGANIZER_PATH.exists() else ROOT / "data" / "sample_transactions.csv"
    parser.add_argument("--input", default=str(default_input))
    parser.add_argument(
        "--output",
        default=None,
        help=(
            "Non-official CSV output path. Omit for safe outputs/<stem>_results.csv. "
            "The official root results.csv is only written with --publish-official."
        ),
    )
    parser.add_argument("--processed-dir", default=None)
    parser.add_argument(
        "--publish-official",
        action="store_true",
        help=(
            "Explicitly publish verified organizer default analysis to official "
            "root results.csv and data/processed after full validation."
        ),
    )
    parser.add_argument("--night-start-hour", type=int, default=None)
    parser.add_argument("--night-end-hour", type=int, default=None)
    parser.add_argument("--fast-forward-window-hours", type=float, default=None)
    parser.add_argument("--layering-max-relative-diff", type=float, default=None)
    parser.add_argument("--no-processed", action="store_true")
    args = parser.parse_args()

    config, overrides = _build_config(args)
    input_path = resolve_path(args.input)

    try:
        if args.publish_official:
            if not input_path.exists():
                raise PublicationPolicyError(f"Input file does not exist: {input_path}")
            reasons = []
            if not is_verified_organizer_file(input_path):
                reasons.append(
                    "verified organizer checksum mismatch (expected "
                    "f57d66c7ef8f2e77e64d79e9f879df2b64f2c5d379cda4788beb7a5a9ce6ef98)"
                )
            if not is_default_config(config):
                reasons.append("default configuration required (custom overrides supplied)")
            if args.output is not None and not is_official_results_path(args.output):
                reasons.append(
                    f"--publish-official only targets {resolve_path(OFFICIAL_RESULTS_PATH)}"
                )
            if args.processed_dir is not None and not is_official_processed_dir(args.processed_dir):
                reasons.append(
                    f"--publish-official only writes official processed dir {resolve_path(OFFICIAL_PROCESSED_DIR)}"
                )
            if reasons:
                raise PublicationPolicyError(
                    "Official publication refused: " + "; ".join(reasons) + "."
                )
            result = run_pipeline(input_path, config)
            publish_report = publish_official_results(
                result.transactions,
                config,
                source_path=input_path,
                explicit_intent=True,
                write_processed=not args.no_processed,
            )
            result_summary = {
                "official": True,
                "published": publish_report,
            }
            print("TRACE Lite — official organizer publication complete")
            print(f"  Input: {result.source_name}")
            print(
                f"  Official results.csv: {publish_report['path']} "
                f"({publish_report['row_count']} rows, sha256={publish_report['sha256']})"
            )
            if publish_report["processed_written"]:
                print(f"  Official processed artifacts: {publish_report['processed_dir']}")
            else:
                print("  Official processed artifacts: not updated (--no-processed)")
            _ = result_summary
            return 0

        # Non-official mode: refuse official paths before running anything.
        if args.output is not None:
            output_path = resolve_path(args.output)
            if is_official_results_path(output_path):
                raise PublicationPolicyError(
                    "Refusing to overwrite official root results.csv without "
                    "--publish-official. Choose a non-official output path "
                    "(e.g. outputs/my_results.csv) or run official publication "
                    "with --input transactions.csv --publish-official."
                )
            if output_path.is_relative_to(resolve_path(OFFICIAL_PROCESSED_DIR)):
                raise PublicationPolicyError(
                    "Refusing to write into official data/processed artifacts without "
                    "--publish-official. Choose a non-official output path outside "
                    "data/processed."
                )
        else:
            output_path = resolve_path(ROOT / "outputs" / f"{input_path.stem}_results.csv")
            if is_official_results_path(output_path) or output_path.is_relative_to(
                resolve_path(OFFICIAL_PROCESSED_DIR)
            ):
                raise PublicationPolicyError("Resolved non-official output collided with official paths")

        if args.no_processed:
            processed_dir = None
        elif args.processed_dir is not None:
            processed_dir = resolve_path(args.processed_dir)
            if is_official_processed_dir(processed_dir):
                raise PublicationPolicyError(
                    "Refusing to overwrite official data/processed artifacts without "
                    "--publish-official. Choose a separate --processed-dir."
                )
        else:
            processed_dir = resolve_path(
                ROOT / "outputs" / f"processed_{input_path.stem}"
            )
            if is_official_processed_dir(processed_dir):
                raise PublicationPolicyError("Resolved non-official processed dir collided with official data/processed")

        result = run_pipeline(input_path, config)
        export_report = generate_results_csv(result.transactions, output_path)
        if processed_dir is not None:
            _write_processed_non_official(result, processed_dir, export_report)
    except TraceLiteError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        details = getattr(exc, "details", None)
        if details:
            print(f"Details: {json.dumps(details, default=str)[:1500]}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"UNEXPECTED ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    metrics = compute_overview_metrics(result)
    print("TRACE Lite — non-official analysis complete")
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
        f"Suspicious chains: {metrics['suspicious_chains']} | "
        f"Patterns: {metrics['patterns_detected']}"
    )
    print(
        f"  Non-official results.csv: {export_report['path']} "
        f"({export_report['row_count']} rows, valid={export_report['valid']})"
    )
    if processed_dir is not None:
        print(f"  Non-official processed artifacts: {processed_dir}")
    else:
        print("  Processed artifacts: skipped (--no-processed)")
    print("  Official root results.csv untouched (use --publish-official to publish).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
