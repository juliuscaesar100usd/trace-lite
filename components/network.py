"""Network Analysis page component: directed graph, neighborhoods, chains."""

from __future__ import annotations

import math
from typing import Any

import networkx as nx
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from components.pattern_visuals import build_pattern_figure
from components.theme import (
    esc,
    format_kzt,
    render_disclaimer,
    render_reasons,
    risk_badge,
    risk_score_bar,
    section_title,
)
from components.timeline import render_evidence_timeline
from core.constants import (
    PATTERN_TYPE_LABELS,
    PATTERN_TYPES,
    RISK_COLORS,
    RISK_LEVEL_HIGH,
    RISK_LEVEL_LOW,
    RISK_LEVEL_MEDIUM,
)
from graph.network_analysis import get_neighborhood
from services.analysis_service import AnalysisResult
from services.investigation_service import get_entity_evidence
from services.report_service import report_csv_bytes, report_filename, report_pdf_bytes
from services.review_queue import is_in_review_queue, mark_for_review_in_state


def _open_account_investigation(account: str) -> None:
    st.session_state["nav_page"] = "Account Investigation"
    st.session_state["account_search"] = ""
    st.session_state["account_detail_select"] = account


def _open_transaction_investigation(tx_id: str) -> None:
    st.session_state["nav_page"] = "Transaction Analysis"
    st.session_state["tx_search"] = str(tx_id)
    st.session_state["tx_min_score"] = 0
    st.session_state["tx_account"] = "All accounts"
    st.session_state["tx_levels"] = ["High", "Medium", "Low"]
    for key in ("tx_channels",):
        st.session_state.pop(key, None)
    st.session_state["tx_detail_select"] = str(tx_id)


def _open_copilot(entity_type: str, entity_id: str) -> None:
    st.session_state["nav_page"] = "Investigation Copilot"
    st.session_state["copilot_request_type"] = str(entity_type)
    st.session_state["copilot_request_id"] = str(entity_id)


