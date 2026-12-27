"""Account Investigation page component."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from components.theme import (
    esc,
    format_kzt,
    metric_card,
    metric_grid,
    render_disclaimer,
    render_reasons,
    risk_badge,
    risk_score_bar,
    section_title,
)
from services.analysis_service import AnalysisResult


def _open_in_network(account: str) -> None:
    st.session_state["nav_page"] = "Network Analysis"
    st.session_state["network_account_select"] = account


def render_accounts(result: AnalysisResult) -> None:
    accounts = result.accounts
    tx = result.transactions

    st.markdown(
        '<div class="trace-page-title">Account Investigation</div>'
        '<div class="trace-page-subtitle">Investigate account-level risk, forwarding '
        'behaviour, counterparties and every related transaction.</div>',
        unsafe_allow_html=True,
    )
    render_disclaimer()

    sorted_accounts = accounts.sort_values(
        ["risk_score", "account"], ascending=[False, True], kind="mergesort"
    )
    all_ids = sorted_accounts["account"].astype(str).tolist()

    search_col, select_col = st.columns([1.0, 1.6])
    with search_col:
        search = st.text_input(
            "Search account ID", placeholder="e.g. ACC-100246", key="account_search"
        )
    filtered_ids = [
        a for a in all_ids if not search.strip() or search.strip().lower() in a.lower()
    ]
    with select_col:
        if not filtered_ids:
            st.info("No account matches that search.")
            return
        selected = st.selectbox(
            "Select account (sorted by risk score)",
            options=filtered_ids,
            index=0,
            key="account_detail_select",
        )

    row = sorted_accounts[sorted_accounts["account"].astype(str) == str(selected)].iloc[0]
    reasons = list(row["reasons"])
    is_intermediary = bool(row.get("potential_intermediary", False))
    age = row.get("sender_age_days_min")
    age_text = f"{float(age):.0f} days" if pd.notna(age) else "unknown"
    avg_delay = row.get("avg_forward_delay_minutes")
    delay_text = f"{float(avg_delay):.1f} min" if pd.notna(avg_delay) else "n/a"

    pill = (
        '<span class="trace-status-pill warn">Potential intermediary</span>'
        if is_intermediary
        else '<span class="trace-status-pill ok">Not flagged as intermediary</span>'
    )
    st.markdown(
        f'<div style="display:flex;align-items:center;gap:0.6rem;flex-wrap:wrap;margin:0.2rem 0 0.6rem 0;">'
        f'<span style="font-size:1.25rem;font-weight:750;color:#0f172a;">{esc(row["account"])}</span>'
        f'{risk_badge(row["risk_level"], row["risk_score"])}{pill}</div>',
        unsafe_allow_html=True,
    )

    metric_grid(
        [
            metric_card("Risk score", f"{int(row['risk_score'])}/100", f"{row['risk_level']} risk"),
            metric_card("Incoming transactions", f"{int(row['incoming_count'])}", "received transfers"),
            metric_card("Outgoing transactions", f"{int(row['outgoing_count'])}", "sent transfers"),
            metric_card("Total received", format_kzt(row["total_received"]), f"median {format_kzt(row['median_incoming_amount']) if pd.notna(row['median_incoming_amount']) else 'n/a'}"),
            metric_card("Total sent", format_kzt(row["total_sent"]), f"median {format_kzt(row['median_outgoing_amount']) if pd.notna(row['median_outgoing_amount']) else 'n/a'}"),
            metric_card("Unique counterparties", f"{int(row['unique_counterparties'])}", f"{int(row['unique_incoming_counterparties'])} in · {int(row['unique_outgoing_counterparties'])} out"),
            metric_card("Forwarded volume", f"{float(row['forwarded_volume_ratio']) * 100:.0f}%", f"fastest delay {row['min_forward_delay_minutes']:.0f} min" if pd.notna(row['min_forward_delay_minutes']) else "no forwarding event"),
            metric_card("Rapid transfer events", f"{int(row['rapid_transfer_count'])}", "fast-forward linked transactions"),
        ]
    )

    left, right = st.columns([0.95, 1.45])
    with left:
        reasons_html = "".join(f"<li>{esc(r)}</li>" for r in reasons)
        st.markdown(
            f"""
