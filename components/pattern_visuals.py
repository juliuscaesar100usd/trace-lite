"""Pattern-specific topology visualizations using canonical pattern records (Stage 4).

Supports all seven pattern types: linear, circular, aggregation, split,
repeated_transfer, coordinated_amount, takeover_burst. Every rendered edge comes
from the canonical pattern's ``directed_relations``; no edges are invented.
Risk colors reflect canonical transaction risk scores; node colors reflect
canonical account risk levels.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from core.constants import (
    PATTERN_TYPE_LABELS,
    RISK_COLORS,
    RISK_LEVEL_HIGH,
    RISK_LEVEL_LOW,
    RISK_LEVEL_MEDIUM,
)


def _short(text: Any, max_len: int = 14) -> str:
    s = str(text)
    if len(s) <= max_len:
        return s
    if max_len <= 3:
        return s[:max_len]
    left = (max_len - 1) // 2
    return s[:left] + "…" + s[-(max_len - left - 1):]


def _fmt_amt(amount: float) -> str:
    a = float(amount or 0.0)
    if abs(a) >= 1_000_000:
        return f"{a / 1_000_000:.2f}M"
    if abs(a) >= 1_000:
        return f"{a / 1_000:.0f}k"
    return f"{a:.0f}"


def _acct_risk(accounts_df: pd.DataFrame) -> dict[str, dict[str, Any]]:
    if accounts_df is None or len(accounts_df) == 0:
        return {}
    return {
        str(r["account"]): r for r in accounts_df.to_dict("records")
    }


def _tx_risk(transactions_df: pd.DataFrame) -> dict[str, dict[str, Any]]:
    if transactions_df is None or len(transactions_df) == 0:
        return {}
    return {
        str(r["transaction_id"]): r for r in transactions_df.to_dict("records")
    }


def _parse_ts(value: Any) -> pd.Timestamp | None:
    try:
        if value is None or value == "":
            return None
        return pd.Timestamp(value)
    except Exception:
        return None


def build_pattern_figure_data(
    pattern: dict[str, Any],
    transactions_df: pd.DataFrame | None = None,
    accounts_df: pd.DataFrame | None = None,
) -> dict[str, Any]:
    """Compute deterministic positions/edges/node metadata from canonical record."""

    ptype = str(pattern.get("pattern_type", ""))
    relations = sorted(
        list(pattern.get("directed_relations", []) or []),
        key=lambda r: (str(r.get("timestamp", "")), str(r.get("transaction_id", ""))),
    )
    roles = pattern.get("roles", {}) or {}
    accounts = [str(a) for a in pattern.get("accounts", []) or []]
    for rel in relations:
        for key in ("sender_account", "receiver_account"):
            acct = str(rel.get(key, ""))
            if acct and acct not in accounts:
                accounts.append(acct)
    acct_info = _acct_risk(accounts_df) if accounts_df is not None else {}
    tx_info = _tx_risk(transactions_df) if transactions_df is not None else {}

    positions: dict[str, tuple[float, float]] = {}

    def role_of(acct: str) -> list[str]:
        r = roles.get(acct, [])
        return [r] if isinstance(r, str) else list(r or [])

    if ptype == "linear":
        seq = accounts or (
            [str(relations[0]["sender_account"])] + [str(r["receiver_account"]) for r in relations]
            if relations else []
        )
        spacing = 1.55 if len(seq) <= 4 else 1.75
        for i, acct in enumerate(seq):
            stagger = 0.10 if (i % 2 == 1 and len(seq) >= 4) else (-0.04 if len(seq) >= 4 else 0.0)
            positions[acct] = (i * spacing, stagger)
        layout = "linear"
    elif ptype == "circular":
        seq = accounts or []
        # Circular accounts should follow cycle order; derive from relations order.
        cycle_order: list[str] = []
        for rel in relations:
            s = str(rel.get("sender_account", ""))
            if s and s not in cycle_order:
                cycle_order.append(s)
        if not cycle_order:
            cycle_order = list(seq)
        n = max(1, len(cycle_order))
        for i, acct in enumerate(cycle_order):
            angle = math.pi / 2.0 - 2.0 * math.pi * i / n
            positions[acct] = (1.35 * math.cos(angle), 1.25 * math.sin(angle))
        layout = "circular"
    elif ptype == "aggregation":
        hub = None
        for acct in accounts:
            if "collection" in role_of(acct):
                hub = acct
                break
        hub = hub or pattern.get("supporting_evidence", {}).get("hub_account") or (
            str(relations[-1]["sender_account"]) if relations else (accounts[0] if accounts else "")
        )
        senders = [
            a for a in accounts
            if "source" in role_of(a)
        ]
        receivers = [
            a for a in accounts
            if "destination" in role_of(a)
        ]
        if not senders:
            senders = sorted({str(r["sender_account"]) for r in relations if str(r["receiver_account"]) == str(hub)})
        if not receivers:
            receivers = sorted({str(r["receiver_account"]) for r in relations if str(r["sender_account"]) == str(hub)})
        for acct in set(senders) | set(receivers):
            if acct != hub and acct not in positions:
                positions[acct] = (0.0, 0.0)
        positions[str(hub)] = (0.0, 0.0)
        for i, acct in enumerate(senders):
            y = (i - (len(senders) - 1) / 2.0) * (2.4 / max(1, len(senders)))
            positions[acct] = (-2.2, float(y))
        for i, acct in enumerate(receivers):
            y = (i - (len(receivers) - 1) / 2.0) * (2.0 / max(1, len(receivers))) if len(receivers) > 1 else 0.0
            positions[acct] = (2.2, float(y))
        layout = "aggregation"
    elif ptype == "split":
        hub = None
        for acct in accounts:
            if "distribution" in role_of(acct):
                hub = acct
                break
        hub = hub or pattern.get("supporting_evidence", {}).get("hub_account") or (
            str(relations[0]["receiver_account"]) if relations else ""
        )
        source = str(relations[0]["sender_account"]) if relations else ""
        recipients = sorted({str(r["receiver_account"]) for r in relations if str(r["sender_account"]) == str(hub)})
        positions[str(source)] = (-2.4, 0.0)
        positions[str(hub)] = (0.0, 0.0)
        for i, acct in enumerate(recipients):
            y = (i - (len(recipients) - 1) / 2.0) * (2.2 / max(1, len(recipients))) if len(recipients) > 1 else 0.0
            positions[acct] = (2.4, float(y))
        layout = "split"
    elif ptype == "repeated_transfer":
        sender = str(relations[0]["sender_account"]) if relations else (accounts[0] if accounts else "sender")
        receiver = str(relations[0]["receiver_account"]) if relations else (accounts[-1] if accounts else "receiver")
        positions[sender] = (-1.35, 0.0)
        positions[receiver] = (1.35, 0.0)
        layout = "repeated_transfer"
    elif ptype == "coordinated_amount":
        receiver = None
        for acct in accounts:
            if "collection" in role_of(acct):
                receiver = acct
                break
        receiver = receiver or (str(relations[0]["receiver_account"]) if relations else (accounts[-1] if accounts else "receiver"))
        senders: list[str] = []
        for rel in relations:
            s = str(rel["sender_account"])
            if s not in senders:
                senders.append(s)
        positions[receiver] = (1.75, 0.0)
        for i, acct in enumerate(senders):
            y = (i - (len(senders) - 1) / 2.0) * (2.6 / max(1, len(senders))) if len(senders) > 1 else 0.0
            x = -1.9 - 0.15 * (i % 2)
            positions[acct] = (float(x), float(y))
        layout = "coordinated_amount"
    elif ptype == "takeover_burst":
        sender = str(relations[0]["sender_account"]) if relations else (accounts[0] if accounts else "sender")
        recipients: list[str] = []
        for rel in relations:
            r = str(rel["receiver_account"])
            if r not in recipients:
                recipients.append(r)
        positions[sender] = (-1.75, 0.0)
        n = max(1, len(recipients))
        for i, acct in enumerate(recipients):
            y = (i - (n - 1) / 2.0) * (2.5 / n) if n > 1 else 0.0
            x = 1.65 + 0.15 * (i % 2)
            positions[acct] = (float(x), float(y))
        layout = "takeover_burst"
    else:
        for i, acct in enumerate(accounts):
            positions[acct] = (float(i), 0.0)
        layout = "generic"

    edges: list[dict[str, Any]] = []
    previous_ts: pd.Timestamp | None = None
    for idx, rel in enumerate(relations):
        tx_id = str(rel.get("transaction_id", ""))
        tx_row = tx_info.get(tx_id, {})
        risk_score = tx_row.get("risk_score")
        risk_level = tx_row.get("risk_level") or RISK_LEVEL_LOW
        timestamp = rel.get("timestamp", "")
        ts = _parse_ts(timestamp)
        gap_minutes = None
        if ts is not None and previous_ts is not None:
            gap_minutes = max(0.0, (ts.value - previous_ts.value) / 60_000_000_000.0)
        if ts is not None:
            previous_ts = ts
        sender = str(rel.get("sender_account", ""))
        receiver = str(rel.get("receiver_account", ""))
        edges.append(
            {
                "sequence": idx + 1,
                "transaction_id": tx_id,
                "sender": sender,
                "receiver": receiver,
                "amount": float(rel.get("amount", 0.0) or 0.0),
                "timestamp": str(timestamp),
                "risk_score": int(risk_score) if risk_score is not None else None,
                "risk_level": str(risk_level),
                "gap_minutes": gap_minutes,
                "x0": positions.get(sender, (0.0, 0.0))[0],
                "y0": positions.get(sender, (0.0, 0.0))[1],
                "x1": positions.get(receiver, (0.0, 0.0))[0],
                "y1": positions.get(receiver, (0.0, 0.0))[1],
            }
        )
    # For repeated-transfer parallel edges, assign distinct arcs.
    n_edges = len(edges)
    for idx, edge in enumerate(edges):
        if layout == "repeated_transfer" and n_edges > 1:
            edge["curve"] = float((idx - (n_edges - 1) / 2.0) * (0.55 / max(1, (n_edges - 1) / 2.0)))
        elif layout == "circular":
            edge["curve"] = 0.16
        elif layout == "aggregation" and edge["receiver"] != edge["sender"]:
            # Inflows curve slightly; outflow straight.
            edge["curve"] = 0.08 if edge["x1"] == 0.0 and edge["x0"] < 0 else 0.0
        elif layout == "coordinated_amount":
            edge["curve"] = 0.06
        else:
            edge["curve"] = 0.0
    nodes: list[dict[str, Any]] = []
    for acct in accounts:
        if acct not in positions:
            continue
        info = acct_info.get(acct, {})
        nodes.append(
            {
                "account": acct,
                "x": float(positions[acct][0]),
                "y": float(positions[acct][1]),
                "risk_score": info.get("risk_score"),
                "risk_level": str(info.get("risk_level") or RISK_LEVEL_LOW),
                "primary_role": info.get("primary_role", ""),
                "account_roles": info.get("account_roles", []) or [],
                "pattern_roles": role_of(acct),
                "incoming_count": info.get("incoming_count"),
                "outgoing_count": info.get("outgoing_count"),
            }
        )
    return {
        "pattern_id": pattern.get("pattern_id"),
        "pattern_type": ptype,
        "pattern_label": pattern.get("pattern_label")
        or PATTERN_TYPE_LABELS.get(ptype, ptype),
        "layouts": layout,
        "positions": positions,
        "edges": edges,
        "nodes": nodes,
        "summary": {
            "strength": pattern.get("strength"),
            "pattern_risk_score": pattern.get("pattern_risk_score"),
            "rank": pattern.get("rank"),
            "duration_minutes": pattern.get("duration_minutes"),
            "consistency": pattern.get("consistency", {}),
            "overlap": pattern.get("overlap", {}),
            "limitations": pattern.get("limitations", ""),
        },
    }


def _curve_points(x0: float, y0: float, x1: float, y1: float, curve: float, n: int = 18) -> tuple[list[float], list[float]]:
    ts = np.linspace(0.0, 1.0, n)
    if abs(curve) < 1e-9:
        return [float(x0 + (x1 - x0) * t) for t in ts], [float(y0 + (y1 - y0) * t) for t in ts]
    dx, dy = x1 - x0, y1 - y0
    length = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / length, dx / length
    cx = (x0 + x1) / 2.0 + nx * curve
    cy = (y0 + y1) / 2.0 + ny * curve
    xs = [(1 - t) ** 2 * x0 + 2 * (1 - t) * t * cx + t**2 * x1 for t in ts]
    ys = [(1 - t) ** 2 * y0 + 2 * (1 - t) * t * cy + t**2 * y1 for t in ts]
    return [float(v) for v in xs], [float(v) for v in ys]


def build_pattern_figure(
    pattern: dict[str, Any],
    transactions_df: pd.DataFrame | None = None,
    accounts_df: pd.DataFrame | None = None,
) -> go.Figure:
    """Build a readable risk-colored directed figure for any pattern type."""

    data = build_pattern_figure_data(pattern, transactions_df, accounts_df)
    edges = data["edges"]
    nodes = data["nodes"]
    summary = data["summary"]
    ptype = data["pattern_type"]
    p_label = data["pattern_label"]
    fig = go.Figure()
    title = (
        f"{data['pattern_id']} · {p_label} · strength {summary.get('strength')} · "
        f"pattern risk {summary.get('pattern_risk_score')} · rank #{summary.get('rank')}"
    )
    if not edges or not nodes:
        fig.add_annotation(
            text=(
                f"No graph edges available for {data['pattern_id'] or 'selection'}."
                if pattern
                else "No pattern selected."
            ),
            showarrow=False,
            font=dict(size=13, color="#64748b"),
        )
        fig.update_layout(
            title=dict(text=title, font=dict(size=14)),
            height=360,
            margin=dict(l=20, r=20, t=60, b=20),
            xaxis=dict(visible=False),
            yaxis=dict(visible=False),
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="#ffffff",
            font=dict(family="Inter, system-ui, sans-serif", size=12, color="#0f172a"),
        )
        return fig

    annotations: list[dict[str, Any]] = []
    edge_points: list[tuple[dict[str, Any], list[float], list[float]]] = []
    for edge in edges:
        xs, ys = _curve_points(
            edge["x0"], edge["y0"], edge["x1"], edge["y1"], float(edge.get("curve", 0.0))
        )
        edge_points.append((edge, xs, ys))
        color = RISK_COLORS.get(edge["risk_level"], "#94a3b8")
        width = 2.8 if edge["risk_level"] == RISK_LEVEL_HIGH else (2.1 if edge["risk_level"] == RISK_LEVEL_MEDIUM else 1.4)
        fig.add_trace(
            go.Scatter(
                x=xs,
                y=ys,
                mode="lines",
                line=dict(color=color, width=width),
                opacity=0.85,
                hoverinfo="skip",
                showlegend=False,
            )
        )
        # Arrow annotation along final segment near target.
        ax, ay = xs[-3], ys[-3]
        tx, ty = xs[-1], ys[-1]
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
                "arrowhead": 3,
                "arrowsize": 1.05,
                "arrowwidth": 1.5,
                "arrowcolor": color,
                "text": "",
                "opacity": 0.9,
            }
        )
        mid_idx = max(1, len(xs) // 2)
        mx, my = xs[mid_idx], ys[mid_idx]
        gap_text = (
            f"{edge['gap_minutes']:.0f}m" if edge.get("gap_minutes") is not None else ""
        )
        label = f"#{edge['sequence']} {_fmt_amt(edge['amount'])}" + (f" · {gap_text}" if gap_text else "")
        if ptype == "repeated_transfer":
            ts_short = str(edge["timestamp"])[5:16] if len(str(edge["timestamp"])) >= 16 else str(edge["timestamp"])
            label = f"#{edge['sequence']} {_fmt_amt(edge['amount'])} · {ts_short}"
        hover = (
            f"<b>#{edge['sequence']} · {edge['transaction_id']}</b><br>"
            f"{_short(edge['sender'], 24)} → {_short(edge['receiver'], 24)}<br>"
            f"{edge['amount']:,.0f} KZT · {edge['timestamp']}<br>"
            f"Risk: {edge['risk_score'] if edge['risk_score'] is not None else 'n/a'} ({edge['risk_level']})"
            + (f"<br>Gap: {edge['gap_minutes']:.1f} min" if edge.get("gap_minutes") is not None else "")
            + "<br>Evidence edge from canonical pattern record; ordering is not proof of causal fund tracing."
        )
        fig.add_trace(
            go.Scatter(
                x=[mx],
                y=[my],
                mode="markers+text",
                marker=dict(size=6, color=color, line=dict(color="#ffffff", width=1)),
                text=[label],
                textposition="middle center",
                textfont=dict(size=9.5, color="#334155"),
                hovertext=[hover],
                hoverinfo="text",
                showlegend=False,
            )
        )

    for level in (RISK_LEVEL_LOW, RISK_LEVEL_MEDIUM, RISK_LEVEL_HIGH):
        fig.add_trace(
            go.Scatter(
                x=[None],
                y=[None],
                mode="lines",
                name=f"{level} risk transaction edge",
                line=dict(color=RISK_COLORS[level], width=2.6),
                hoverinfo="skip",
                showlegend=True,
            )
        )

    for level in (RISK_LEVEL_LOW, RISK_LEVEL_MEDIUM, RISK_LEVEL_HIGH):
        group = [n for n in nodes if n["risk_level"] == level] or []
        if not group:
            continue
        role_note = lambda n: ", ".join(n.get("pattern_roles", [])) or ", ".join(n.get("account_roles", []) or []) or "unassigned"
        fig.add_trace(
            go.Scatter(
                x=[n["x"] for n in group],
                y=[n["y"] for n in group],
                mode="markers+text",
                name=f"{level} risk account ({len(group)})",
                marker=dict(
                    size=[
                        28 if "intermediary" in role_note(n) or "collection" in role_note(n) or "distribution" in role_note(n) else 22
                        for n in group
                    ],
                    color=RISK_COLORS[level],
                    line=dict(color="#ffffff", width=1.5),
                ),
                text=[_short(n["account"], 16) for n in group],
                textposition="bottom center",
                textfont=dict(size=10.5, color="#0f172a"),
                hovertext=[
                    f"<b>{n['account']}</b><br>Risk: {n['risk_score'] if n['risk_score'] is not None else 'n/a'} ({n['risk_level']})<br>"
                    f"Canonical role: {n.get('primary_role') or 'n/a'} ({', '.join(n.get('account_roles', []) or []) or 'n/a'})<br>"
                    f"Pattern role: {role_note(n)}<br>"
                    f"Incoming: {n.get('incoming_count')} · Outgoing: {n.get('outgoing_count')}"
                    for n in group
                ],
                hoverinfo="text",
                showlegend=True,
            )
        )

    # Pattern-specific supplementary annotation (summary/limitations).
    consistency = summary.get("consistency", {}) or {}
    extra_lines = []
    if ptype == "circular":
        retention = consistency.get("retention_ratio")
        extra_lines.append(
            f"Total loop duration: {float(summary.get('duration_minutes') or 0.0):.1f} min · "
            f"Retention: {float(retention) * 100:.1f}%"
            if retention is not None
            else f"Total loop duration: {float(summary.get('duration_minutes') or 0.0):.1f} min"
        )
    elif ptype == "aggregation":
        ev = pattern.get("supporting_evidence", {}) or {}
        extra_lines.append(
            f"Matched senders: {ev.get('distinct_matched_senders', 'n/a')} · "
            f"matched inflow: {_fmt_amt(float(ev.get('matched_inflow_amount', 0) or 0))} KZT · "
            f"outflow coverage: {float(ev.get('matched_inflow_to_outflow_ratio', 0) or 0) * 100:.0f}% "
            "(allocation hypothesis, not proof of provenance)"
        )
    elif ptype == "split":
        ev = pattern.get("supporting_evidence", {}) or {}
        extra_lines.append(
            f"Recipients: {ev.get('distinct_recipients', 'n/a')} · "
            f"forwarded ratio: {float(ev.get('forwarded_ratio', 0) or 0) * 100:.0f}% · "
            f"outflow total: {_fmt_amt(float(ev.get('outflow_total_amount', 0) or 0))} KZT"
        )
    elif ptype == "repeated_transfer":
        ev = pattern.get("supporting_evidence", {}) or {}
        extra_lines.append(
            f"Transfers: {ev.get('transfer_count', len(edges))} · "
            f"max relative range: {float(ev.get('relative_amount_range', 0) or 0) * 100:.1f}% · "
            f"near-round: {ev.get('near_round_amounts', 'n/a')}"
        )
    elif ptype == "coordinated_amount":
        ev = pattern.get("supporting_evidence", {}) or {}
        extra_lines.append(
            f"Senders: {ev.get('distinct_senders', 'n/a')} · "
            f"transfers: {ev.get('transfer_count', len(edges))} · "
            f"range: {float(ev.get('relative_amount_range', 0) or 0) * 100:.1f}%"
        )
    elif ptype == "takeover_burst":
        ev = pattern.get("supporting_evidence", {}) or {}
        extra_lines.append(
            f"Burst: {ev.get('transfer_count', len(edges))} tx in "
            f"{float(ev.get('duration_minutes', summary.get('duration_minutes') or 0.0) or 0.0):.0f} min · "
            f"night: {float(ev.get('night_fraction', 0) or 0) * 100:.0f}% · "
            f"new recipients: {float(ev.get('new_recipient_fraction', 0) or 0) * 100:.0f}%"
        )
    elif ptype == "linear":
        extra_lines.append(
            f"Chronological hops: {len(edges)} · duration: {float(summary.get('duration_minutes') or 0.0):.1f} min · "
            "strict chronology/amount consistency, not proof of fund provenance"
        )
    overlap_ids = (summary.get("overlap", {}) or {}).get("pattern_ids", [])
    if overlap_ids:
        extra_lines.append("Overlaps with: " + ", ".join(str(x) for x in overlap_ids[:6]))
    subtitle = " · ".join(extra_lines)
    if subtitle:
        annotations.append(
            {
                "x": 0.0,
                "y": 1.06,
                "xref": "paper",
                "yref": "paper",
                "showarrow": False,
                "text": subtitle[:280],
                "font": dict(size=10.5, color="#475569"),
                "align": "left",
            }
        )
    height = 470 if ptype in {"linear", "circular", "aggregation", "split"} else 440
    fig.update_layout(
        title=dict(text=title, font=dict(size=14), y=0.98),
        height=height,
        margin=dict(l=30, r=30, t=88, b=34),
        annotations=annotations,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="#ffffff",
        font=dict(family="Inter, system-ui, sans-serif", size=12, color="#0f172a"),
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=-0.05,
            xanchor="left",
            x=0,
            font=dict(size=9),
            bgcolor="rgba(255,255,255,0.85)",
        ),
        xaxis=dict(visible=False, zeroline=False),
        yaxis=dict(visible=False, zeroline=False),
    )
    # Equal-ish aspect for circular arrangement.
    if ptype == "circular":
        fig.update_yaxes(scaleanchor="x", scaleratio=1)
    return fig