def _node_hover(graph: nx.MultiDiGraph, node: str) -> str:
    attrs = graph.nodes[node]
    score = attrs.get("risk_score")
    level = attrs.get("risk_level") or "Unknown"
    reasons = attrs.get("reasons") or []
    reason = reasons[0] if reasons else (attrs.get("explanation") or "")
    if len(reason) > 180:
        reason = reason[:177] + "..."
    roles = attrs.get("account_roles") or []
    role_text = ", ".join(str(r) for r in roles) if roles else "n/a"
    pids = attrs.get("pattern_ids") or []
    return (
        f"<b>{esc(node)}</b><br>"
        f"Risk: {esc(score if score is not None else 'n/a')} ({esc(level)})<br>"
        f"Role(s): {esc(role_text)}<br>"
        f"Incoming: {esc(attrs.get('incoming_count', 'n/a'))} · Outgoing: {esc(attrs.get('outgoing_count', 'n/a'))}<br>"
        f"Received: {esc(format_kzt(attrs.get('total_received', 0)))}<br>"
        f"Sent: {esc(format_kzt(attrs.get('total_sent', 0)))}<br>"
        f"Counterparties: {esc(attrs.get('counterparty_count', 'n/a'))} · "
        f"Intermediary: {'Yes' if attrs.get('potential_intermediary') else 'No'}<br>"
        f"Patterns: {esc(', '.join(str(x) for x in pids[:5]) if pids else 'none')}<br>"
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
    """Render a suspicious chain as a readable left-to-right directed path.

    Labels are staggered for long paths, amounts are abbreviated on the chart
    (full values in hover/table), and vertical spacing expands with path length
    so 5-hop chains no longer clip or overlap.
    """

    sequence = chain["account_sequence"]
    hops = chain["hops"]
    acct_map = {
        str(r["account"]): r for r in accounts_df.to_dict("records")
    }
    n = len(sequence)
    spacing = 1.55 if n <= 4 else 1.75
    positions: dict[str, tuple[float, float]] = {}
    for i, acct in enumerate(sequence):
        stagger = 0.10 if (i % 2 == 1 and n >= 4) else (-0.04 if n >= 4 else 0.0)
        positions[acct] = (float(i) * spacing, stagger)

    fig = go.Figure()
    annotations: list[dict[str, Any]] = []
    for idx, hop in enumerate(hops):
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
                line=dict(color=color, width=2.8),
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
                "arrowsize": 1.1,
                "arrowwidth": 1.7,
                "arrowcolor": color,
                "text": "",
            }
        )
        gap = float(hop.get("minutes_since_previous", 0.0) or 0.0)
        amount = float(hop.get("amount", 0.0) or 0.0)
        short_amt = (
            f"{amount / 1_000_000:.2f}M" if amount >= 1_000_000 else f"{amount / 1_000:.0f}k"
        )
        label = f"{short_amt} KZT · {gap:.0f} min"
        # Alternate label vertical offsets so adjacent hop labels never collide.
        y_offset = 0.13 if idx % 2 == 0 else -0.13
        fig.add_trace(
            go.Scatter(
                x=[(x0 + x1) / 2.0],
                y=[(y0 + y1) / 2.0 + y_offset],
                mode="markers+text",
                marker=dict(size=5, color=color, opacity=0.85),
                text=[label],
                textposition="middle center",
                textfont=dict(size=9.5, color="#334155"),
                hovertext=[
                    f"<b>{hop['transaction_id']}</b><br>"
                    f"{hop['amount']:,.0f} KZT · gap {gap:.1f} min<br>"
                    f"Risk: {hop['transaction_risk_score']} ({hop['transaction_risk_level']})<br>"
                    f"{str(hop.get('explanation', ''))[:180]}"
                ],
                hoverinfo="text",
                showlegend=False,
            )
        )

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
        node_size.append(30 if acct in chain["intermediary_accounts"] else 23)
        node_text.append(str(acct))
        node_hover.append(
            f"<b>{esc(acct)}</b><br>Risk: {esc(score if score is not None else 'n/a')} ({esc(level)})<br>"
            f"{'Intermediary' if acct in chain['intermediary_accounts'] else 'Source / destination'}<br>"
            f"Roles: {esc(', '.join(row.get('account_roles', []) or []))}<br>"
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
            textfont=dict(size=10.5, color="#0f172a"),
            hovertext=node_hover,
            hoverinfo="text",
            showlegend=False,
        )
    )
    # Compact legend traces for edge risk colors.
    for level_name in [RISK_LEVEL_LOW, RISK_LEVEL_MEDIUM, RISK_LEVEL_HIGH]:
        fig.add_trace(
            go.Scatter(
                x=[None],
                y=[None],
                mode="lines",
                name=f"{level_name} edge",
                line=dict(color=RISK_COLORS[level_name], width=2.8),
                hoverinfo="skip",
                showlegend=True,
            )
        )
    height = 390 + max(0, n - 4) * 35
    fig.update_layout(
        title=dict(
            text=(
                f"{chain['chain_id']} · {chain.get('pattern_id', '')} — "
                f"chain risk {chain['chain_risk_score']}/100"
            ),
            font=dict(size=14),
        ),
        height=height,
        margin=dict(l=35, r=35, t=62, b=42),
        annotations=annotations,
        xaxis=dict(
            visible=False,
            range=[-0.55, max(1.0, (n - 1) * spacing + 0.55)],
        ),
        yaxis=dict(visible=False, range=[-0.55, 0.55]),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="#ffffff",
        font=dict(family="Inter, system-ui, sans-serif", size=12, color="#0f172a"),
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.0,
            xanchor="right",
            x=1.0,
            bgcolor="rgba(255,255,255,0.85)",
        ),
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


def _pattern_short_text(value: Any, max_len: int = 42) -> str:
    text = str(value if value is not None else "")
    return text if len(text) <= max_len else text[: max_len - 1] + "…"


