"""Network Analysis page component: directed graph, neighborhoods, chains."""

from __future__ import annotations

import math
from typing import Any

import networkx as nx
import numpy as np
import pandas as pd
import plotly.graph_objects as go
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
from core.constants import (
    RISK_COLORS,
    RISK_LEVEL_HIGH,
    RISK_LEVEL_LOW,
    RISK_LEVEL_MEDIUM,
)
from graph.network_analysis import get_neighborhood
from services.analysis_service import AnalysisResult


def _open_account_investigation(account: str) -> None:
    st.session_state["nav_page"] = "Account Investigation"
    st.session_state["account_search"] = ""
    st.session_state["account_detail_select"] = account


def _node_hover(graph: nx.MultiDiGraph, node: str) -> str:
    attrs = graph.nodes[node]
    score = attrs.get("risk_score")
    level = attrs.get("risk_level") or "Unknown"
    reasons = attrs.get("reasons") or []
    reason = reasons[0] if reasons else (attrs.get("explanation") or "")
    if len(reason) > 180:
        reason = reason[:177] + "..."
    return (
        f"<b>{esc(node)}</b><br>"
        f"Risk: {esc(score if score is not None else 'n/a')} ({esc(level)})<br>"
        f"Incoming: {esc(attrs.get('incoming_count', 'n/a'))} · Outgoing: {esc(attrs.get('outgoing_count', 'n/a'))}<br>"
        f"Received: {esc(format_kzt(attrs.get('total_received', 0)))}<br>"
        f"Sent: {esc(format_kzt(attrs.get('total_sent', 0)))}<br>"
        f"Counterparties: {esc(attrs.get('counterparty_count', 'n/a'))} · "
        f"Intermediary: {'Yes' if attrs.get('potential_intermediary') else 'No'}<br>"
        f"{esc(reason)}"
    )


def _layout_positions(subgraph: nx.MultiDiGraph) -> dict[str, tuple[float, float]]:
    nodes = list(subgraph.nodes())
    if len(nodes) == 1:
        return {nodes[0]: (0.0, 0.0)}
    simple = nx.Graph()
    simple.add_nodes_from(nodes)
    for u, v, _key, _data in subgraph.edges(keys=True, data=True):
        if u != v:
            simple.add_edge(u, v)
    try:
        k = 1.8 / math.sqrt(max(1, len(nodes)))
        pos = nx.spring_layout(simple, seed=42, k=k, iterations=100)
        return {str(n): (float(xy[0]), float(xy[1])) for n, xy in pos.items()}
    except Exception:
        return {str(n): (float(i), 0.0) for i, n in enumerate(nodes)}


