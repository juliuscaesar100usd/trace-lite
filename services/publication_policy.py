"""Centralized official-results publication policy (Milestone 2B).

The official competition artifact is the repository-root ``results.csv``
(and official processed artifacts under ``data/processed``). It may only be
replaced when ALL of the following hold:

* the input bytes are the verified organizer dataset (SHA-256 match),
* the analysis configuration equals ``DEFAULT_CONFIG``,
* the candidate has exactly the 1,000 organizer transaction IDs,
* the candidate scores equal the canonical organizer pipeline scores,
* the candidate passes strict two-column CSV schema/range validation,
* explicit publication intent is supplied.

All other exports go to non-official paths; the CLI refuses to write official
paths without explicit official publication mode. Official replacement uses a
temporary file in the target directory and atomic ``os.replace`` only after
pre-write validation; failures leave the existing official file untouched.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from core.config import AnalysisConfig, DEFAULT_CONFIG
from core.exceptions import ExportValidationError, TraceLiteError
from services.export_service import (
    results_csv_bytes,
    validate_results_csv,
)

ROOT = Path(__file__).resolve().parents[1]
ORGANIZER_PATH = ROOT / "transactions.csv"
OFFICIAL_RESULTS_PATH = ROOT / "results.csv"
OFFICIAL_PROCESSED_DIR = ROOT / "data" / "processed"
ORGANIZER_SHA256 = "f57d66c7ef8f2e77e64d79e9f879df2b64f2c5d379cda4788beb7a5a9ce6ef98"
OFFICIAL_RESULTS_SHA256 = "3ed35b6895d7afcef27b5d86de6e6d1ebb2a57645b8041e8f499f6b99dcbfe66"
OFFICIAL_RESULTS_ROW_COUNT = 1000


class PublicationPolicyError(TraceLiteError):
    """Raised when an official publication request violates policy."""


@dataclass
class PublicationEligibility:
    eligible: bool
    checks: dict[str, bool]
    reasons: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "eligible": self.eligible,
            "checks": dict(self.checks),
            "reasons": list(self.reasons),
        }


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | Path) -> str:
    p = Path(path)
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def resolve_path(path: str | Path) -> Path:
    return Path(path).expanduser().resolve()


def same_path(a: str | Path, b: str | Path) -> bool:
    return resolve_path(a) == resolve_path(b)


def is_official_results_path(path: str | Path) -> bool:
    return same_path(path, OFFICIAL_RESULTS_PATH)


def is_official_processed_dir(path: str | Path) -> bool:
    return same_path(path, OFFICIAL_PROCESSED_DIR)


def is_verified_organizer_bytes(data: bytes) -> bool:
    return sha256_bytes(data) == ORGANIZER_SHA256


def is_verified_organizer_file(path: str | Path) -> bool:
    p = Path(path)
    return p.exists() and p.is_file() and sha256_file(p) == ORGANIZER_SHA256


def is_default_config(config: AnalysisConfig | None) -> bool:
    return config is not None and config == DEFAULT_CONFIG


def evaluate_publication_eligibility(
    *,
    source_bytes: bytes | None = None,
    source_path: str | Path | None = None,
    config: AnalysisConfig | None = None,
    explicit_intent: bool = False,
    transaction_ids: list[str] | None = None,
    candidate_scores: list[int] | None = None,
) -> PublicationEligibility:
    """Cheap + structural eligibility checks (canonical equality checked on publish)."""

    reasons: list[str] = []
    checks: dict[str, bool] = {}

    if source_bytes is not None:
        sha_ok = is_verified_organizer_bytes(source_bytes)
    elif source_path is not None:
        p = Path(source_path)
        sha_ok = p.exists() and p.is_file() and is_verified_organizer_file(p)
    else:
        sha_ok = False
    checks["verified_organizer_checksum"] = bool(sha_ok)
    if not sha_ok:
        reasons.append(
            "Input is not the verified organizer dataset (expected SHA-256 "
            f"{ORGANIZER_SHA256})."
        )

    config_ok = is_default_config(config)
    checks["default_configuration"] = bool(config_ok)
    if not config_ok:
        reasons.append("Analysis configuration is not the default configuration.")

    checks["explicit_publication_intent"] = bool(explicit_intent)
    if not explicit_intent:
        reasons.append(
            "Explicit publication intent is required (UI confirmation or CLI "
            "--publish-official)."
        )

    if transaction_ids is not None:
        ids_ok = (
            len(transaction_ids) == OFFICIAL_RESULTS_ROW_COUNT
            and len(set(transaction_ids)) == len(transaction_ids)
        )
        checks["expected_row_count_and_unique_ids"] = bool(ids_ok)
        if not ids_ok:
            reasons.append(
                f"Expected exactly {OFFICIAL_RESULTS_ROW_COUNT} unique organizer "
                f"transaction IDs; got {len(transaction_ids)}."
            )
    else:
        checks["expected_row_count_and_unique_ids"] = False

    if candidate_scores is not None:
        scores_ok = (
            all(
                isinstance(s, int) and 0 <= int(s) <= 100
                for s in candidate_scores
            )
            if candidate_scores
            else False
        )
        checks["scores_integer_0_100"] = bool(scores_ok)
        if not scores_ok:
            reasons.append("Candidate scores must be integers between 0 and 100.")
    else:
        checks["scores_integer_0_100"] = False

    return PublicationEligibility(
        eligible=all(checks.values()),
        checks=checks,
        reasons=reasons,
    )


def _write_processed_official(result, processed_dir: Path) -> None:
    """Write official processed artifacts atomically-ish to official directory."""

    processed_dir.mkdir(parents=True, exist_ok=True)
    tx = result.transactions
    tx_out = tx[
        [
            "transaction_id", "timestamp", "sender_account", "receiver_account",
            "amount", "channel", "city", "sender_account_age_days",
            "risk_score", "risk_level", "triggered_features", "pattern_ids",
            "explanation",
        ]
    ].copy()
    tx_out["triggered_features"] = tx_out["triggered_features"].map(
        lambda x: "; ".join(x)
    )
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

    import json

    from services.analysis_service import compute_overview_metrics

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
        "config": result.config.to_dict(),
        "provenance_note": "Official organizer publication via verified default pipeline.",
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


def publish_official_results(
    transactions_df: pd.DataFrame,
    config: AnalysisConfig | None,
    *,
    source_bytes: bytes | None = None,
    source_path: str | Path | None = None,
    explicit_intent: bool = False,
    write_processed: bool = True,
    output_path: str | Path | None = None,
    processed_dir: str | Path | None = None,
    canonical_transactions: pd.DataFrame | None = None,
) -> dict[str, Any]:
    """Validate and atomically publish official organizer results.csv.

    Existing official file is never touched if any validation fails.
    """

    target = resolve_path(output_path or OFFICIAL_RESULTS_PATH)
    official_target = resolve_path(OFFICIAL_RESULTS_PATH)
    if target != official_target:
        raise PublicationPolicyError(
            "Official publication only targets the repository-root results.csv "
            f"({official_target}); got {target}. Use a non-official export path "
            "for other outputs."
        )
    processed_target = resolve_path(processed_dir or OFFICIAL_PROCESSED_DIR)
    if processed_target != resolve_path(OFFICIAL_PROCESSED_DIR):
        raise PublicationPolicyError(
            "Official publication only writes processed artifacts to the official "
            f"processed directory ({resolve_path(OFFICIAL_PROCESSED_DIR)})."
        )

    ids = transactions_df["transaction_id"].astype(str).str.strip().tolist() if "transaction_id" in transactions_df.columns else []
    scores_raw = transactions_df["risk_score"].tolist() if "risk_score" in transactions_df.columns else []
    scores: list[int] = []
    scores_parse_ok = True
    for raw in scores_raw:
        try:
            value = float(raw)
            if abs(value - round(value)) > 1e-9:
                scores_parse_ok = False
                break
            scores.append(int(round(value)))
        except (TypeError, ValueError):
            scores_parse_ok = False
            break

    eligibility = evaluate_publication_eligibility(
        source_bytes=source_bytes,
        source_path=source_path,
        config=config,
        explicit_intent=explicit_intent,
        transaction_ids=ids if ids else None,
        candidate_scores=scores if scores_parse_ok else None,
    )
    reasons = list(eligibility.reasons)
    if not scores_parse_ok:
        reasons.append("Candidate risk scores must be numeric integers.")

    candidate_bytes = b""
    candidate_validation: dict[str, Any] = {}
    canonical_ids: list[str] = []
    canonical_scores: list[int] = []
    try:
        if not eligibility.eligible:
            raise PublicationPolicyError("; ".join(reasons))
        candidate_bytes = results_csv_bytes(transactions_df)

        # Canonical equality against the default organizer pipeline.
        if canonical_transactions is None:
            from services.analysis_service import run_pipeline

            canonical_result = run_pipeline(ORGANIZER_PATH, DEFAULT_CONFIG)
            canonical_transactions = canonical_result.transactions
        canonical_ids = (
            canonical_transactions["transaction_id"].astype(str).tolist()
        )
        canonical_scores = [
            int(x) for x in canonical_transactions["risk_score"].tolist()
        ]

        # First validate candidate structure/IDs/canonical equality in memory.
        candidate_validation = validate_results_csv(
            candidate_bytes,
            expected_transaction_ids=canonical_ids,
            expected_scores=canonical_scores,
        )
        schema_ok = bool(candidate_validation.get("valid"))
        canonical_ok = bool(
            candidate_validation.get("ids_match_canonical")
            and candidate_validation.get("scores_match_canonical")
            and candidate_validation.get("row_count") == OFFICIAL_RESULTS_ROW_COUNT
            and candidate_validation.get("columns_exact")
            and candidate_validation.get("scores_in_range")
            and candidate_validation.get("unique_ids")
        )
        if not (schema_ok and canonical_ok):
            raise PublicationPolicyError(
                "Official candidate failed validation: "
                + "; ".join(candidate_validation.get("issues", [])[:5])
            )

        # Additional hard organizer ID set check (canonical run IDs are the
        # authoritative 1,000 organizer IDs; validate_results_csv checked them).
        if set(ids) != set(canonical_ids) or len(ids) != OFFICIAL_RESULTS_ROW_COUNT:
            raise PublicationPolicyError(
                "Candidate transaction IDs do not match the verified organizer ID set."
            )

        # Persist temp then re-validate before atomic replacement.
        target.parent.mkdir(parents=True, exist_ok=True)
        existing_bytes = target.read_bytes() if target.exists() else None
        fd, tmp_name = tempfile.mkstemp(
            prefix="results.csv.", suffix=".tmp", dir=str(target.parent)
        )
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(candidate_bytes)
                fh.flush()
                os.fsync(fh.fileno())
            disk_report = validate_results_csv(
                tmp_path,
                expected_transaction_ids=canonical_ids,
                expected_scores=canonical_scores,
            )
            if not disk_report.get("valid"):
                raise PublicationPolicyError(
                    "Temp official file failed read-back validation: "
                    + "; ".join(disk_report.get("issues", [])[:5])
                )
            os.replace(tmp_path, target)
        except Exception:
            try:
                if tmp_path.exists():
                    tmp_path.unlink()
            except OSError:
                pass
            raise

        # Read-back validation after replacement; restore previous bytes on
        # unexpected failure.
        post_report = validate_results_csv(
            target,
            expected_transaction_ids=canonical_ids,
            expected_scores=canonical_scores,
        )
        if not post_report.get("valid"):
            if existing_bytes is not None:
                try:
                    target.write_bytes(existing_bytes)
                except OSError:
                    pass
            raise PublicationPolicyError(
                "Official results.csv failed post-write validation; previous "
                "file restored."
            )

        processed_written = False
        if write_processed:
            from services.analysis_service import run_analysis_from_transactions

            # Use the canonical result derived from organizer bytes if not
            # supplied; validate rows again to avoid experimental artifacts.
            from services.analysis_service import run_pipeline

            result = run_pipeline(ORGANIZER_PATH, DEFAULT_CONFIG)
            if (
                result.transactions["risk_score"].astype(int).tolist()
                != canonical_scores
            ):
                raise PublicationPolicyError(
                    "Canonical organizer pipeline mismatch before processed write."
                )
            _write_processed_official(result, processed_target)
            processed_written = True

        return {
            "published": True,
            "path": str(target),
            "sha256": sha256_file(target),
            "row_count": len(ids),
            "processed_written": processed_written,
            "processed_dir": str(processed_target) if processed_written else None,
            "validation": post_report,
            "eligibility": eligibility.to_dict(),
        }
    except ExportValidationError as exc:
        raise PublicationPolicyError(str(exc)) from exc