def _render_pattern_explorer(result: AnalysisResult, tx: pd.DataFrame, accounts: pd.DataFrame) -> None:
    """Unified pattern explorer: filters, pattern-specific graph, timeline, links."""

    section_title("Pattern explorer (unified temporal & behavioral patterns)")
    if not result.patterns:
        st.info(
            "No behavioral or temporal network pattern was detected in this dataset. "
            "This is not proof that no suspicious activity exists."
        )
        return
    pattern_by_id = {str(p["pattern_id"]): p for p in result.patterns}
    all_ids = [str(p["pattern_id"]) for p in result.patterns]
    all_pattern_tx: set[str] = set()
    for p in result.patterns:
        all_pattern_tx.update(str(t) for t in p.get("transaction_ids", []))
    gross_edge_total = sum(
        float((p.get("consistency", {}) or {}).get("total_amount", 0.0) or 0.0)
        for p in result.patterns
    )
    type_counts = ", ".join(
        f"{PATTERN_TYPE_LABELS.get(k, k)}: {v}"
        for k, v in sorted(result.network_summary.get("pattern_counts", {}).items())
    )
    st.caption(
        f"Detected {len(result.patterns)} pattern instance(s) ({type_counts}) across "
        f"{len(all_pattern_tx)} unique participating transaction(s). Gross pattern edge "
        f"volume is {format_kzt(gross_edge_total)}; overlapping patterns share transactions "
        "and must not be counted as independent confirmed fraud incidents. Pattern strength "
        "is evidence-match quality, not probability of fraud."
    )

    # Filters (type, risk, strength, account, transaction, time interval).
    with st.expander("Filter patterns (type, risk score, strength, account, transaction, time interval)", expanded=False):
        present_types = [t for t in PATTERN_TYPES if any(str(p["pattern_type"]) == t for p in result.patterns)]
        f1, f2, f3 = st.columns([1.5, 1.0, 1.0])
        with f1:
            selected_types = st.multiselect(
                "Pattern type",
                options=present_types,
                default=present_types,
                format_func=lambda x: f"{PATTERN_TYPE_LABELS.get(x, x)} ({x})",
                key="network_pat_filter_types",
            )
        with f2:
            min_risk = st.slider(
                "Minimum pattern risk score", 0, 100, 0, step=1,
                key="network_pat_filter_min_risk",
            )
        with f3:
            min_strength = st.slider(
                "Minimum pattern strength", 0.0, 1.0, 0.0, step=0.05,
                key="network_pat_filter_min_strength",
            )
        f4, f5, f6, f7 = st.columns([1.0, 1.0, 1.0, 1.0])
        with f4:
            acct_filter = st.text_input(
                "Account contains", placeholder="e.g. ACC0188", key="network_pat_filter_account"
            )
        with f5:
            tx_filter = st.text_input(
                "Transaction ID contains", placeholder="e.g. T000755", key="network_pat_filter_tx"
            )
        pattern_dates = []
        for p in result.patterns:
            try:
                pattern_dates.append(pd.Timestamp(str(p.get("start_time", ""))).date())
            except Exception:
                pass
        if pattern_dates:
            min_date = min(pattern_dates)
            max_date = max(pattern_dates)
            with f6:
                start_date = st.date_input(
                    "From date", value=min_date, min_value=min_date, max_value=max_date,
                    key="network_pat_filter_start",
                )
            with f7:
                end_date = st.date_input(
                    "To date", value=max_date, min_value=min_date, max_value=max_date,
                    key="network_pat_filter_end",
                )
        else:
            start_date = end_date = None

    filtered_ids: list[str] = []
    for p in result.patterns:
        pid = str(p["pattern_id"])
        ptype = str(p.get("pattern_type", ""))
        if selected_types and ptype not in selected_types:
            continue
        risk = p.get("pattern_risk_score")
        if risk is not None and float(risk) < float(min_risk):
            continue
        if float(p.get("strength", 0.0) or 0.0) < float(min_strength):
            continue
        if acct_filter.strip():
            if not any(
                acct_filter.strip().lower() in str(a).lower()
                for a in p.get("accounts", [])
            ):
                continue
        if tx_filter.strip():
            if not any(
                tx_filter.strip().lower() in str(t).lower()
                for t in p.get("transaction_ids", [])
            ):
                continue
        if start_date is not None and end_date is not None:
            try:
                pdate = pd.Timestamp(str(p.get("start_time", ""))).date()
                if pdate < start_date or pdate > end_date:
                    continue
            except Exception:
                pass
        filtered_ids.append(pid)

    if not filtered_ids:
        st.info("No patterns match the current filters. Adjust filters to view patterns.")
        return

    # Preserve a cross-page selected pattern even if filters would hide it.
    requested_pid = st.session_state.get("network_pattern_select")
    if requested_pid in pattern_by_id and requested_pid not in filtered_ids:
        filtered_ids.append(str(requested_pid))
    options = filtered_ids
    if st.session_state.get("network_pattern_select") not in options:
        st.session_state.pop("network_pattern_select", None)

    def _pattern_label(pid: str) -> str:
        p = pattern_by_id[pid]
        return (
            f"#{p.get('rank', '?')} {pid} · {p.get('pattern_label', p['pattern_type'])} · "
            f"strength {float(p.get('strength', 0.0)):.2f} · risk {p.get('pattern_risk_score', 'n/a')}"
        )

    selected_pid = st.selectbox(
        "Select detected pattern",
        options=options,
        format_func=_pattern_label,
        key="network_pattern_select",
    )
    p = pattern_by_id[str(selected_pid)]
    pattern_type = str(p.get("pattern_type", ""))
    overlap = p.get("overlap", {})
    roles_text = "; ".join(
        f"{acct}: {'/'.join(roles) if isinstance(roles, (list, tuple)) else roles}"
        for acct, roles in sorted(p.get("roles", {}).items())
    )
    consistency = p.get("consistency", {})
    try:
        packet = get_entity_evidence(result, "pattern", str(selected_pid))
    except Exception:
        packet = None

    left, right = st.columns([1.15, 1.35])
    with left:
        st.markdown(
            f"""
<div class="trace-card">
  <h4>{esc(p['pattern_id'])} · {esc(p.get('pattern_label', p['pattern_type']))} · rank #{int(p.get('rank', 0) or 0)}</h4>
  <div class="trace-kv">
    <div><div class="k">Pattern type / strength</div><div class="v">{esc(p['pattern_type'])} · {float(p.get('strength', 0.0)):.2f}</div></div>
    <div><div class="k">Pattern risk score</div><div class="v">{esc(p.get('pattern_risk_score', 'n/a'))}/100</div></div>
    <div><div class="k">Max / mean tx risk</div><div class="v">{esc(p.get('max_transaction_risk', 'n/a'))} / {esc(p.get('mean_transaction_risk', 'n/a'))}</div></div>
    <div><div class="k">Max account risk</div><div class="v">{esc(p.get('max_account_risk', 'n/a'))}/100</div></div>
    <div><div class="k">Start / end</div><div class="v" style="font-size:0.78rem;">{esc(p.get('start_time', ''))} → {esc(p.get('end_time', ''))}</div></div>
    <div><div class="k">Duration</div><div class="v">{float(p.get('duration_minutes', 0.0)):.1f} min</div></div>
    <div><div class="k">Transactions / accounts</div><div class="v">{len(p.get('transaction_ids', []))} / {len(p.get('accounts', []))}</div></div>
    <div><div class="k">Max consecutive rel. diff</div><div class="v">{float(consistency.get('max_relative_difference_consecutive', 0.0) or 0.0) * 100:.1f}%</div></div>
    <div><div class="k">Retention ratio</div><div class="v">{consistency.get('retention_ratio', 'n/a')}</div></div>
    <div><div class="k">Distinct senders / receivers</div><div class="v">{esc(consistency.get('distinct_senders', 'n/a'))} / {esc(consistency.get('distinct_receivers', 'n/a'))}</div></div>
  </div>
  <div class="trace-muted" style="margin-top:0.35rem;"><b>Roles:</b> {esc(roles_text)}</div>
  <div class="k" style="font-size:0.72rem;color:#64748b;text-transform:uppercase;letter-spacing:0.03em;margin-top:0.45rem;">Pattern evidence</div>
  <div style="font-size:0.9rem;color:#1e293b;line-height:1.45;">{esc(p.get('explanation', ''))}</div>
  <div class="trace-muted" style="margin-top:0.4rem;"><b>Limitations:</b> {esc(p.get('limitations', ''))}</div>
  <div class="trace-muted" style="margin-top:0.35rem;"><b>Overlap:</b> {esc(', '.join(overlap.get('pattern_ids', [])) if overlap.get('pattern_ids') else 'none')} · shared tx: {esc(', '.join(overlap.get('shared_transaction_ids', [])) if overlap.get('shared_transaction_ids') else 'none')}</div>
</div>
""",
            unsafe_allow_html=True,
        )
    with right:
        st.plotly_chart(
            build_pattern_figure(p, tx, accounts),
            width="stretch",
            config={"displayModeBar": False},
            key=f"pattern_topology_{selected_pid}",
        )
        st.caption(
            "Topology uses only canonical directed relations from this pattern record. "
            "Arrows show recorded direction/chronology evidence, not proof of fund provenance."
        )

    # Actions: review, copilot, reports.
    action_cols = st.columns([1.0, 1.0, 1.0, 1.0])
    queued = is_in_review_queue(st.session_state, result, "pattern", str(selected_pid))
    with action_cols[0]:
        if st.button(
            "Marked for review" if queued else "Mark pattern for review",
            key=f"pattern_mark_review_{selected_pid}",
            disabled=queued,
            width="stretch",
        ):
            _, created = mark_for_review_in_state(
                st.session_state, result, "pattern", str(selected_pid)
            )
            st.session_state["pattern_review_message"] = (
                "Added pattern to Review Queue (To review). Canonical scores unchanged."
                if created
                else "Already in Review Queue; no duplicate created."
            )
            st.rerun()
        if st.session_state.get("pattern_review_message"):
            st.success(st.session_state["pattern_review_message"])
            st.session_state.pop("pattern_review_message", None)
    with action_cols[1]:
        st.button(
            "Open pattern in Copilot →",
            on_click=_open_copilot,
            args=("pattern", str(selected_pid)),
            key=f"pattern_open_copilot_{selected_pid}",
            type="primary",
            width="stretch",
        )
    with action_cols[2]:
        if packet is not None:
            st.download_button(
                "Download report (CSV)",
                data=report_csv_bytes(packet),
                file_name=report_filename("pattern", str(selected_pid), "csv"),
                mime="text/csv",
                key=f"pattern_report_csv_{selected_pid}",
                width="stretch",
            )
    with action_cols[3]:
        if packet is not None:
            st.download_button(
                "Download report (PDF)",
                data=report_pdf_bytes(packet),
                file_name=report_filename("pattern", str(selected_pid), "pdf"),
                mime="application/pdf",
                key=f"pattern_report_pdf_{selected_pid}",
                width="stretch",
            )

    # Cross-links to participating transactions and accounts.
    tx_ids = [str(t) for t in p.get("transaction_ids", [])]
    acct_ids = [str(a) for a in p.get("accounts", [])]
    nav_cols = st.columns([1.6, 0.9, 1.6, 0.9])
    with nav_cols[0]:
        chosen_tx = st.selectbox(
            "Participating transaction", options=tx_ids, key=f"pattern_tx_select_{selected_pid}"
        )
    with nav_cols[1]:
        if st.button("Open tx →", key=f"pattern_open_tx_{selected_pid}", width="stretch"):
            _open_transaction_investigation(str(chosen_tx))
            st.rerun()
    with nav_cols[2]:
        chosen_acct = st.selectbox(
            "Participating account", options=acct_ids, key=f"pattern_acct_select_{selected_pid}"
        )
    with nav_cols[3]:
        if st.button("Open acct →", key=f"pattern_open_acct_{selected_pid}", width="stretch"):
            _open_account_investigation(str(chosen_acct))
            st.rerun()

    tab_rel, tab_time, tab_audit = st.tabs(
        ["Directed relations", "Chronological evidence timeline", "Evidence packet & uncertainty"]
    )
    with tab_rel:
        rel_df = pd.DataFrame(p.get("directed_relations", []))
        if len(rel_df):
            score_map = dict(
                zip(tx["transaction_id"].astype(str), tx["risk_score"].astype(int))
            )
            rel_df.insert(0, "hop", list(range(1, len(rel_df) + 1)))
            rel_df["tx_risk"] = rel_df["transaction_id"].astype(str).map(score_map)
            rel_df = rel_df.rename(
                columns={
                    "hop": "Hop",
                    "transaction_id": "Transaction ID",
                    "sender_account": "Sender",
                    "receiver_account": "Receiver",
                    "amount": "Amount (KZT)",
                    "timestamp": "Timestamp",
                    "tx_risk": "Tx risk",
                }
            )
            st.dataframe(
                rel_df,
                hide_index=True,
                width="stretch",
                height=min(360, max(150, 38 + 32 * len(rel_df))),
                column_config={
                    "Amount (KZT)": st.column_config.NumberColumn("Amount (KZT)", format="%.0f"),
                    "Tx risk": st.column_config.ProgressColumn(
                        "Tx risk", min_value=0, max_value=100, format="%d"
                    ),
                },
            )
        else:
            st.info("No directed relations recorded for this pattern.")
    with tab_time:
        if packet is not None:
            render_evidence_timeline(packet, title="Pattern chronological evidence timeline")
        else:
            st.info("Timeline evidence unavailable for this selection.")
    with tab_audit:
        if packet is not None:
            st.markdown("**Provenance references**")
            st.write(", ".join(packet.get("provenance_references", [])[:40]))
            st.markdown("**Plausible alternative explanations**")
            for alt in packet.get("plausible_alternative_explanations", [])[:8]:
                st.write("• " + str(alt))
            st.markdown("**Evidence limitations**")
            for lim in packet.get("evidence_limitations", [])[:8]:
                st.write("• " + str(lim))
            with st.expander("Bounded canonical evidence packet (JSON)"):
                st.json(
                    {
                        "entity_type": packet.get("entity_type"),
                        "entity_id": packet.get("entity_id"),
                        "dataset": packet.get("dataset"),
                        "risk_score": packet.get("risk_score"),
                        "risk_level": packet.get("risk_level"),
                        "pattern_risk_score": packet.get("pattern_risk_score"),
                        "strength": packet.get("strength"),
                        "triggered_indicators": packet.get("triggered_indicators", [])[:5],
                        "provenance_references": packet.get("provenance_references", [])[:40],
                    }
                )
        else:
            st.info("Canonical evidence packet unavailable.")

    with st.expander(f"All detected patterns ({len(result.patterns)})"):
        summary = result.patterns_df[
            [
                "rank",
                "pattern_id",
                "pattern_type",
                "pattern_label",
                "strength",
                "pattern_risk_score",
                "accounts_count",
                "transaction_count",
                "duration_minutes",
                "total_amount",
                "accounts",
                "transaction_ids",
                "overlap_pattern_ids",
                "limitations",
            ]
        ].copy()
        st.dataframe(
            summary,
            hide_index=True,
            width="stretch",
            height=min(420, max(160, 38 + 32 * len(summary))),
            column_config={
                "pattern_risk_score": st.column_config.ProgressColumn(
                    "Pattern risk", min_value=0, max_value=100, format="%d"
                ),
                "total_amount": st.column_config.NumberColumn(
                    "Total KZT", format="%.0f"
                ),
            },
        )


