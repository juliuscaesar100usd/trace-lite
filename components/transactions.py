"""Transaction Analysis page component (Milestone 2A UI integration)."""

from __future__ import annotations

from typing import Any

import pandas as pd
import streamlit as st

from components.theme import (
    esc,
    format_kzt,
    render_disclaimer,
    risk_badge,
    risk_score_bar,
    section_title,
)
from core.constants import RISK_LEVEL_HIGH, RISK_LEVEL_LOW, RISK_LEVEL_MEDIUM
from services.analysis_service import AnalysisResult
from services.investigation_service import get_entity_evidence
from services.report_service import report_csv_bytes, report_filename, report_pdf_bytes
from services.review_queue import is_in_review_queue, mark_for_review_in_state

SORT_OPTIONS = {
    "Risk score (high to low)": ("risk_score", False),
    "Amount (high to low)": ("amount", False),
    "Timestamp (newest first)": ("timestamp", False),
    "Timestamp (oldest first)": ("timestamp", True),
    "Transaction ID (A→Z)": ("transaction_id", True),
}


def _open_pattern_in_network(pattern_id: str) -> None:
    st.session_state["nav_page"] = "Network Analysis"
    st.session_state["network_pattern_select"] = pattern_id


def _open_account(account: str) -> None:
    st.session_state["nav_page"] = "Account Investigation"
    st.session_state["account_search"] = ""
    st.session_state["account_detail_select"] = str(account)


def _open_copilot(tx_id: str) -> None:
    st.session_state["nav_page"] = "Investigation Copilot"
    st.session_state["copilot_request_type"] = "transaction"
    st.session_state["copilot_request_id"] = str(tx_id)


def _apply_filters(
    tx: pd.DataFrame,
    search: str,
    levels: list[str],
    account: str,
    channels: list[str],
    min_score: int,
    sort_label: str,
) -> pd.DataFrame:
    out = tx.copy()
    if search.strip():
        out = out[
            out["transaction_id"].astype(str).str.contains(search.strip(), case=False, regex=False)
        ]
    if levels:
        out = out[out["risk_level"].isin(levels)]
    if account != "All accounts":
        out = out[
            (out["sender_account"].astype(str) == account)
            | (out["receiver_account"].astype(str) == account)
        ]
    if channels:
        out = out[out["channel"].astype(str).isin(channels)]
    out = out[out["risk_score"] >= int(min_score)]
    sort_col, ascending = SORT_OPTIONS.get(sort_label, ("risk_score", False))
    return out.sort_values(
        [sort_col, "transaction_id"], ascending=[ascending, True], kind="mergesort"
    )


def _pattern_labels(ids: Any, pattern_by_id: dict[str, dict[str, Any]]) -> str:
    if not isinstance(ids, (list, tuple)):
        return str(ids or "")
    parts = []
    for pid in ids:
        p = pattern_by_id.get(str(pid))
        if p:
            parts.append(f"{p['pattern_type']}[{pid}]")
        else:
            parts.append(str(pid))
    return ", ".join(parts)


