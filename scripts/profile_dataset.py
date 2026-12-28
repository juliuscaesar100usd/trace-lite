"""Generate the dataset profiling report (docs/DATA_ANALYSIS.md + JSON)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from analytics.profiling import build_profile_report, render_data_analysis_markdown
from core.config import DEFAULT_CONFIG
from ingestion.csv_loader import load_transactions
from ingestion.normalizer import normalize_transactions
from ingestion.validator import validate_transactions
from services.analysis_service import run_analysis_from_transactions


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser()
    organizer = root / "transactions.csv"
    sample = root / "data" / "sample_transactions.csv"
    default_input = str(
        (organizer if organizer.exists() else sample).relative_to(root)
    )
    parser.add_argument(
        "--input", default=default_input, help="CSV to profile"
    )
    parser.add_argument(
        "--markdown", default="docs/DATA_ANALYSIS.md", help="Markdown output path"
    )
    parser.add_argument(
        "--json", default="data/processed/profile_report.json", help="JSON output path"
    )
    args = parser.parse_args()

    input_path = Path(args.input)
    if not input_path.is_absolute():
        input_path = root / input_path
    raw = load_transactions(input_path, max_upload_mb=DEFAULT_CONFIG.max_upload_mb)
    validation = validate_transactions(raw, DEFAULT_CONFIG)
    quality = dict(validation.quality)
    normalized = normalize_transactions(validation.valid_df)
    result = run_analysis_from_transactions(
        normalized,
        config=DEFAULT_CONFIG,
        ingestion_quality=quality,
        rejected=validation.rejected_df,
        source_name=input_path.name,
    )
    report = build_profile_report(raw, normalized, quality, result, DEFAULT_CONFIG)

    json_path = root / args.json
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    markdown_path = root / args.markdown
    markdown_path.parent.mkdir(parents=True, exist_ok=True)
    markdown_path.write_text(render_data_analysis_markdown(report), encoding="utf-8")
    print(f"Wrote {json_path}")
    print(f"Wrote {markdown_path}")
    print(
        f"Rows={report['row_count']} accounts={report['unique_accounts']} "
        f"volume={report['total_volume_kzt']:,.0f} KZT "
        f"chains={report['chain_count']} "
        f"intermediaries={report['potential_intermediary_count']}"
    )


if __name__ == "__main__":
    main()
