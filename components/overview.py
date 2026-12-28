"""Overview page component."""

from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from components.theme import (
    esc,
    format_int,
    format_kzt,
    metric_card,
    metric_grid,
    render_disclaimer,
    section_title,
)
from core.constants import RISK_COLORS, RISK_LEVEL_ORDER
from services.analysis_service import AnalysisResult, compute_overview_metrics
from services.review_queue import queue_for_result


def _style(fig: go.Figure, height: int = 320) -> go.Figure:
    fig.update_layout(
        height=height,
        margin=dict(l=10, r=10, t=44, b=10),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="#ffffff",
        font=dict(family="Inter, system-ui, sans-serif", size=12, color="#0f172a"),
        title_font=dict(size=14, color="#0f172a"),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        bargap=0.25,
    )
    fig.update_xaxes(gridcolor="#eef2f6", linecolor="#e2e8f0")
    fig.update_yaxes(gridcolor="#eef2f6", linecolor="#e2e8f0")
    return fig


def render_overview(result: AnalysisResult) -> None:
    metrics = compute_overview_metrics(result)
    tx = result.transactions
    accounts = result.accounts
    quality = result.ingestion_quality or {}

    st.markdown(
        '<div class="trace-page-title">Investigation Overview</div>'
        f'<div class="trace-page-subtitle">Dataset: <b>{esc(result.source_name)}</b> — '
        f'{format_int(metrics["total_transactions"])} transactions across '
        f'{format_int(metrics["unique_accounts"])} accounts.</div>',
        unsafe_allow_html=True,
    )
    render_disclaimer()

    if result.source_name == "sample_transactions.csv":
        st.markdown(
            '<div class="trace-note"><b>Bundled synthetic demo sample is loaded.</b> '
            'This is the deterministic 1,000-row synthetic sample (documented schema), '
            'not the organizer dataset. Upload a CSV in the sidebar or place the '
            'organizer <code>transactions.csv</code> at the repository root to analyse '
            'it with the exact same canonical pipeline.</div>',
            unsafe_allow_html=True,
        )

    if metrics["rejected_rows"] > 0:
        st.warning(
            f"{metrics['rejected_rows']} of {metrics['total_rows']} uploaded row(s) were "
            "rejected and excluded from scoring. Reasons: "
            + ", ".join(
                f"{k}: {v}" for k, v in quality.get("rejection_reason_counts", {}).items()
            )
            + ". See the sidebar/export quality details."
        )

    # --- Required metric cards ------------------------------------------
    metric_grid(
        [
            metric_card(
                "Total transactions",
                format_int(metrics["total_transactions"]),
                f"{metrics['accepted_rows']} accepted · {metrics['rejected_rows']} rejected",
            ),
            metric_card(
                "Unique accounts",
                format_int(metrics["unique_accounts"]),
                f"{metrics['potential_intermediaries']} potential intermediaries",
            ),
            metric_card(
                "Total volume",
                format_kzt(metrics["total_volume"]),
                f"Mean tx risk {metrics['mean_transaction_risk']:.1f}/100",
            ),
            metric_card(
                "High-risk transactions",
                format_int(metrics["high_risk_transactions"]),
                "Score ≥ 70 · requires review",
                tone="high",
            ),
            metric_card(
                "Medium-risk transactions",
                format_int(metrics["medium_risk_transactions"]),
                "Score 40–69",
                tone="medium",
            ),
            metric_card(
                "High-risk accounts",
                format_int(metrics["high_risk_accounts"]),
                f"Medium-risk accounts: {metrics['medium_risk_accounts']}",
                tone="high",
            ),
            metric_card(
                "Suspicious chains",
                format_int(metrics["suspicious_chains"]),
                "Linear temporal-flow paths (other patterns below)",
                tone="medium",
            ),
            metric_card(
                "Detected patterns",
                format_int(metrics.get("patterns_detected", len(result.patterns))),
                ", ".join(
                    f"{k}: {v}"
                    for k, v in sorted(metrics.get("patterns_by_type", {}).items())
                )
                or "No pattern detected",
                tone="medium",
            ),
        ]
    )

    # --- Quick investigation workflow launch ----------------------------
    section_title("Investigation workflow: Detect → Explain → Investigate → Trace → Review → Report")
    top_tx_row = tx.sort_values(
        ["risk_score", "transaction_id"], ascending=[False, True], kind="mergesort"
    ).iloc[0]
    top_acct_row = accounts.sort_values(
        ["risk_score", "account"], ascending=[False, True], kind="mergesort"
    ).iloc[0]
    _workflow_cols = st.columns([2.2, 1.0, 1.0, 1.0, 1.0])
    selected_case_col = _workflow_cols[0]
    btn_cols = _workflow_cols[1:]
    with selected_case_col:
        st.caption(
            f"Top canonical cases: transaction {top_tx_row['transaction_id']} "
            f"({top_tx_row['risk_level']} {int(top_tx_row['risk_score'])}/100) · "
            f"account {top_acct_row['account']} ({top_acct_row['risk_level']} "
            f"{int(top_acct_row['risk_score'])}/100) · "
            f"patterns {len(result.patterns)} · communities {len(result.communities)} · "
            f"queued items {len(queue_for_result(st.session_state, result))}"
        )

    def _goto_tx(tid: str) -> None:
        st.session_state["nav_page"] = "Transaction Analysis"
        st.session_state["tx_search"] = str(tid)
        st.session_state["tx_min_score"] = 0
        st.session_state["tx_account"] = "All accounts"
        st.session_state["tx_levels"] = ["High", "Medium", "Low"]
        st.session_state.pop("tx_channels", None)
        st.session_state["tx_detail_select"] = str(tid)

    def _goto_acct(acct: str) -> None:
        st.session_state["nav_page"] = "Account Investigation"
        st.session_state["account_search"] = ""
        st.session_state["account_detail_select"] = str(acct)

    def _goto_copilot(etype: str, eid: str) -> None:
        st.session_state["nav_page"] = "Investigation Copilot"
        st.session_state["copilot_request_type"] = etype
        st.session_state["copilot_request_id"] = str(eid)

    def _goto_review() -> None:
        st.session_state["nav_page"] = "Review Queue"

    with btn_cols[0]:
        st.button(
            "Open top tx →",
            on_click=_goto_tx,
            args=(str(top_tx_row["transaction_id"]),),
            key="overview_open_top_tx",
            width="stretch",
        )
    with btn_cols[1]:
        st.button(
            "Open top account →",
            on_click=_goto_acct,
            args=(str(top_acct_row["account"]),),
            key="overview_open_top_acct",
            width="stretch",
        )
    with btn_cols[2]:
        st.button(
            "Open Copilot →",
            on_click=_goto_copilot,
            args=("transaction", str(top_tx_row["transaction_id"])),
            key="overview_open_copilot",
            type="primary",
            width="stretch",
        )
    with btn_cols[3]:
        st.button(
            "Review Queue →",
            on_click=_goto_review,
            key="overview_open_review",
            width="stretch",
        )

    # --- Charts: risk, amount, time, channel ----------------------------
    row1_col1, row1_col2 = st.columns(2)
    with row1_col1:
        fig = go.Figure()
        tx_counts = tx["risk_level"].value_counts().reindex(RISK_LEVEL_ORDER, fill_value=0)
        ac_counts = accounts["risk_level"].value_counts().reindex(RISK_LEVEL_ORDER, fill_value=0)
        fig.add_trace(
            go.Bar(
                name="Transactions",
                x=RISK_LEVEL_ORDER,
                y=tx_counts.values,
                marker_color=[RISK_COLORS[l] for l in RISK_LEVEL_ORDER],
                text=tx_counts.values,
                textposition="outside",
            )
        )
        fig.add_trace(
            go.Bar(
                name="Accounts",
                x=RISK_LEVEL_ORDER,
                y=ac_counts.values,
                marker_color="#94a3b8",
                marker_opacity=0.65,
                text=ac_counts.values,
                textposition="outside",
            )
        )
        fig.update_layout(title="Risk level distribution", barmode="group")
        _style(fig)
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
    with row1_col2:
        amounts = tx["amount"].astype(float).to_numpy()
        amounts = amounts[amounts > 0]
        fig = go.Figure()
        if len(amounts):
            log_amounts = np.log10(amounts)
            lo = float(np.floor(log_amounts.min() * 10) / 10.0)
            hi = float(np.ceil(log_amounts.max() * 10) / 10.0)
            if hi <= lo:
                hi = lo + 0.1
            counts, edges = np.histogram(log_amounts, bins=28, range=(lo, hi))
            centers = (edges[:-1] + edges[1:]) / 2.0
            hover = [
                f"{10**a:,.0f} – {10**b:,.0f} KZT<br>{int(c)} transactions"
                for a, b, c in zip(edges[:-1], edges[1:], counts)
            ]
            fig.add_trace(
                go.Bar(
                    x=centers,
                    y=counts,
                    marker_color="#0f766e",
                    marker_line_color="#ffffff",
                    marker_line_width=0.5,
                    opacity=0.88,
                    hovertext=hover,
                    hoverinfo="text",
                )
            )
            tick_pairs = [
                (float(np.log10(v)), label)
                for v, label in zip(
                    [1000, 5000, 10000, 50000, 100000, 500000, 1000000],
                    ["1k", "5k", "10k", "50k", "100k", "500k", "1M"],
                )
                if lo <= float(np.log10(v)) <= hi
            ]
            fig.update_xaxes(
                title_text="Amount (KZT, log scale)",
                tickmode="array",
                tickvals=[p[0] for p in tick_pairs],
                ticktext=[p[1] for p in tick_pairs],
            )
        fig.update_yaxes(title_text="Transactions")
        fig.update_layout(title="Transaction amount distribution", showlegend=False)
        _style(fig)
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})

    daily = (
        tx.assign(day=tx["timestamp"].dt.floor("D"))
        .groupby("day")
        .agg(count=("transaction_id", "count"), volume=("amount", "sum"))
        .reset_index()
        .sort_values("day")
    )
    fig_time = make_subplots(specs=[[{"secondary_y": True}]])
    fig_time.add_trace(
        go.Bar(
            x=daily["day"],
            y=daily["count"],
            name="Transactions per day",
            marker_color="#94a3b8",
            opacity=0.65,
        ),
        secondary_y=False,
    )
    fig_time.add_trace(
        go.Scatter(
            x=daily["day"],
            y=daily["volume"],
            mode="lines+markers",
            name="Volume (KZT)",
            line=dict(color="#0f766e", width=2.5),
            marker=dict(size=5),
        ),
        secondary_y=True,
    )
    fig_time.update_yaxes(title_text="Transactions", secondary_y=False, gridcolor="#eef2f6")
    fig_time.update_yaxes(title_text="Volume (KZT)", secondary_y=True, showgrid=False)
    fig_time.update_xaxes(title_text="Date")
    _style(fig_time, height=360)
    fig_time.update_layout(
        title=dict(text="Transaction activity and volume over time", y=0.98),
        margin=dict(l=10, r=10, t=78, b=10),
        legend=dict(orientation="h", yanchor="bottom", y=1.03, xanchor="left", x=0),
    )
    st.plotly_chart(fig_time, width="stretch", config={"displayModeBar": False})

    col_chart, col_table = st.columns([1.0, 1.55])
    with col_chart:
        channel_counts = tx["channel"].astype(str).value_counts()
        fig_ch = go.Figure(
            go.Pie(
                labels=channel_counts.index,
                values=channel_counts.values,
                hole=0.55,
                marker=dict(
                    colors=["#0f766e", "#2563eb", "#d97706", "#7c3aed", "#64748b", "#be123c"][
                        : len(channel_counts)
                    ],
                    line=dict(color="#ffffff", width=2),
                ),
                textinfo="label+percent",
                hovertemplate="%{label}<br>%{value} transactions (%{percent})<extra></extra>",
            )
        )
        fig_ch.update_layout(title="Channel distribution")
        _style(fig_ch, height=360)
        fig_ch.update_layout(legend=dict(orientation="h", y=-0.05, x=0.5, xanchor="center"))
        st.plotly_chart(fig_ch, width="stretch", config={"displayModeBar": False})
    with col_table:
        section_title("Highest-risk accounts")
        top_accts = accounts.sort_values(
            ["risk_score", "account"], ascending=[False, True], kind="mergesort"
        ).head(7)
        if len(top_accts):
            display = top_accts[
                [
                    "account",
                    "risk_score",
                    "risk_level",
                    "primary_role",
                    "incoming_count",
                    "outgoing_count",
                    "potential_intermediary",
                    "triggered_features",
                ]
            ].copy()
            display["indicators"] = display["triggered_features"].map(
                lambda x: ", ".join(list(x)[:3])
            )
            display = display.drop(columns=["triggered_features"])
            display["potential_intermediary"] = display["potential_intermediary"].map(
                {True: "Yes", False: "No"}
            )
            st.dataframe(
                display,
                hide_index=True,
                width="stretch",
                height=270,
                column_config={
                    "account": "Account",
                    "risk_score": st.column_config.ProgressColumn(
                        "Risk score", min_value=0, max_value=100, format="%d"
                    ),
                    "risk_level": "Risk level",
                    "primary_role": "Primary role",
                    "incoming_count": "In",
                    "outgoing_count": "Out",
                    "potential_intermediary": "Intermediary?",
                    "indicators": "Top indicators",
                },
            )

    if result.patterns:
        section_title("Detected patterns by type")
        pattern_rows = []
        for ptype, grp in result.patterns_df.groupby("pattern_type", sort=True):
            pattern_rows.append(
                {
                    "Pattern type": str(ptype),
                    "Count": int(len(grp)),
                    "Max pattern risk": int(grp["pattern_risk_score"].max()) if grp["pattern_risk_score"].notna().any() else None,
                    "Max strength": round(float(grp["strength"].max()), 2),
                    "Example pattern": str(grp.iloc[0]["pattern_id"]),
                }
            )
        st.dataframe(
            pd.DataFrame(pattern_rows),
            hide_index=True,
            width="stretch",
            column_config={
                "Max pattern risk": st.column_config.ProgressColumn(
                    "Max pattern risk", min_value=0, max_value=100, format="%d"
                ),
            },
        )
        st.caption(
            "Patterns combine behavioral detectors (repeated transfers, coordinated "
            "amounts, takeover-like bursts) and temporal network detectors (linear, "
            "circular, aggregation, split). Open Network Analysis for evidence, "
            "overlap and limitations."
        )

    section_title("Detected suspicious chains")
    if len(result.chains_df):
        chains_show = result.chains_df[
            [
                "chain_id",
                "pattern_id",
                "chain_risk_score",
                "length",
                "account_sequence",
                "transaction_ids",
                "start_time",
                "duration_minutes",
                "initial_amount",
                "final_amount",
            ]
        ].head(6).copy()
        chains_show["duration_minutes"] = chains_show["duration_minutes"].round(0).astype(int)
        st.dataframe(
            chains_show,
            hide_index=True,
            width="stretch",
            height=250,
            column_config={
                "chain_id": "Chain",
                "pattern_id": "Pattern",
                "chain_risk_score": st.column_config.ProgressColumn(
                    "Chain risk", min_value=0, max_value=100, format="%d"
                ),
                "length": "Hops",
                "account_sequence": "Account sequence",
                "transaction_ids": "Transaction IDs",
                "start_time": "Start",
                "duration_minutes": "Duration (min)",
                "initial_amount": st.column_config.NumberColumn(
                    "Initial KZT", format="%.0f"
                ),
                "final_amount": st.column_config.NumberColumn("Final KZT", format="%.0f"),
            },
        )
        st.caption(
            f"Showing {min(6, len(result.chains_df))} of {len(result.chains_df)} chains. "
            "Open Network Analysis for chain/pattern evidence and graphs."
        )
    else:
        st.info(
            "No supported linear intermediary chains were detected in this dataset. "
            "Other pattern types are shown above; this is not proof that no "
            "suspicious activity exists."
        )