def _render_community_explorer(result: AnalysisResult, tx: pd.DataFrame, accounts: pd.DataFrame) -> None:
    """Optional community detection display: structural context only."""

    communities = list(getattr(result, "communities", []) or [])
    if not communities:
        return
    section_title("Graph communities (optional structural grouping)")
    summary = result.network_summary.get("communities", {}) or {}
    st.caption(
        f"Method: {summary.get('method', 'n/a')} · seed: {summary.get('seed', 'n/a')} · "
        f"resolution: {summary.get('resolution', 'n/a')} · modularity: {summary.get('modularity', 'n/a')} · "
        "Community membership is structural context only; it does NOT alter canonical risk scores, "
        "does not imply guilt or coordinated wrongdoing, and communities are not fraud networks."
    )
    with st.expander("Community detection method, projection & limitations"):
        st.write(
            "Projection: every non-self account pair becomes one undirected edge; parallel and "
            "bidirectional transfers are aggregated with edge weight = summed transfer amount. "
            "Self-transfers are excluded from the projection; isolated accounts are singleton communities. "
            "Deterministic seed/resolution documented above; Louvain with greedy-modularity fallback if needed."
        )
        st.write(str(summary.get("limitations", "")))
    ids = [str(c["community_id"]) for c in communities]
    if st.session_state.get("network_community_select") not in ids:
        st.session_state.pop("network_community_select", None)

    def _comm_label(cid: str) -> str:
        c = next((x for x in communities if str(x["community_id"]) == cid), {})
        return (
            f"{cid} · {c.get('member_count', len(c.get('member_accounts', [])))} accounts · "
            f"{c.get('internal_transaction_count', 0)} internal tx · "
            f"{c.get('high_risk_account_count', 0)} High-risk accounts"
        )

    selected_cid = st.selectbox(
        "Select community",
        options=ids,
        format_func=_comm_label,
        key="network_community_select",
    )
    c = next(x for x in communities if str(x["community_id"]) == str(selected_cid))
    left, right = st.columns([1.05, 1.4])
    with left:
        st.markdown(
            f"""
<div class="trace-card">
  <h4>{esc(c['community_id'])} · structural community</h4>
  <div class="trace-kv">
    <div><div class="k">Member accounts</div><div class="v">{int(c.get('member_count', 0))}</div></div>
    <div><div class="k">Internal transactions</div><div class="v">{int(c.get('internal_transaction_count', 0))}</div></div>
    <div><div class="k">Internal volume (structural)</div><div class="v">{esc(format_kzt(c.get('internal_transaction_volume', 0)))}</div></div>
    <div><div class="k">High-risk tx (internal)</div><div class="v">{int(c.get('high_risk_transaction_count', 0))}</div></div>
    <div><div class="k">High-risk accounts</div><div class="v">{int(c.get('high_risk_account_count', 0))}</div></div>
    <div><div class="k">Related patterns</div><div class="v">{len(c.get('related_pattern_ids', []))}</div></div>
  </div>
  <div class="trace-muted"><b>Roles summary:</b> {esc(', '.join(f'{k}: {v}' for k, v in (c.get('role_counts', {}) or {}).items()) or 'n/a')}</div>
  <div class="trace-muted" style="margin-top:0.3rem;"><b>Related patterns:</b> {esc(', '.join(c.get('related_pattern_ids', [])[:12]) or 'none')}</div>
  <div class="trace-muted" style="margin-top:0.3rem;"><b>Limitations:</b> {esc(c.get('limitations', ''))}</div>
</div>
""",
            unsafe_allow_html=True,
        )
        major = pd.DataFrame(c.get("major_accounts", []))
        if len(major):
            st.dataframe(
                major,
                hide_index=True,
                width="stretch",
                height=min(240, max(120, 38 + 30 * len(major))),
            )
        st.button(
            "Open community in Investigation Copilot →",
            on_click=_open_copilot,
            args=("community", str(selected_cid)),
            key=f"community_open_copilot_{selected_cid}",
            width="stretch",
        )
    with right:
        member_set = set(str(a) for a in c.get("member_accounts", []))
        focus = nx.MultiDiGraph()
        for node in sorted(member_set):
            if node in result.graph:
                focus.add_node(node, **dict(result.graph.nodes[node]))
        for u, v, key, data in result.graph.edges(keys=True, data=True):
            if u in member_set and v in member_set and str(u) != str(v):
                focus.add_edge(u, v, key=key, **data)
        fig = build_network_figure(
            focus,
            center=None,
            title=f"{selected_cid} structure ({focus.number_of_nodes()} accounts, {focus.number_of_edges()} internal non-self transactions)",
            max_edges=80,
        )
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False}, key=f"community_graph_{selected_cid}")
        st.caption(
            "Community graph shows internal non-self transactions only. It is a structural view, "
            "not a fraud-network assertion; overlapping patterns/transactions may be shared across communities."
        )
    try:
        c_packet = get_entity_evidence(result, "community", str(selected_cid))
        with st.expander("Community evidence timeline & provenance"):
            render_evidence_timeline(c_packet, title="Community internal transaction timeline")
            st.write(", ".join(c_packet.get("provenance_references", [])[:40]))
            for alt in c_packet.get("plausible_alternative_explanations", [])[:5]:
                st.write("• " + str(alt))
    except Exception:
        pass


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
    acct_meta = accounts.set_index("account")[
        ["risk_score", "risk_level", "primary_role"]
    ].to_dict("index")

    def _acct_label(acct: str) -> str:
        meta = acct_meta.get(acct, {})
        return (
            f"{acct} · {meta.get('risk_level', '')} ({int(meta.get('risk_score', 0))})"
            f" · {meta.get('primary_role', '')}"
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
    <div><div class="k">Primary role / all roles</div><div class="v">{esc(row.get('primary_role', ''))} · {esc(', '.join(row.get('account_roles', []) or []))}</div></div>
    <div><div class="k">Potential intermediary</div><div class="v">{'Yes' if bool(row['potential_intermediary']) else 'No'}</div></div>
    <div><div class="k">Linked patterns</div><div class="v">{esc(', '.join(row.get('pattern_ids', [])[:5]) if row.get('pattern_ids') else 'none')}</div></div>
  </div>
  <ul class="reason-list">{reasons_html}</ul>
</div>
""",
                unsafe_allow_html=True,
            )
            acct_action_cols = st.columns([1.0, 1.0])
            with acct_action_cols[0]:
                st.button(
                    "Open Account Investigation →",
                    on_click=_open_account_investigation,
                    args=(str(selected_account),),
                    key=f"network_open_account_{selected_account}",
                    type="secondary",
                    width="stretch",
                )
            with acct_action_cols[1]:
                st.button(
                    "Open in Investigation Copilot →",
                    on_click=_open_copilot,
                    args=("account", str(selected_account)),
                    key=f"network_open_copilot_{selected_account}",
                    type="primary",
                    width="stretch",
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
            display.insert(
                3,
                "primary_role",
                display["account"].astype(str).map(
                    lambda a: acct_meta.get(a, {}).get("primary_role", "")
                ),
            )
            st.dataframe(
                display,
                hide_index=True,
                width="stretch",
                height=min(320, 40 + 35 * len(display)),
                column_config={
                    "account": "Account",
                    "hop": "Hop",
                    "direction": "Direction",
                    "primary_role": "Primary role",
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
    # Unified pattern explorer (all pattern types)
    # ------------------------------------------------------------------
    _render_pattern_explorer(result, tx, accounts)

    # ------------------------------------------------------------------
    # Optional community detection (structural context only)
    # ------------------------------------------------------------------
    _render_community_explorer(result, tx, accounts)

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
            f"{cid} · {c.get('pattern_id', '')} · risk {c['chain_risk_score']}/100 · "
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
  <h4>{esc(chain['chain_id'])} · {esc(chain.get('pattern_id', ''))} · chain risk {int(chain['chain_risk_score'])}/100</h4>
  <div class="trace-seq">{esc(' → '.join(chain['account_sequence']))}</div>
  <div class="trace-muted" style="margin-top:0.25rem;">Intermediary account(s): {esc(', '.join(chain['intermediary_accounts']))} · strength {float(chain.get('strength', 0.0)):.2f} · overlap: {esc(', '.join(chain.get('overlap', {}).get('pattern_ids', [])) if chain.get('overlap', {}).get('pattern_ids') else 'none')}</div>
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
  <div class="trace-muted" style="margin-top:0.3rem;"><b>Limitation:</b> {esc(chain.get('limitations', ''))}</div>
</div>
""",
            unsafe_allow_html=True,
        )
        chain_queued = is_in_review_queue(st.session_state, result, "chain", str(selected_chain_id))
        chain_cols = st.columns([1.0, 1.0])
        with chain_cols[0]:
            st.button(
                "Open chain in Investigation Copilot →",
                on_click=_open_copilot,
                args=("chain", str(selected_chain_id)),
                key=f"chain_open_copilot_{selected_chain_id}",
                type="primary",
                width="stretch",
            )
        with chain_cols[1]:
            if st.button(
                "Marked for review" if chain_queued else "Mark chain for review",
                key=f"chain_mark_review_{selected_chain_id}",
                disabled=chain_queued,
                width="stretch",
            ):
                _, created = mark_for_review_in_state(
                    st.session_state, result, "chain", str(selected_chain_id)
                )
                st.session_state["chain_review_message"] = (
                    "Added chain to Review Queue (To review). Canonical scores unchanged."
                    if created
                    else "Already in Review Queue; no duplicate created."
                )
                st.rerun()
        if st.session_state.get("chain_review_message"):
            st.success(st.session_state["chain_review_message"])
            st.session_state.pop("chain_review_message", None)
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
                "pattern_id",
                "chain_risk_score",
                "length",
                "account_sequence",
                "transaction_ids",
                "start_time",
                "duration_minutes",
                "initial_amount",
                "final_amount",
                "overlap_pattern_ids",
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