def build_network_figure(
    subgraph: nx.MultiDiGraph,
    center: str | None = None,
    title: str = "",
    max_edges: int = 80,
) -> go.Figure:
    """Render a risk-coloured directed graph with edge arrows and hover details."""

    nodes = sorted(list(subgraph.nodes()), key=lambda n: str(n))
    fig = go.Figure()
    if len(nodes) == 0:
        fig.add_annotation(text="No nodes to display", showarrow=False)
        fig.update_layout(height=420, xaxis_visible=False, yaxis_visible=False)
        return fig

    pos = _layout_positions(subgraph)
    all_edges = list(subgraph.edges(keys=True, data=True))
    all_edges.sort(
        key=lambda e: (
            -(float(e[3].get("risk_score") or 0)),
            -(float(e[3].get("amount") or 0)),
            str(e[3].get("transaction_id", "")),
        )
    )
    shown_edges = all_edges[:max_edges]

    x_nodes = [pos[str(n)][0] for n in nodes]
    y_nodes = [pos[str(n)][1] for n in nodes]

    # Directed edges as lines grouped by risk level.
    for level, color, width in [
        (RISK_LEVEL_LOW, "#94a3b8", 1.1),
        (RISK_LEVEL_MEDIUM, "#d97706", 1.8),
        (RISK_LEVEL_HIGH, "#c62828", 2.4),
    ]:
        xs: list[float | None] = []
        ys: list[float | None] = []
        for u, v, _key, data in shown_edges:
            if (data.get("risk_level") or RISK_LEVEL_LOW) != level:
                continue
            if u == v:
                continue
            xs.extend([pos[str(u)][0], pos[str(v)][0], None])
            ys.extend([pos[str(u)][1], pos[str(v)][1], None])
        if xs:
            fig.add_trace(
                go.Scatter(
                    x=xs,
                    y=ys,
                    mode="lines",
                    line=dict(color=color, width=width),
                    opacity=0.75,
                    hoverinfo="skip",
                    showlegend=False,
                )
            )

    # Edge midpoint hover markers + arrowheads.
    annotations: list[dict[str, Any]] = []
    mid_x: list[float] = []
    mid_y: list[float] = []
    mid_colors: list[str] = []
    mid_hover: list[str] = []
    for u, v, _key, data in shown_edges:
        if u == v:
            continue
        x0, y0 = pos[str(u)]
        x1, y1 = pos[str(v)]
        mx, my = (x0 + x1) / 2.0, (y0 + y1) / 2.0
        level = data.get("risk_level") or RISK_LEVEL_LOW
        color = RISK_COLORS.get(level, "#94a3b8")
        tx_id = data.get("transaction_id", "")
        amount = float(data.get("amount", 0.0) or 0.0)
        ts = data.get("timestamp")
        ts_text = pd.Timestamp(ts).strftime("%Y-%m-%d %H:%M") if ts is not None else "n/a"
        explanation = str(data.get("explanation") or "")
        if len(explanation) > 170:
            explanation = explanation[:167] + "..."
        mid_x.append(mx)
        mid_y.append(my)
        mid_colors.append(color)
        mid_hover.append(
            f"<b>{esc(tx_id)}</b><br>{esc(u)} → {esc(v)}<br>"
            f"{esc(format_kzt(amount))} · {esc(data.get('channel', ''))}<br>"
            f"{esc(ts_text)}<br>Risk: {esc(data.get('risk_score', 'n/a'))} ({esc(level)})<br>"
            f"{esc(explanation)}"
        )
        dx, dy = x1 - x0, y1 - y0
        length = math.hypot(dx, dy) or 1.0
        trim = min(0.16, 0.42 / max(0.001, length)) if length else 0.05
        ax, ay = x0 + dx * trim, y0 + dy * trim
        tx, ty = x1 - dx * trim, y1 - dy * trim
        annotations.append(
            {
                "x": tx,
                "y": ty,
                "ax": ax,
                "ay": ay,
                "xref": "x",
                "yref": "y",
                "axref": "x",
                "ayref": "y",
                "showarrow": True,
                "arrowhead": 2,
                "arrowsize": 1.0,
                "arrowwidth": 1.0,
                "arrowcolor": color,
                "opacity": 0.8,
                "text": "",
            }
        )
    if mid_x:
        fig.add_trace(
            go.Scatter(
                x=mid_x,
                y=mid_y,
                mode="markers",
                marker=dict(size=7, color=mid_colors, line=dict(color="#ffffff", width=1)),
                hovertext=mid_hover,
                hoverinfo="text",
                showlegend=False,
            )
        )

    # Nodes grouped by risk level for a clear legend.
    show_text_all = len(nodes) <= 28
    for level in [RISK_LEVEL_LOW, RISK_LEVEL_MEDIUM, RISK_LEVEL_HIGH]:
        group = [n for n in nodes if (subgraph.nodes[n].get("risk_level") or RISK_LEVEL_LOW) == level]
        if not group:
            continue
        gx = [pos[str(n)][0] for n in group]
        gy = [pos[str(n)][1] for n in group]
        sizes = []
        texts = []
        for n in group:
            attrs = subgraph.nodes[n]
            deg = int(attrs.get("incoming_count") or 0) + int(attrs.get("outgoing_count") or 0)
            size = 15 + min(12, 2.6 * math.log1p(max(0, deg)))
            if attrs.get("potential_intermediary"):
                size += 4
            if center is not None and str(n) == str(center):
                size += 9
            sizes.append(size)
            if show_text_all or n == center or attrs.get("potential_intermediary") or level != RISK_LEVEL_LOW:
                texts.append(str(n))
            else:
                texts.append("")
        fig.add_trace(
            go.Scatter(
                x=gx,
                y=gy,
                mode="markers+text",
                name=f"{level} risk ({len(group)})",
                marker=dict(
                    size=sizes,
                    color=RISK_COLORS[level],
                    line=dict(
                        color=["#0f172a" if center is not None and str(n) == str(center) else "#ffffff" for n in group],
                        width=[3 if center is not None and str(n) == str(center) else 1.2 for n in group],
                    ),
                ),
                text=texts,
                textposition="bottom center",
                textfont=dict(size=10, color="#0f172a"),
                hovertext=[_node_hover(subgraph, n) for n in group],
                hoverinfo="text",
                customdata=[[str(n)] for n in group],
            )
        )

    title_text = title
    if len(all_edges) > len(shown_edges):
        title_text += f" — showing top {len(shown_edges)} of {len(all_edges)} edges"
    fig.update_layout(
        title=dict(text=title_text, font=dict(size=14, color="#0f172a")),
        height=560,
        margin=dict(l=10, r=10, t=56, b=10),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="#ffffff",
        font=dict(family="Inter, system-ui, sans-serif", size=12, color="#0f172a"),
        annotations=annotations,
        showlegend=True,
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.01,
            xanchor="left",
            x=0,
            bgcolor="rgba(255,255,255,0.8)",
        ),
        xaxis=dict(visible=False),
        yaxis=dict(visible=False),
    )
    return fig


