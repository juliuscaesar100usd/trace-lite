"""Export page component: canonical results.csv generation and validation."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import streamlit as st

from components.theme import esc, format_int, format_kzt, render_disclaimer, section_title
from core.exceptions import ExportValidationError
from services.analysis_service import AnalysisResult
from services.export_service import (
    results_csv_bytes,
    validate_canonical_against_file,
    validate_results_csv,
)
from services.publication_policy import (
    PublicationPolicyError,
    publish_official_results,
)

ROOT = Path(__file__).resolve().parents[1]
ROOT_RESULTS = ROOT / "results.csv"


def _status_pill(ok: bool, ok_text: str = "PASS", bad_text: str = "CHECK") -> str:
    cls = "ok" if ok else "bad"
    return f'<span class="trace-status-pill {cls}">{ok_text if ok else bad_text}</span>'


def render_exports(
    result: AnalysisResult,
    can_publish_root: bool = False,
    source_bytes: bytes | None = None,
) -> None:
    tx = result.transactions
    st.markdown(
        '<div class="trace-page-title">Export</div>'
        '<div class="trace-page-subtitle">Generate and validate the canonical '
        '<code>results.csv</code> (exactly two columns: '
        '<code>transaction_id,risk_score</code>).</div>',
        unsafe_allow_html=True,
    )
    render_disclaimer()

    content = results_csv_bytes(tx)
    expected_ids = tx["transaction_id"].astype(str).tolist()
    expected_scores = [int(x) for x in tx["risk_score"].tolist()]
    in_memory = validate_results_csv(
        content,
        expected_transaction_ids=expected_ids,
        expected_scores=expected_scores,
    )

    st.markdown(
        f'<div class="trace-note">Scores shown in the dashboard and written to '
        f'<code>results.csv</code> come from the same canonical analysis result. '
        f'Current dataset: <b>{esc(result.source_name)}</b> · '
        f'{format_int(len(tx))} transactions · '
        f'root file: <code>{ROOT_RESULTS}</code>.</div>',
        unsafe_allow_html=True,
    )

    col_a, col_b = st.columns([1.15, 1.0])
    with col_a:
        section_title("Publish / download results.csv")
        st.write(
            "Download always exports the exact canonical CSV for the currently "
            "loaded dataset and configuration. Publishing to the root "
            "`results.csv` is **protected**: it is enabled only for the "
            "organizer `transactions.csv` dataset with the default analysis "
            "configuration, and requires explicit confirmation."
        )
        if not can_publish_root:
            st.info(
                "Root publishing is locked for uploaded datasets or non-default "
                "settings. Switch to the organizer default dataset and default "
                "settings to publish, or use Download results.csv below."
            )
        confirm = st.checkbox(
            "I confirm overwriting root results.csv with this canonical analysis",
            key="export_confirm_overwrite_root",
            disabled=not can_publish_root,
        )
        if st.button(
            "Generate / regenerate root results.csv",
            key="export_generate_root",
            type="primary",
            disabled=not (can_publish_root and confirm),
        ):
            try:
                report = publish_official_results(
                    tx,
                    result.config,
                    source_bytes=source_bytes,
                    explicit_intent=confirm,
                    write_processed=False,
                )
                st.session_state["export_message"] = (
                    f"Validated and wrote {report['path']} — "
                    f"{report['row_count']} rows, scores match canonical analysis "
                    f"(sha256 {report['sha256']})."
                )
            except (ExportValidationError, PublicationPolicyError) as exc:
                st.session_state["export_message"] = f"Export validation failed: {exc}"
        if st.session_state.get("export_message"):
            msg = st.session_state["export_message"]
            if msg.startswith("Validated"):
                st.success(msg)
            else:
                st.error(msg)

        st.download_button(
            "Download results.csv",
            data=content,
            file_name="results.csv",
            mime="text/csv",
            key="export_download_results",
            width="stretch",
        )
        st.caption(
            "Download uses the exact canonical CSV bytes for the currently loaded "
            "dataset and configuration."
        )

        with st.expander("Additional analyst exports (optional)"):
            tx_export = tx[
                [
                    "transaction_id",
                    "timestamp",
                    "sender_account",
                    "receiver_account",
                    "amount",
                    "channel",
                    "city",
                    "risk_score",
                    "risk_level",
                    "triggered_features",
                    "pattern_ids",
                    "explanation",
                ]
            ].copy()
            tx_export["triggered_features"] = tx_export["triggered_features"].map(
                lambda x: "; ".join(list(x))
            )
            tx_export["pattern_ids"] = tx_export["pattern_ids"].map(
                lambda x: "; ".join(list(x)) if isinstance(x, (list, tuple)) else str(x)
            )
            st.download_button(
                "Download transactions_with_risk.csv",
                data=tx_export.to_csv(index=False).encode("utf-8"),
                file_name="transactions_with_risk.csv",
                mime="text/csv",
                key="export_download_tx_enriched",
            )
            acc_export = result.accounts[
                [
                    "account",
                    "risk_score",
                    "risk_level",
                    "primary_role",
                    "account_roles",
                    "incoming_count",
                    "outgoing_count",
                    "total_received",
                    "total_sent",
                    "unique_counterparties",
                    "potential_intermediary",
                    "triggered_features",
                    "pattern_ids",
                    "explanation",
                ]
            ].copy()
            acc_export["triggered_features"] = acc_export["triggered_features"].map(
                lambda x: "; ".join(list(x))
            )
            acc_export["account_roles"] = acc_export["account_roles"].map(
                lambda x: "; ".join(list(x)) if isinstance(x, (list, tuple)) else str(x)
            )
            acc_export["pattern_ids"] = acc_export["pattern_ids"].map(
                lambda x: "; ".join(list(x)) if isinstance(x, (list, tuple)) else str(x)
            )
            st.download_button(
                "Download accounts_with_risk.csv",
                data=acc_export.to_csv(index=False).encode("utf-8"),
                file_name="accounts_with_risk.csv",
                mime="text/csv",
                key="export_download_accounts_enriched",
            )
            if result.patterns:
                st.download_button(
                    "Download patterns.json",
                    data=json.dumps(
                        result.patterns, indent=2, ensure_ascii=False, default=str
                    ).encode("utf-8"),
                    file_name="patterns.json",
                    mime="application/json",
                    key="export_download_patterns",
                )
                st.download_button(
                    "Download patterns.csv",
                    data=result.patterns_df.to_csv(index=False).encode("utf-8"),
                    file_name="patterns.csv",
                    mime="text/csv",
                    key="export_download_patterns_csv",
                )
            if result.chains:
                st.download_button(
                    "Download chains.json",
                    data=json.dumps(
                        result.chains, indent=2, ensure_ascii=False, default=str
                    ).encode("utf-8"),
                    file_name="chains.json",
                    mime="application/json",
                    key="export_download_chains",
                )

    with col_b:
        section_title("In-memory export validation")
        checks = [
            ("Exactly two columns named transaction_id, risk_score", in_memory["columns_exact"]),
            ("One row per valid transaction", in_memory["row_count"] == len(tx) and in_memory["row_count"] > 0),
            ("Transaction IDs complete and unique", in_memory["ids_match_canonical"] and in_memory["unique_ids"]),
            ("Scores numeric in range 0–100", in_memory["scores_in_range"]),
            ("Exported scores match canonical analysis exactly", in_memory["scores_match_canonical"]),
        ]
        rows_html = "".join(
            f'<div style="display:flex;justify-content:space-between;gap:0.5rem;padding:0.28rem 0;border-bottom:1px solid #eef2f6;">'
            f'<span style="font-size:0.84rem;color:#1e293b;">{label}</span>{_status_pill(ok)}</div>'
            for label, ok in checks
        )
        st.markdown(f'<div class="trace-card">{rows_html}</div>', unsafe_allow_html=True)
        if in_memory["issues"]:
            st.error("; ".join(in_memory["issues"][:5]))

        scores = tx["risk_score"].astype(float)
        st.markdown(
            f'<div class="trace-card"><div class="trace-kv">'
            f'<div><div class="k">Row count</div><div class="v">{format_int(in_memory["row_count"])}</div></div>'
            f'<div><div class="k">Min score</div><div class="v">{scores.min():.0f}</div></div>'
            f'<div><div class="k">Mean score</div><div class="v">{scores.mean():.2f}</div></div>'
            f'<div><div class="k">Max score</div><div class="v">{scores.max():.0f}</div></div>'
            f'<div><div class="k">Transactions</div><div class="v">{format_int(len(tx))}</div></div>'
            f'<div><div class="k">Total volume</div><div class="v">{format_kzt(tx["amount"].sum())}</div></div>'
            f'</div></div>',
            unsafe_allow_html=True,
        )

    section_title("Root results.csv status")
    root_report = validate_canonical_against_file(tx, ROOT_RESULTS)
    root_ok = bool(root_report["valid"])
    columns = root_report.get("column_names", [])
    st.markdown(
        f'<div class="trace-card">'
        f'<div style="display:flex;justify-content:space-between;align-items:center;gap:0.6rem;flex-wrap:wrap;">'
        f'<div><b>{ROOT_RESULTS}</b><br>'
        f'<span class="trace-muted">Columns: <code>{",".join(columns) if columns else "n/a"}</code> · '
        f'Rows: {format_int(root_report.get("row_count", 0))} · '
        f'Score range: {root_report.get("min_score", "n/a")}–{root_report.get("max_score", "n/a")}</span></div>'
        f'{_status_pill(root_ok, "CURRENT & VALID", "STALE / NOT VALID")}</div>'
        f'</div>',
        unsafe_allow_html=True,
    )
    if not root_ok:
        issues = root_report.get("issues", [])
        if can_publish_root:
            st.warning(
                "Root results.csv does not currently match the loaded canonical analysis. "
                + (" ".join(issues[:3]) if issues else "Confirm and publish above.")
            )
        else:
            st.info(
                "The loaded analysis differs from the protected root results.csv. "
                "Root publishing is disabled for this dataset/configuration; use "
                "Download results.csv above."
            )

    section_title("results.csv preview (first 15 rows)")
    preview_lines = content.decode("utf-8").splitlines()[:16]
    preview_df = pd.read_csv(pd.io.common.StringIO("\n".join(preview_lines)))
    st.dataframe(preview_df, hide_index=True, width="stretch")
    st.caption(
        "Schema is strictly enforced: no index column, no risk-level column, no "
        "explanation column, no metadata rows. All scores are integers 0–100."
    )
