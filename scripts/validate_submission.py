"""Read-only submission readiness validator for TRACE Lite Release Candidate 1.

Verifies organizer dataset/checksum, official results.csv schema/IDs/scores/
canonical equality, required source/docs/dependency/presentation assets and
absence of accidental credential files. Prints PASS/FAIL report and exits
non-zero on failure. NEVER regenerates, repairs or modifies official files.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pandas as pd

ORGANIZER_SHA256 = "f57d66c7ef8f2e77e64d79e9f879df2b64f2c5d379cda4788beb7a5a9ce6ef98"
OFFICIAL_RESULTS_SHA256 = "3ed35b6895d7afcef27b5d86de6e6d1ebb2a57645b8041e8f499f6b99dcbfe66"

REQUIRED_FILES = [
    "app.py",
    "README.md",
    "README_EN.md",
    "requirements.txt",
    "requirements-lock.txt",
    "Makefile",
    "pytest.ini",
    "transactions.csv",
    "results.csv",
    ".streamlit/config.toml",
    "config/llm.example.env",
    "core/config.py",
    "core/constants.py",
    "ingestion/validator.py",
    "analytics/transaction_features.py",
    "analytics/monetary_matching.py",
    "analytics/account_features.py",
    "analytics/behavioral_patterns.py",
    "analytics/temporal_patterns.py",
    "analytics/pattern_schema.py",
    "analytics/anomaly_detection.py",
    "analytics/risk_scoring.py",
    "analytics/explanations.py",
    "analytics/roles_and_ranking.py",
    "analytics/profiling.py",
    "graph/graph_builder.py",
    "graph/network_analysis.py",
    "graph/chain_detection.py",
    "graph/community_detection.py",
    "services/analysis_service.py",
    "services/export_service.py",
    "services/publication_policy.py",
    "services/investigation_service.py",
    "services/investigation_assistant.py",
    "services/llm_client.py",
    "services/review_queue.py",
    "services/report_service.py",
    "components/overview.py",
    "components/transactions.py",
    "components/accounts.py",
    "components/network.py",
    "components/investigation.py",
    "components/review.py",
    "components/pattern_visuals.py",
    "components/timeline.py",
    "components/exports.py",
    "scripts/run_pipeline.py",
    "scripts/profile_dataset.py",
    "scripts/m2a_validation.py",
    "scripts/m2b_diagnostics.py",
    "scripts/validate_submission.py",
    "scripts/build_project_description_draft.py",
    "submission/TRACE_LITE_PROJECT_DESCRIPTION_DRAFT.pdf",
    "submission/DEMO_VIDEO_SCRIPT.md",
    "submission/SUBMISSION_CHECKLIST.md",
    ".github/workflows/ci.yml",
    "assets/banner.svg",
    "assets/screenshots/overview.png",
    "assets/screenshots/transaction-risk.png",
    "assets/screenshots/account-investigation.png",
    "assets/screenshots/linear-flow.png",
    "assets/screenshots/circular-flow.png",
    "assets/screenshots/aggregation-flow.png",
    "assets/screenshots/split-flow.png",
    "assets/screenshots/investigation-copilot.png",
    "assets/screenshots/review-queue.png",
    "docs/ARCHITECTURE.md",
    "docs/RISK_SCORING.md",
    "docs/GRAPH_ANALYSIS.md",
    "docs/FEATURE_ENGINEERING.md",
    "docs/DATA_ANALYSIS.md",
    "docs/TESTING_REPORT.md",
    "docs/IMPLEMENTATION_REPORT.md",
    "tests/test_ingestion.py",
    "tests/test_features.py",
    "tests/test_scoring.py",
    "tests/test_graph.py",
    "tests/test_exports.py",
    "tests/test_milestone2a.py",
    "tests/test_milestone2b.py",
    "tests/fixtures/milestone2a/README.md",
    "tests/fixtures/milestone2a/final_results.csv",
    "tests/fixtures/milestone2a/accounts_analysis.csv",
    "tests/fixtures/milestone2a/patterns.json",
]

REQUIRED_README_TERMS = [
    "TRACE Lite",
    "Shubarkudyk",
    "Follow the money. Reveal the network. Protect the people.",
    "publish-official",
    "LLM_API_KEY",
    "evidence_family",
    "PAT-CIR-002",
    "102 passed",
    "15/15",
    "Этика и ограничения",
]

CREDENTIAL_FILENAME_PATTERNS = [
    re.compile(r"^\.env$"),
    re.compile(r"^\.env\.(?!example$).+"),
    re.compile(r"^secrets\.toml$"),
    re.compile(r"^id_rsa$"),
    re.compile(r"^id_ed25519$"),
]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _check(name: str, ok: bool, detail: str) -> dict[str, Any]:
    return {"check": name, "ok": bool(ok), "detail": detail}


def validate_submission(root: Path = ROOT, run_canonical: bool = True) -> dict[str, Any]:
    root = Path(root).resolve()
    checks: list[dict[str, Any]] = []

    organizer = root / "transactions.csv"
    results = root / "results.csv"

    # 1. Organizer dataset
    org_exists = organizer.exists() and organizer.is_file()
    org_sha = sha256_file(organizer) if org_exists else None
    checks.append(_check("organizer_dataset_exists", org_exists, str(organizer)))
    checks.append(
        _check(
            "organizer_checksum",
            org_sha == ORGANIZER_SHA256,
            f"sha256={org_sha}",
        )
    )

    # 2. Official results schema/IDs/scores
    res_exists = results.exists() and results.is_file()
    checks.append(_check("official_results_exists", res_exists, str(results)))
    expected_ids: list[str] = []
    if org_exists:
        try:
            org_df = pd.read_csv(organizer, dtype=str)
            expected_ids = org_df["transaction_id"].astype(str).str.strip().tolist()
        except Exception as exc:
            checks.append(_check("organizer_readable", False, str(exc)))
    res_sha = sha256_file(results) if res_exists else None
    checks.append(
        _check(
            "official_results_expected_checksum",
            res_sha == OFFICIAL_RESULTS_SHA256,
            f"sha256={res_sha}",
        )
    )
    rows_data: list[list[str]] = []
    header: list[str] = []
    if res_exists:
        try:
            import csv
            import io

            text = results.read_text(encoding="utf-8")
            parsed = list(csv.reader(io.StringIO(text)))
            if parsed and parsed[-1] == []:
                parsed = parsed[:-1]
            header = parsed[0] if parsed else []
            rows_data = parsed[1:] if len(parsed) > 1 else []
        except Exception as exc:
            checks.append(_check("official_results_readable", False, str(exc)))
    columns_ok = header == ["transaction_id", "risk_score"]
    checks.append(
        _check("official_results_exact_two_columns", columns_ok, f"header={header}")
    )
    row_count_ok = len(rows_data) == 1000
    checks.append(
        _check("official_results_1000_rows", row_count_ok, f"rows={len(rows_data)}")
    )
    two_fields = all(len(r) == 2 for r in rows_data) and bool(rows_data)
    ids = [r[0].strip() for r in rows_data if len(r) == 2]
    scores_text = [r[1].strip() for r in rows_data if len(r) == 2]
    id_set_ok = bool(expected_ids) and len(ids) == len(expected_ids) and set(ids) == set(expected_ids) and len(ids) == len(set(ids))
    checks.append(
        _check(
            "official_results_exact_organizer_id_set",
            two_fields and id_set_ok,
            f"rows={len(ids)} unique={len(set(ids))} expected={len(expected_ids)}",
        )
    )
    integer_ok = bool(scores_text) and all(re.fullmatch(r"\d+", s) for s in scores_text)
    range_ok = integer_ok and all(0 <= int(s) <= 100 for s in scores_text)
    checks.append(
        _check(
            "official_results_integer_scores_0_100",
            integer_ok and range_ok,
            (
                f"min={min(int(s) for s in scores_text) if integer_ok and scores_text else None} "
                f"max={max(int(s) for s in scores_text) if integer_ok and scores_text else None}"
            ),
        )
    )

    # 3. Canonical equality (read-only in-memory run)
    if run_canonical and org_exists:
        try:
            from services.analysis_service import run_pipeline

            canonical = run_pipeline(organizer)
            canonical_map = dict(
                zip(
                    canonical.transactions["transaction_id"].astype(str),
                    canonical.transactions["risk_score"].astype(int),
                )
            )
            file_map = {i: int(s) for i, s in zip(ids, scores_text)} if integer_ok else {}
            mismatch = [i for i, s in canonical_map.items() if file_map.get(i) != s]
            checks.append(
                _check(
                    "official_results_canonical_score_equality",
                    len(canonical_map) == 1000 and len(mismatch) == 0,
                    f"canonical_rows={len(canonical_map)} mismatches={len(mismatch)}",
                )
            )
            # Also verify canonical pipeline itself matches expected checksum bytes.
            from services.export_service import results_csv_bytes

            canonical_sha = hashlib.sha256(
                results_csv_bytes(canonical.transactions)
            ).hexdigest()
            checks.append(
                _check(
                    "canonical_export_checksum",
                    canonical_sha == OFFICIAL_RESULTS_SHA256,
                    f"canonical_sha256={canonical_sha}",
                )
            )
        except Exception as exc:
            checks.append(
                _check(
                    "official_results_canonical_score_equality",
                    False,
                    f"canonical validation error: {type(exc).__name__}: {exc}",
                )
            )
    else:
        checks.append(
            _check(
                "official_results_canonical_score_equality",
                False,
                "canonical validation skipped or organizer missing",
            )
        )

    # 4. Required files/README/requirements
    missing_files = [f for f in REQUIRED_FILES if not (root / f).exists()]
    checks.append(
        _check(
            "required_source_files_present",
            len(missing_files) == 0,
            f"missing={missing_files[:10]}" if missing_files else f"{len(REQUIRED_FILES)} files present",
        )
    )
    readme_path = root / "README.md"
    readme_text = readme_path.read_text(encoding="utf-8", errors="ignore") if readme_path.exists() else ""
    readme_lower = readme_text.lower()
    missing_terms = [t for t in REQUIRED_README_TERMS if t.lower() not in readme_lower]
    checks.append(
        _check(
            "readme_complete",
            readme_path.exists() and len(readme_text.strip()) > 1000 and not missing_terms,
            f"missing_terms={missing_terms}" if missing_terms else f"readme_chars={len(readme_text)}",
        )
    )
    req_path = root / "requirements.txt"
    req_text = req_path.read_text(encoding="utf-8", errors="ignore") if req_path.exists() else ""
    req_pkgs = ["streamlit", "pandas", "numpy", "networkx", "plotly", "pytest"]
    missing_pkgs = [p for p in req_pkgs if p.lower() not in req_text.lower()]
    checks.append(
        _check(
            "requirements_declared",
            req_path.exists() and not missing_pkgs,
            f"missing_packages={missing_pkgs}" if missing_pkgs else req_text.strip().replace("\n", "; "),
        )
    )

    # 5. Accidental credential files / hardcoded secrets scan
    credential_files: list[str] = []
    secret_content_hits: list[str] = []
    skip_dirs = {".git", ".venv", "venv", "__pycache__", ".pytest_cache", "TRACE_LITE_HANDOVER", "TRACE_LITE_MILESTONE_2A_HANDOVER", "TRACE_LITE_MILESTONE_2B_HANDOVER", "outputs"}
    secret_value_patterns = [
        re.compile(r"sk-[A-Za-z0-9]{20,}"),
        re.compile(r"LLM_API_KEY\s*=\s*['\"]?[A-Za-z0-9_\-]{16,}"),
        re.compile(r"api[_-]?key\s*[:=]\s*['\"][A-Za-z0-9_\-]{20,}['\"]", re.IGNORECASE),
    ]
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if any(part in skip_dirs for part in path.parts):
            continue
        rel = path.relative_to(root).as_posix()
        name = path.name
        if any(p.match(name) for p in CREDENTIAL_FILENAME_PATTERNS):
            if not rel.endswith("llm.example.env"):
                credential_files.append(rel)
        if path.stat().st_size > 2_000_000:
            continue
        if path.suffix.lower() in {".png", ".jpg", ".jpeg", ".zip", ".pdf", ".pyc"}:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        # Ignore comment lines (documentation/example placeholders) and the
        # validator's own regex definitions.
        non_comment_lines = [
            ln for ln in text.splitlines() if not ln.lstrip().startswith("#")
        ]
        scan_text = "\n".join(non_comment_lines)
        for pat in secret_value_patterns:
            if pat.search(scan_text):
                if rel == "scripts/validate_submission.py":
                    continue
                secret_content_hits.append(f"{rel}: {pat.pattern}")
    checks.append(
        _check(
            "no_accidental_credential_files",
            len(credential_files) == 0 and len(secret_content_hits) == 0,
            f"files={credential_files[:5]} content_hits={secret_content_hits[:5]}"
            if credential_files or secret_content_hits
            else "none found (example config contains no credentials)",
        )
    )

    # 6. Official processed artifacts cleanliness (informational)
    processed_summary = root / "data" / "processed" / "analysis_summary.json"
    if processed_summary.exists():
        try:
            summary_json = json.loads(processed_summary.read_text(encoding="utf-8"))
            ok = summary_json.get("overview", {}).get("high_risk_transactions") == 42
        except Exception:
            ok = False
        checks.append(
            _check(
                "official_processed_summary_present",
                ok,
                str(processed_summary),
            )
        )
    all_ok = all(c["ok"] for c in checks)
    return {
        "validator": "TRACE Lite Milestone 2B submission validator",
        "read_only": True,
        "root": str(root),
        "all_checks_pass": bool(all_ok),
        "passed": sum(1 for c in checks if c["ok"]),
        "total": len(checks),
        "checks": checks,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", default=None, help="Optional JSON report output path (outside official files)")
    parser.add_argument("--skip-canonical", action="store_true")
    args = parser.parse_args()
    report = validate_submission(ROOT, run_canonical=not args.skip_canonical)
    for c in report["checks"]:
        print(f"{'PASS' if c['ok'] else 'FAIL'} {c['check']}: {c['detail']}")
    print(f"\nRESULT: {'PASS' if report['all_checks_pass'] else 'FAIL'} ({report['passed']}/{report['total']} checks)")
    if args.json:
        out = Path(args.json)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return 0 if report["all_checks_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