def build_chain_figure(chain: dict[str, Any], accounts_df: pd.DataFrame) -> go.Figure:
    """Render a suspicious chain as a left-to-right directed path."""

    sequence = chain["account_sequence"]
    hops = chain["hops"]
    acct_map = {
        str(r["account"]): r for r in accounts_df.to_dict("records")
    }
    positions = {}
    for i, acct in enumerate(sequence):
        y = 0.08 if i % 2 == 1 and len(sequence) <= 5 else 0.0
        positions[acct] = (float(i), y)

    fig = go.Figure()
    # Edge lines + arrows + labels.
    annotations: list[dict[str, Any]] = []
    for hop in hops:
        u = hop["sender_account"]
        v = hop["receiver_account"]
        x0, y0 = positions[u]
        x1, y1 = positions[v]
        level = hop.get("transaction_risk_level") or RISK_LEVEL_LOW
        color = RISK_COLORS.get(level, "#94a3b8")
        fig.add_trace(
            go.Scatter(
                x=[x0, x1],
                y=[y0, y1],
                mode="lines",
                line=dict(color=color, width=2.6),
                hoverinfo="skip",
                showlegend=False,
            )
        )
        annotations.append(
            {
                "x": x1,
                "y": y1,
                "ax": x0,
                "ay": y0,
                "xref": "x",
                "yref": "y",
                "axref": "x",
                "ayref": "y",
                "showarrow": True,
                "arrowhead": 3,
                "arrowsize": 1.2,
                "arrowwidth": 1.6,
                "arrowcolor": color,
                "text": "",
            }
        )
        gap = hop.get("minutes_since_previous", 0.0)
        fig.add_trace(
            go.Scatter(
                x=[(x0 + x1) / 2],
                y=[(y0 + y1) / 2],
                mode="markers+text",
                marker=dict(size=8, color=color, line=dict(color="#ffffff", width=1)),
                text=[f"{hop['amount']:,.0f} KZT · {gap:.0f} min"],
                textposition="top center",
                textfont=dict(size=10, color="#334155"),
                hovertext=[
                    f"{hop['transaction_id']}: {hop['amount']:,.0f} KZT, "
                    f"risk {hop['transaction_risk_score']} ({hop['transaction_risk_level']})"
                ],
                hoverinfo="text",
                showlegend=False,
            )
        )

    # Nodes.
    node_x, node_y, node_text, node_color, node_hover, node_size = [], [], [], [], [], []
    for acct in sequence:
        x, y = positions[acct]
        row = acct_map.get(acct, {})
        score = row.get("risk_score")
        level = row.get("risk_level") or "Unknown"
        color = RISK_COLORS.get(level, "#94a3b8")
        node_x.append(x)
        node_y.append(y)
        node_color.append(color)
        node_size.append(28 if acct in chain["intermediary_accounts"] else 22)
        node_text.append(f"{acct}<br>risk {score if score is not None else 'n/a'}")
        node_hover.append(
            f"<b>{esc(acct)}</b><br>Risk: {esc(score if score is not None else 'n/a')} ({esc(level)})<br>"
            f"{'Intermediary' if acct in chain['intermediary_accounts'] else 'Source / destination'}<br>"
            f"Incoming: {esc(row.get('incoming_count', 'n/a'))} · Outgoing: {esc(row.get('outgoing_count', 'n/a'))}"
        )
    fig.add_trace(
        go.Scatter(
            x=node_x,
            y=node_y,
            mode="markers+text",
            marker=dict(size=node_size, color=node_color, line=dict(color="#ffffff", width=2)),
            text=node_text,
            textposition="bottom center",
            textfont=dict(size=10, color="#0f172a"),
            hovertext=node_hover,
            hoverinfo="text",
            showlegend=False,
        )
    )
    fig.update_layout(
        title=dict(
            text=f"{chain['chain_id']} — chain risk {chain['chain_risk_score']}/100",
            font=dict(size=14),
        ),
        height=360,
        margin=dict(l=20, r=20, t=50, b=25),
        annotations=annotations,
        xaxis=dict(visible=False, range=[-0.25, max(1.0, len(sequence) - 0.75)]),
        yaxis=dict(visible=False, range=[-0.38, 0.38]),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="#ffffff",
        font=dict(family="Inter, system-ui, sans-serif", size=12, color="#0f172a"),
    )
    return fig


