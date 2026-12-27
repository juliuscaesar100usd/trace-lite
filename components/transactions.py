"""Transaction Analysis page component."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from components.theme import (
    esc,
    format_kzt,
    render_disclaimer,
    render_reasons,
    risk_badge,
    risk_score_bar,
    section_title,
)
from core.constants import RISK_LEVEL_ORDER, RISK_LEVEL_HIGH, RISK_LEVEL_MEDIUM, RISK_LEVEL_LOW
from services.analysis_service import AnalysisResult

SORT_OPTIONS = {
    "Risk score (high to low)": ("risk_score", False),
    "Amount (high to low)": ("amount", False),
    "Timestamp (newest first)": ("timestamp", False),
    "Timestamp (oldest first)": ("timestamp", True),
    "Transaction ID (A→Z)": ("transaction_id", True),
}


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


def render_transactions(result: AnalysisResult) -> None:
    tx = result.transactions
    accounts = result.accounts

    st.markdown(
        '<div class="trace-page-title">Transaction Analysis</div>'
        '<div class="trace-page-subtitle">Filter, sort and inspect every accepted '
        'transaction with its deterministic risk score and indicator evidence.</div>',
        unsafe_allow_html=True,
    )
    render_disclaimer()

    f1, f2, f3 = st.columns([1.1, 1.4, 1.0])
    with f1:
        search = st.text_input(
            "Search transaction ID", placeholder="e.g. TXN000250", key="tx_search"
        )
        levels = st.multiselect(
            "Risk level",
            options=[RISK_LEVEL_HIGH, RISK_LEVEL_MEDIUM, RISK_LEVEL_LOW],
            default=[RISK_LEVEL_HIGH, RISK_LEVEL_MEDIUM, RISK_LEVEL_LOW],
            key="tx_levels",
        )
    with f2:
        acct_meta = accounts.set_index("account")[
            ["risk_score", "risk_level"]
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
                return f"{acct} · {meta.get('risk_level', '')} ({int(meta.get('risk_score', 0))})"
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
            "explanation",
        ]
    ].copy()
    table["timestamp"] = table["timestamp"].dt.strftime("%Y-%m-%d %H:%M")
    table["indicators"] = table["triggered_features"].map(lambda x: ", ".join(list(x)))
    table = table.drop(columns=["triggered_features"])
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
            "explanation": "Explanation",
        }
    )
    st.dataframe(
        table,
        hide_index=True,
        width="stretch",
        height=420,
        column_config={
            "Risk score": st.column_config.ProgressColumn(
                "Risk score", min_value=0, max_value=100, format="%d"
            ),
            "Amount (KZT)": st.column_config.NumberColumn("Amount (KZT)", format="%.0f"),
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

    left, right = st.columns([0.95, 1.45])
    with left:
        indicator_list = list(row["triggered_features"])
        badge = risk_badge(row["risk_level"], row["risk_score"])
        reasons_html = "".join(
            f"<li>{esc(r)}</li>" for r in list(row["reasons"])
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
    <div><div class="k">Sender</div><div class="v">{esc(row['sender_account'])}</div></div>
    <div><div class="k">Receiver</div><div class="v">{esc(row['receiver_account'])}</div></div>
    <div><div class="k">Sender account age</div><div class="v">{esc(int(row['sender_account_age_days'])) if pd.notna(row['sender_account_age_days']) else 'n/a'} days</div></div>
    <div><div class="k">Triggered indicators</div><div class="v">{len(indicator_list)}</div></div>
  </div>
  <div class="k" style="font-size:0.72rem;color:#64748b;text-transform:uppercase;letter-spacing:0.03em;margin-top:0.4rem;">Why this score (1–3 reasons)</div>
  <ul class="reason-list">{reasons_html}</ul>
</div>
""",
            unsafe_allow_html=True,
        )
    with right:
        section_title("Indicator breakdown")
        inds = list(row["indicators"])
        breakdown = pd.DataFrame(
            [
                {
                    "Indicator": ind.get("label", ind.get("feature")),
                    "Triggered": "Yes" if ind.get("triggered") else "No",
                    "Severity": float(ind.get("severity", 0.0)),
                    "Weight": int(ind.get("weight", 0)),
                    "Contribution": float(ind.get("contribution", 0.0)),
                    "Explanation": ind.get("explanation", ""),
                }
                for ind in inds
            ]
        )
        breakdown = breakdown.sort_values(
            ["Triggered", "Contribution"], ascending=[False, False], kind="mergesort"
        )
        st.dataframe(
            breakdown,
            hide_index=True,
            width="stretch",
            height=min(330, 38 + 35 * len(breakdown)),
            column_config={
                "Severity": st.column_config.NumberColumn("Severity", format="%.2f"),
                "Contribution": st.column_config.NumberColumn("Contribution", format="%.2f"),
                "Explanation": st.column_config.TextColumn("Explanation", width="large"),
            },
        )

    triggered_evidence = {
        ind["feature"]: ind["evidence"] for ind in row["indicators"] if ind.get("triggered")
    }
    with st.expander("Raw indicator evidence (computed values)"):
        if triggered_evidence:
            st.json(triggered_evidence)
        else:
            st.write("No indicator was triggered for this transaction.")