def render_transactions(result: AnalysisResult) -> None:
    tx = result.transactions
    accounts = result.accounts
    pattern_by_id = {str(p["pattern_id"]): p for p in result.patterns}

    st.markdown(
        '<div class="trace-page-title">Transaction Analysis</div>'
        '<div class="trace-page-subtitle">Filter, sort and inspect every accepted '
        'transaction with its deterministic risk score, evidence-family contribution '
        'breakdown and linked patterns.</div>',
        unsafe_allow_html=True,
    )
    render_disclaimer()

    f1, f2, f3 = st.columns([1.1, 1.4, 1.0])
    with f1:
        search = st.text_input(
            "Search transaction ID", placeholder="e.g. T000250", key="tx_search"
        )
        levels = st.multiselect(
            "Risk level",
            options=[RISK_LEVEL_HIGH, RISK_LEVEL_MEDIUM, RISK_LEVEL_LOW],
            default=[RISK_LEVEL_HIGH, RISK_LEVEL_MEDIUM, RISK_LEVEL_LOW],
            key="tx_levels",
        )
    with f2:
        acct_meta = accounts.set_index("account")[
            ["risk_score", "risk_level", "primary_role"]
        ].to_dict("index")
        all_accounts = (
            accounts.sort_values(["risk_score", "account"], ascending=[False, True])["account"]
            .astype(str)
            .tolist()
        )

        def _acct_label(acct: str) -> str:
            if acct == "All accounts":
                return "All accounts"
            meta = acct_meta.get(acct, {})
            if meta:
                return (
                    f"{acct} · {meta.get('risk_level', '')} "
                    f"({int(meta.get('risk_score', 0))}) · {meta.get('primary_role', '')}"
                )
            return acct

        account = st.selectbox(
            "Filter by account (sender or receiver)",
            options=["All accounts"] + all_accounts,
            format_func=_acct_label,
            key="tx_account",
        )
        channels = st.multiselect(
            "Channel",
            options=sorted(tx["channel"].astype(str).unique().tolist()),
            default=sorted(tx["channel"].astype(str).unique().tolist()),
            key="tx_channels",
        )
    with f3:
        min_score = st.slider("Minimum risk score", 0, 100, 0, step=1, key="tx_min_score")
        sort_label = st.selectbox(
            "Sort by", options=list(SORT_OPTIONS.keys()), index=0, key="tx_sort"
        )

    filtered = _apply_filters(tx, search, levels, account, channels, min_score, sort_label)

    st.caption(
        f"Showing **{len(filtered):,}** of **{len(tx):,}** transactions. "
        "Risk scores are the canonical values exported to results.csv."
    )
    if len(filtered) == 0:
        st.info("No transactions match the current filters.")
        return

    table = filtered[
        [
            "transaction_id",
            "timestamp",
            "sender_account",
            "receiver_account",
            "amount",
            "channel",
            "risk_score",
            "risk_level",
            "triggered_features",
            "pattern_ids",
            "explanation",
        ]
    ].copy()
    table["timestamp"] = table["timestamp"].dt.strftime("%Y-%m-%d %H:%M")
    table["indicators"] = table["triggered_features"].map(lambda x: ", ".join(list(x)))
    table["patterns"] = table["pattern_ids"].map(
        lambda x: _pattern_labels(x, pattern_by_id)
    )
    table = table.drop(columns=["triggered_features", "pattern_ids"])
    table = table.rename(
        columns={
            "transaction_id": "Transaction ID",
            "timestamp": "Timestamp",
            "sender_account": "Sender",
            "receiver_account": "Receiver",
            "amount": "Amount (KZT)",
            "channel": "Channel",
            "risk_score": "Risk score",
            "risk_level": "Risk level",
            "indicators": "Triggered indicators",
            "patterns": "Linked patterns",
            "explanation": "Explanation",
        }
    )
    st.dataframe(
        table,
        hide_index=True,
        width="stretch",
        height=min(560, max(120, 38 + 35 * min(len(table), 14))),
        column_config={
            "Risk score": st.column_config.ProgressColumn(
                "Risk score", min_value=0, max_value=100, format="%d"
            ),
            "Amount (KZT)": st.column_config.NumberColumn("Amount (KZT)", format="%.0f"),
            "Linked patterns": st.column_config.TextColumn("Linked patterns", width="medium"),
            "Explanation": st.column_config.TextColumn("Explanation", width="large"),
        },
    )

    section_title("Transaction detail")
    exact_match = None
    if search.strip():
        matches = filtered[
            filtered["transaction_id"].astype(str).str.lower()
            == search.strip().lower()
        ]
        if len(matches):
            exact_match = str(matches.iloc[0]["transaction_id"])
    options = filtered["transaction_id"].astype(str).tolist()
    default_index = options.index(exact_match) if exact_match in options else 0
    selected_id = st.selectbox(
        "Select a transaction to inspect",
        options=options,
        index=default_index,
        key="tx_detail_select",
    )
    selected = tx[tx["transaction_id"].astype(str) == str(selected_id)]
    if len(selected) == 0:
        return
    row = selected.iloc[0]

    sender_meta = acct_meta.get(str(row["sender_account"]), {})
    receiver_meta = acct_meta.get(str(row["receiver_account"]), {})
    row_patterns = [
        pattern_by_id[str(pid)]
        for pid in list(row.get("pattern_ids", []) or [])
        if str(pid) in pattern_by_id
    ]
    extra_ind = list(row.get("additional_triggered_features", []) or [])

    left, right = st.columns([0.95, 1.45])
    with left:
        indicator_list = list(row["triggered_features"])
        badge = risk_badge(row["risk_level"], row["risk_score"])
        reasons_html = "".join(
            f"<li>{esc(r)}</li>" for r in list(row["reasons"])
        )
        extra_text = (
            f'<div class="trace-muted" style="margin-top:0.25rem;">'
            f'+{len(extra_ind)} more triggered indicator(s): '
            f'{esc(", ".join(extra_ind))} — see breakdown.</div>'
            if extra_ind
            else ""
        )
        st.markdown(
            f"""
<div class="trace-card">
  <h4>Transaction {esc(row['transaction_id'])}</h4>
  <div style="margin-bottom:0.45rem;">{badge}</div>
  {risk_score_bar(int(row['risk_score']), str(row['risk_level']))}
  <div class="trace-kv" style="margin-top:0.7rem;">
    <div><div class="k">Amount</div><div class="v">{esc(format_kzt(row['amount']))}</div></div>
    <div><div class="k">Timestamp</div><div class="v">{esc(row['timestamp'].strftime('%Y-%m-%d %H:%M:%S'))}</div></div>
    <div><div class="k">Channel</div><div class="v">{esc(row['channel'])}</div></div>
    <div><div class="k">City</div><div class="v">{esc(row['city'])}</div></div>
    <div><div class="k">Sender (role)</div><div class="v">{esc(row['sender_account'])} · {esc(sender_meta.get('primary_role', 'n/a'))}</div></div>
    <div><div class="k">Receiver (role)</div><div class="v">{esc(row['receiver_account'])} · {esc(receiver_meta.get('primary_role', 'n/a'))}</div></div>
    <div><div class="k">Sender account age</div><div class="v">{esc(int(row['sender_account_age_days'])) if pd.notna(row['sender_account_age_days']) else 'n/a'} days</div></div>
    <div><div class="k">Triggered indicators / linked patterns</div><div class="v">{len(indicator_list)} / {len(row_patterns)}</div></div>
  </div>
  <div class="k" style="font-size:0.72rem;color:#64748b;text-transform:uppercase;letter-spacing:0.03em;margin-top:0.4rem;">Why this score (1–3 concise evidence reasons)</div>
  <ul class="reason-list">{reasons_html}</ul>
  {extra_text}
</div>
""",
            unsafe_allow_html=True,
        )
        nav_cols = st.columns([1.0, 1.0])
        with nav_cols[0]:
            st.button(
                "Investigate sender account →",
                on_click=_open_account,
                args=(str(row["sender_account"]),),
                key=f"tx_open_sender_{row['transaction_id']}",
                width="stretch",
            )
        with nav_cols[1]:
            st.button(
                "Investigate receiver account →",
                on_click=_open_account,
                args=(str(row["receiver_account"]),),
                key=f"tx_open_receiver_{row['transaction_id']}",
                width="stretch",
            )
        nav_cols2 = st.columns([1.0, 1.0])
        with nav_cols2[0]:
            if row_patterns:
                st.button(
                    "Open linked pattern in Network Analysis →",
                    on_click=_open_pattern_in_network,
                    args=(str(row_patterns[0]["pattern_id"]),),
                    key=f"tx_open_pattern_{row['transaction_id']}",
                    type="secondary",
                    width="stretch",
                )
        with nav_cols2[1]:
            st.button(
                "Open in Investigation Copilot →",
                on_click=_open_copilot,
                args=(str(row["transaction_id"]),),
                key=f"tx_open_copilot_{row['transaction_id']}",
                type="primary",
                width="stretch",
            )
        review_cols = st.columns([1.0, 1.0, 1.0])
        tx_id_str = str(row["transaction_id"])
        queued = is_in_review_queue(st.session_state, result, "transaction", tx_id_str)
        with review_cols[0]:
            if st.button(
                "Marked for review" if queued else "Mark for review",
                key=f"tx_mark_review_{tx_id_str}",
                disabled=queued,
                width="stretch",
            ):
                _, created = mark_for_review_in_state(
                    st.session_state, result, "transaction", tx_id_str
                )
                st.session_state["tx_review_message"] = (
                    "Added transaction to Review Queue (To review). Canonical score unchanged."
                    if created
                    else "Already in Review Queue; no duplicate created."
                )
                st.rerun()
        if st.session_state.get("tx_review_message"):
            st.success(st.session_state["tx_review_message"])
            st.session_state.pop("tx_review_message", None)
        try:
            tx_packet = get_entity_evidence(result, "transaction", tx_id_str)
            report_note = str(
                st.session_state.get(f"tx_report_note_{tx_id_str}", "") or ""
            )
            with review_cols[1]:
                st.download_button(
                    "Report CSV",
                    data=report_csv_bytes(tx_packet, analyst_note=report_note),
                    file_name=report_filename("transaction", tx_id_str, "csv"),
                    mime="text/csv",
                    key=f"tx_report_csv_{tx_id_str}",
                    width="stretch",
                )
            with review_cols[2]:
                st.download_button(
                    "Report PDF",
                    data=report_pdf_bytes(tx_packet, analyst_note=report_note),
                    file_name=report_filename("transaction", tx_id_str, "pdf"),
                    mime="application/pdf",
                    key=f"tx_report_pdf_{tx_id_str}",
                    width="stretch",
                )
        except Exception:
            pass

    with right:
        section_title("Indicator breakdown (effective score contributions)")
        inds = list(row["indicators"])
        breakdown = pd.DataFrame(
            [
                {
                    "Indicator": ind.get("label", ind.get("feature")),
                    "Family": ind.get("evidence_family", ""),
                    "Triggered": "Yes" if ind.get("triggered") else "No",
                    "Severity": float(ind.get("severity", 0.0)),
                    "Weight": int(ind.get("weight", 0)),
                    "Raw weighted": float(
                        ind.get("raw_weighted_contribution", ind.get("contribution", 0.0))
                    ),
                    "Effective contribution": float(ind.get("contribution", 0.0)),
                    "Pattern IDs": ", ".join(ind.get("pattern_ids", [])),
                    "Related IDs": ", ".join(ind.get("related_ids", [])[:6]),
                    "Trigger": ind.get("trigger", ""),
                    "Explanation": ind.get("explanation", ""),
                }
                for ind in inds
            ]
        )
        breakdown = breakdown.sort_values(
            ["Triggered", "Effective contribution"],
            ascending=[False, False],
            kind="mergesort",
        )
        st.dataframe(
            breakdown,
            hide_index=True,
            width="stretch",
            height=min(480, max(160, 38 + 32 * len(breakdown))),
            column_config={
                "Severity": st.column_config.NumberColumn("Severity", format="%.2f"),
                "Raw weighted": st.column_config.NumberColumn("Raw weighted", format="%.2f"),
                "Effective contribution": st.column_config.NumberColumn(
                    "Effective contribution", format="%.2f"
                ),
                "Trigger": st.column_config.TextColumn("Trigger", width="medium"),
                "Explanation": st.column_config.TextColumn("Explanation", width="large"),
            },
        )
        st.caption(
            "Effective contribution applies evidence-family diminishing returns "
            "(decay = "
            f"{float(result.config.family_decay):.2f}); the capped sum of effective "
            f"contributions equals the risk score ({int(row['risk_score'])})."
        )

    if row_patterns:
        with st.expander(f"Linked patterns & limitations ({len(row_patterns)})"):
            for p in row_patterns:
                overlap = p.get("overlap", {}).get("pattern_ids", [])
                st.markdown(
                    f"**{p['pattern_id']} · {p['pattern_label']} · strength "
                    f"{float(p['strength']):.2f} · risk {p.get('pattern_risk_score', 'n/a')}**  \n"
                    f"{p.get('explanation', '')}  \n"
                    f"*Limitation:* {p.get('limitations', '')}"
                    + (
                        f"  \n*Overlaps with:* {', '.join(overlap[:8])}"
                        if overlap
                        else ""
                    )
                )
                rel_df = pd.DataFrame(p.get("directed_relations", []))
                if len(rel_df):
                    st.dataframe(rel_df, hide_index=True, width="stretch")

    triggered_evidence = {
        ind["feature"]: ind["evidence"] for ind in row["indicators"] if ind.get("triggered")
    }
    with st.expander("Raw indicator evidence (computed values)"):
        if triggered_evidence:
            st.json(triggered_evidence)
        else:
            st.write("No indicator was triggered for this transaction.")