def _tx_table(df: pd.DataFrame, counterparty_col: str, counterparty_label: str) -> pd.DataFrame:
    out = df.copy()
    if "timestamp" in out.columns:
        out["timestamp"] = pd.to_datetime(out["timestamp"]).dt.strftime("%Y-%m-%d %H:%M")
    keep = [
        "transaction_id",
        "timestamp",
        counterparty_col,
        "amount",
        "channel",
        "risk_score",
        "risk_level",
        "explanation",
    ]
    out = out[keep].rename(
        columns={
            "transaction_id": "Transaction ID",
            "timestamp": "Timestamp",
            counterparty_col: counterparty_label,
            "amount": "Amount (KZT)",
            "channel": "Channel",
            "risk_score": "Risk score",
            "risk_level": "Risk level",
            "explanation": "Explanation",
        }
    )
    return out


def render_network(result: AnalysisResult) -> None:
    graph = result.graph
    accounts = result.accounts
    tx = result.transactions

    st.markdown(
        '<div class="trace-page-title">Network Analysis</div>'
        '<div class="trace-page-subtitle">Explore directed money flows, 1–2 hop '
        'account neighborhoods and evidence-backed intermediary chains.</div>',
        unsafe_allow_html=True,
    )
    render_disclaimer()

    account_sorted = accounts.sort_values(
        ["risk_score", "account"], ascending=[False, True], kind="mergesort"
    )
    account_ids = account_sorted["account"].astype(str).tolist()
    acct_meta = accounts.set_index("account")[["risk_score", "risk_level"]].to_dict("index")

    def _acct_label(acct: str) -> str:
        meta = acct_meta.get(acct, {})
        return (
            f"{acct} · {meta.get('risk_level', '')} ({int(meta.get('risk_score', 0))})"
            if meta
            else acct
        )

    c1, c2, c3 = st.columns([1.5, 1.0, 1.2])
    with c1:
        view_mode = st.radio(
            "Graph view",
            ["Account neighborhood (1–2 hops)", "Medium/high-risk subgraph"],
            horizontal=True,
            key="network_view_mode",
        )
    with c2:
        hops = st.radio(
            "Neighborhood depth",
            [1, 2],
            format_func=lambda h: f"{h} hop" if h == 1 else "2 hops",
            horizontal=True,
            key="network_hops",
        )
    with c3:
        hide_low = st.checkbox(
            "Hide low-risk edges in chart (score < 40)",
            value=False,
            key="network_hide_low",
        )

    if view_mode == "Account neighborhood (1–2 hops)":
        selected_account = st.selectbox(
            "Select account to investigate",
            options=account_ids,
            index=0,
            format_func=_acct_label,
            key="network_account_select",
        )
        neighborhood = get_neighborhood(graph, str(selected_account), hops=int(hops))
        subgraph_full = neighborhood["subgraph"]
        subgraph_view = subgraph_full
        if hide_low:
            view = nx.MultiDiGraph()
            for n, data in subgraph_full.nodes(data=True):
                attrs = dict(data)
                if n == selected_account or any(
                    (subgraph_full.edges[e].get("risk_score") or 0) >= 40
                    for e in subgraph_full.in_edges(n, keys=True)
                ) or any(
                    (subgraph_full.edges[e].get("risk_score") or 0) >= 40
                    for e in subgraph_full.out_edges(n, keys=True)
                ):
                    view.add_node(n, **attrs)
            for u, v, key, data in subgraph_full.edges(keys=True, data=True):
                if (data.get("risk_score") or 0) >= 40 and u in view and v in view:
                    view.add_edge(u, v, key=key, **data)
            subgraph_view = view

        # Selected account card
        row = accounts[accounts["account"].astype(str) == str(selected_account)].iloc[0]
        left, right = st.columns([1.15, 1.5])
        with left:
            reasons_html = "".join(f"<li>{esc(r)}</li>" for r in list(row["reasons"])[:2])
            st.markdown(
                f"""
<div class="trace-card">
  <h4>{esc(selected_account)} {risk_badge(row['risk_level'], row['risk_score'])}</h4>
  {risk_score_bar(int(row['risk_score']), str(row['risk_level']))}
  <div class="trace-kv" style="margin-top:0.6rem;">
    <div><div class="k">1-hop neighbors</div><div class="v">{neighborhood['first_degree_count']}</div></div>
    <div><div class="k">2-hop neighbors</div><div class="v">{neighborhood['second_degree_count']}</div></div>
    <div><div class="k">Incoming / Outgoing</div><div class="v">{int(row['incoming_count'])} / {int(row['outgoing_count'])}</div></div>
    <div><div class="k">Potential intermediary</div><div class="v">{'Yes' if bool(row['potential_intermediary']) else 'No'}</div></div>
  </div>
  <ul class="reason-list">{reasons_html}</ul>
</div>
""",
                unsafe_allow_html=True,
            )
            st.button(
                "Open Account Investigation →",
                on_click=_open_account_investigation,
                args=(str(selected_account),),
                key=f"network_open_account_{selected_account}",
                type="secondary",
            )
        with right:
            fig = build_network_figure(
                subgraph_view,
                center=str(selected_account),
                title=(
                    f"{selected_account} — {hops}-hop neighborhood "
                    f"({subgraph_view.number_of_nodes()} nodes, {subgraph_view.number_of_edges()} edges)"
                ),
            )
            st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
            st.caption(
                f"Full selected neighborhood: {subgraph_full.number_of_nodes()} nodes "
                f"and {subgraph_full.number_of_edges()} directed edges. The chart shows "
                "up to 80 highest-risk edges; all related transactions are listed below."
            )

        section_title("Neighbors and connected account risk")
        neighbors_df = neighborhood["neighbors"]
        if len(neighbors_df):
            display = neighbors_df[
                [
                    "account",
                    "hop",
                    "direction",
                    "risk_score",
                    "risk_level",
                    "potential_intermediary",
                    "incoming_count",
                    "outgoing_count",
                    "edges_to_selected",
                    "volume_to_selected",
                ]
            ].copy()
            display["potential_intermediary"] = display["potential_intermediary"].map(
                {True: "Yes", False: "No"}
            )
            st.dataframe(
                display,
                hide_index=True,
                width="stretch",
                height=min(280, 40 + 35 * len(display)),
                column_config={
                    "account": "Account",
                    "hop": "Hop",
                    "direction": "Direction",
                    "risk_score": st.column_config.ProgressColumn(
                        "Risk score", min_value=0, max_value=100, format="%d"
                    ),
                    "risk_level": "Risk level",
                    "potential_intermediary": "Intermediary?",
                    "incoming_count": "Incoming",
                    "outgoing_count": "Outgoing",
                    "edges_to_selected": "Edges to selected",
                    "volume_to_selected": st.column_config.NumberColumn(
                        "Volume with selected (KZT)", format="%.0f"
                    ),
                },
            )
        else:
            st.info("This account has no neighbors within the selected depth.")

        tab_in, tab_out, tab_2hop = st.tabs(
            [
                f"Incoming transactions ({int((tx['receiver_account'].astype(str) == str(selected_account)).sum())})",
                f"Outgoing transactions ({int((tx['sender_account'].astype(str) == str(selected_account)).sum())})",
                "Second-degree neighbors",
            ]
        )
        with tab_in:
            incoming = tx[tx["receiver_account"].astype(str) == str(selected_account)].sort_values(
                ["risk_score", "timestamp"], ascending=[False, False], kind="mergesort"
            )
            if len(incoming):
                st.dataframe(
                    _tx_table(incoming, "sender_account", "Sender"),
                    hide_index=True,
                    width="stretch",
                    height=min(330, 40 + 35 * len(incoming)),
                    column_config={
                        "Risk score": st.column_config.ProgressColumn(
                            "Risk score", min_value=0, max_value=100, format="%d"
                        ),
                        "Amount (KZT)": st.column_config.NumberColumn(
                            "Amount (KZT)", format="%.0f"
                        ),
                        "Explanation": st.column_config.TextColumn(
                            "Explanation", width="large"
                        ),
                    },
                )
            else:
                st.info("No incoming transactions.")
        with tab_out:
            outgoing = tx[tx["sender_account"].astype(str) == str(selected_account)].sort_values(
                ["risk_score", "timestamp"], ascending=[False, False], kind="mergesort"
            )
            if len(outgoing):
                st.dataframe(
                    _tx_table(outgoing, "receiver_account", "Receiver"),
                    hide_index=True,
                    width="stretch",
                    height=min(330, 40 + 35 * len(outgoing)),
                    column_config={
                        "Risk score": st.column_config.ProgressColumn(
                            "Risk score", min_value=0, max_value=100, format="%d"
                        ),
                        "Amount (KZT)": st.column_config.NumberColumn(
                            "Amount (KZT)", format="%.0f"
                        ),
                        "Explanation": st.column_config.TextColumn(
                            "Explanation", width="large"
                        ),
                    },
                )
            else:
                st.info("No outgoing transactions.")
        with tab_2hop:
            two_hop = neighbors_df[neighbors_df["hop"] == 2] if len(neighbors_df) else neighbors_df
            if len(two_hop):
                st.dataframe(
                    two_hop[["account", "risk_score", "risk_level", "direction"]],
                    hide_index=True,
                    width="stretch",
                    column_config={
                        "risk_score": st.column_config.ProgressColumn(
                            "Risk score", min_value=0, max_value=100, format="%d"
                        )
                    },
                )
            else:
                st.info("No second-degree neighbors within the selected depth.")
    else:
        # Medium/high-risk focused subgraph
        risky = tx[tx["risk_score"] >= 40].sort_values(
            ["risk_score", "amount"], ascending=[False, False], kind="mergesort"
        )
        if len(risky) == 0:
            st.info("No medium/high-risk transactions are available for this view.")
        else:
            focus = nx.MultiDiGraph()
            for u, v, key, data in graph.edges(keys=True, data=True):
                if (data.get("risk_score") or 0) >= 40:
                    for node in (u, v):
                        if node not in focus:
                            focus.add_node(node, **dict(graph.nodes[node]))
                    focus.add_edge(u, v, key=key, **data)
            fig = build_network_figure(
                focus,
                center=None,
                title=(
                    f"Medium/high-risk subgraph ({focus.number_of_nodes()} accounts, "
                    f"{focus.number_of_edges()} transactions scored ≥ 40)"
                ),
                max_edges=80,
            )
            st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
            st.caption(
                "Focused subgraph of accounts connected by transactions scored 40 or "
                "above. Select 'Account neighborhood' to inspect a specific account."
            )
            top_risky = risky[
                [
                    "transaction_id",
                    "timestamp",
                    "sender_account",
                    "receiver_account",
                    "amount",
                    "risk_score",
                    "risk_level",
                    "triggered_features",
                ]
            ].head(30).copy()
            top_risky["timestamp"] = pd.to_datetime(top_risky["timestamp"]).dt.strftime(
                "%Y-%m-%d %H:%M"
            )
            top_risky["indicators"] = top_risky["triggered_features"].map(
                lambda x: ", ".join(list(x))
            )
            top_risky = top_risky.drop(columns=["triggered_features"])
            st.dataframe(
                top_risky,
                hide_index=True,
                width="stretch",
                column_config={
                    "risk_score": st.column_config.ProgressColumn(
                        "Risk score", min_value=0, max_value=100, format="%d"
                    ),
                    "amount": st.column_config.NumberColumn("Amount (KZT)", format="%.0f"),
                },
            )

    # ------------------------------------------------------------------
    # Suspicious intermediary chains
    # ------------------------------------------------------------------
    section_title("Suspicious intermediary chains")
    if not result.chains:
        st.info(
            "No supported intermediary chain was detected. An intermediary chain "
            "requires an account with forwarding, timing and amount evidence plus "
            "chronologically compatible incoming and outgoing transfers."
        )
        return

    chain_options = [c["chain_id"] for c in result.chains]
    chain_by_id = {c["chain_id"]: c for c in result.chains}

    def _chain_label(cid: str) -> str:
        c = chain_by_id[cid]
        return (
            f"{cid} · risk {c['chain_risk_score']}/100 · "
            f"{len(c['transaction_ids'])} hops · {' → '.join(c['account_sequence'])}"
        )

    selected_chain_id = st.selectbox(
        "Select suspicious chain",
        options=chain_options,
        format_func=_chain_label,
        key="network_chain_select",
    )
    chain = chain_by_id[selected_chain_id]

    top_left, top_right = st.columns([1.05, 1.45])
    with top_left:
        reasons_html = "".join(f"<li>{esc(r)}</li>" for r in chain["reasons"])
        st.markdown(
            f"""
<div class="trace-card">
  <h4>{esc(chain['chain_id'])} · chain risk {int(chain['chain_risk_score'])}/100</h4>
  <div class="trace-seq">{esc(' → '.join(chain['account_sequence']))}</div>
  <div class="trace-muted" style="margin-top:0.25rem;">Intermediary account(s): {esc(', '.join(chain['intermediary_accounts']))}</div>
  <div class="trace-kv" style="margin-top:0.5rem;">
    <div><div class="k">Start</div><div class="v" style="font-size:0.8rem;">{esc(chain['start_time'])}</div></div>
    <div><div class="k">End</div><div class="v" style="font-size:0.8rem;">{esc(chain['end_time'])}</div></div>
    <div><div class="k">Duration</div><div class="v">{float(chain['duration_minutes']):.0f} min</div></div>
    <div><div class="k">Initial amount</div><div class="v">{esc(format_kzt(chain['initial_amount']))}</div></div>
    <div><div class="k">Final amount</div><div class="v">{esc(format_kzt(chain['final_amount']))}</div></div>
    <div><div class="k">Retention</div><div class="v">{float(chain['retention_ratio'] or 0) * 100:.0f}%</div></div>
    <div><div class="k">Max tx risk</div><div class="v">{int(chain['max_transaction_risk'])}/100</div></div>
    <div><div class="k">Max account risk</div><div class="v">{int(chain['max_account_risk'])}/100</div></div>
  </div>
  <div class="k" style="font-size:0.72rem;color:#64748b;text-transform:uppercase;letter-spacing:0.03em;margin-top:0.4rem;">Why this sequence requires review</div>
  <ul class="reason-list">{reasons_html}</ul>
</div>
""",
            unsafe_allow_html=True,
        )
    with top_right:
        st.plotly_chart(
            build_chain_figure(chain, accounts),
            width="stretch",
            config={"displayModeBar": False},
        )

    hop_df = pd.DataFrame(
        [
            {
                "Hop": h["hop_number"],
                "Transaction ID": h["transaction_id"],
                "Timestamp": h["timestamp"],
                "Sender": h["sender_account"],
                "Receiver": h["receiver_account"],
                "Amount (KZT)": h["amount"],
                "Minutes since previous": h["minutes_since_previous"],
                "Amount ratio vs previous": h["amount_ratio_vs_previous"],
                "Risk score": h["transaction_risk_score"],
                "Risk level": h["transaction_risk_level"],
                "Explanation": h["explanation"],
            }
            for h in chain["hops"]
        ]
    )
    st.dataframe(
        hop_df,
        hide_index=True,
        width="stretch",
        column_config={
            "Risk score": st.column_config.ProgressColumn(
                "Risk score", min_value=0, max_value=100, format="%d"
            ),
            "Amount (KZT)": st.column_config.NumberColumn("Amount (KZT)", format="%.0f"),
            "Minutes since previous": st.column_config.NumberColumn(
                "Minutes since previous", format="%.1f"
            ),
            "Amount ratio vs previous": st.column_config.NumberColumn(
                "Amount ratio vs previous", format="%.2f"
            ),
            "Explanation": st.column_config.TextColumn("Explanation", width="large"),
        },
    )

    with st.expander(f"All detected chains ({len(result.chains)})"):
        summary = result.chains_df[
            [
                "chain_id",
                "chain_risk_score",
                "length",
                "account_sequence",
                "transaction_ids",
                "start_time",
                "duration_minutes",
                "initial_amount",
                "final_amount",
            ]
        ].copy()
        st.dataframe(
            summary,
            hide_index=True,
            width="stretch",
            height=320,
            column_config={
                "chain_risk_score": st.column_config.ProgressColumn(
                    "Chain risk", min_value=0, max_value=100, format="%d"
                ),
                "initial_amount": st.column_config.NumberColumn("Initial KZT", format="%.0f"),
                "final_amount": st.column_config.NumberColumn("Final KZT", format="%.0f"),
            },
        )