<div class="trace-card">
  <h4>Account risk assessment</h4>
  {risk_score_bar(int(row['risk_score']), str(row['risk_level']))}
  <div class="trace-kv" style="margin-top:0.7rem;">
    <div><div class="k">Pass-through ratio</div><div class="v">{float(row['pass_through_ratio']) * 100:.0f}%</div></div>
    <div><div class="k">Avg forward delay</div><div class="v">{esc(delay_text)}</div></div>
    <div><div class="k">Layering events</div><div class="v">{int(row['layering_event_count'])}</div></div>
    <div><div class="k">Fan-in max (24h)</div><div class="v">{int(row['fan_in_24h_max'])} senders</div></div>
    <div><div class="k">Max outgoing in window</div><div class="v">{int(row['max_outgoing_1h'])}</div></div>
    <div><div class="k">High-deviation outgoing</div><div class="v">{int(row['high_deviation_outgoing_count'])} / {int(row['outgoing_count'])}</div></div>
    <div><div class="k">Sender account age</div><div class="v">{esc(age_text)}</div></div>
    <div><div class="k">Betweenness centrality</div><div class="v">{float(row.get('betweenness_centrality', 0.0)):.4f}</div></div>
  </div>
  <div class="k" style="font-size:0.72rem;color:#64748b;text-transform:uppercase;letter-spacing:0.03em;margin-top:0.4rem;">Why this score (1–3 reasons)</div>
  <ul class="reason-list">{reasons_html}</ul>
</div>
""",
            unsafe_allow_html=True,
        )
        st.button(
            "Open in Network Analysis →",
            on_click=_open_in_network,
            args=(str(row["account"]),),
            key=f"open_network_{row['account']}",
            type="primary",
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
        ).sort_values(["Triggered", "Contribution"], ascending=[False, False], kind="mergesort")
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

    related = tx[
        (tx["sender_account"].astype(str) == str(row["account"]))
        | (tx["receiver_account"].astype(str) == str(row["account"]))
    ].copy()
    section_title(f"Related transactions ({len(related)})")
    if len(related):
        related["Direction"] = related.apply(
            lambda r: "Outgoing" if str(r["sender_account"]) == str(row["account"]) else "Incoming",
            axis=1,
        )
        related["Counterparty"] = related.apply(
            lambda r: r["receiver_account"]
            if str(r["sender_account"]) == str(row["account"])
            else r["sender_account"],
            axis=1,
        )
        related["Timestamp"] = related["timestamp"].dt.strftime("%Y-%m-%d %H:%M")
        related = related.sort_values(
            ["risk_score", "timestamp"], ascending=[False, False], kind="mergesort"
        )
        display = related[
            [
                "transaction_id",
                "Timestamp",
                "Direction",
                "Counterparty",
                "amount",
                "channel",
                "risk_score",
                "risk_level",
                "explanation",
            ]
        ].rename(
            columns={
                "transaction_id": "Transaction ID",
                "amount": "Amount (KZT)",
                "channel": "Channel",
                "risk_score": "Risk score",
                "risk_level": "Risk level",
                "explanation": "Explanation",
            }
        )
        st.dataframe(
            display,
            hide_index=True,
            width="stretch",
            height=min(340, 40 + 35 * len(display)),
            column_config={
                "Risk score": st.column_config.ProgressColumn(
                    "Risk score", min_value=0, max_value=100, format="%d"
                ),
                "Amount (KZT)": st.column_config.NumberColumn("Amount (KZT)", format="%.0f"),
                "Explanation": st.column_config.TextColumn("Explanation", width="large"),
            },
        )
    else:
        st.info("No transactions involve this account.")

    triggered_evidence = {
        ind["feature"]: ind["evidence"] for ind in row["indicators"] if ind.get("triggered")
    }
    with st.expander("Raw account indicator evidence (computed values)"):
        if triggered_evidence:
            st.json(triggered_evidence)
        else:
            st.write("No account indicator was triggered.")
