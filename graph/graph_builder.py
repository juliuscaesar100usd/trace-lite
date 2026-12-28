"""Directed transaction graph construction.

We use :class:`networkx.MultiDiGraph` because:

* edges are directed, preserving the direction of money movement;
* parallel transfers between the same pair of accounts are preserved as
  distinct edges (each keyed by its ``transaction_id``), so individual
  evidence such as amount, timestamp, channel and risk score is never
  collapsed away;
* node and edge attributes can carry risk levels and explanations for the UI.
"""

from __future__ import annotations

from typing import Any

import networkx as nx
import pandas as pd


def _native(value: Any) -> Any:
    if value is None or isinstance(value, (list, tuple, dict, str)):
        return value
    try:
        import numpy as np

        if isinstance(value, (np.integer,)):
            return int(value)
        if isinstance(value, (np.floating,)):
            return None if np.isnan(value) else float(value)
        if isinstance(value, (np.bool_,)):
            return bool(value)
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return value


def build_transaction_graph(
    transactions: pd.DataFrame,
    accounts_df: pd.DataFrame | None = None,
) -> nx.MultiDiGraph:
    """Build a directed multi-graph from transactions and optional accounts."""

    graph = nx.MultiDiGraph()

    account_attrs: dict[str, dict] = {}
    if accounts_df is not None and len(accounts_df) > 0:
        for row in accounts_df.to_dict("records"):
            acct = str(row["account"])
            reasons = row.get("account_reasons")
            if reasons is None:
                reasons = row.get("reasons")
            explanation = row.get("account_explanation")
            if explanation is None:
                explanation = row.get("explanation")
            account_attrs[acct] = {
                "account": acct,
                "risk_score": _native(row.get("risk_score")),
                "risk_level": _native(row.get("risk_level")),
                "incoming_count": _native(row.get("incoming_count")),
                "outgoing_count": _native(row.get("outgoing_count")),
                "total_received": _native(row.get("total_received")),
                "total_sent": _native(row.get("total_sent")),
                "counterparty_count": _native(row.get("unique_counterparties")),
                "potential_intermediary": bool(row.get("potential_intermediary", False)),
                "is_new_account": bool(row.get("is_new_account", False)),
                "account_roles": list(row.get("account_roles", []) or []),
                "primary_role": str(row.get("primary_role", "") or ""),
                "pattern_ids": list(row.get("pattern_ids", []) or []),
                "reasons": list(reasons) if isinstance(reasons, (list, tuple)) else [],
                "explanation": explanation,
            }
            graph.add_node(acct, **account_attrs[acct])

    if len(transactions) == 0:
        return graph

    senders = transactions["sender_account"].astype(str).to_list()
    receivers = transactions["receiver_account"].astype(str).to_list()
    amounts = transactions["amount"].astype(float).to_list()
    timestamps = transactions["timestamp"].to_list()
    channels = transactions["channel"].astype(str).to_list()
    cities = transactions["city"].astype(str).to_list() if "city" in transactions.columns else [""] * len(transactions)
    tx_ids = transactions["transaction_id"].astype(str).to_list()
    tx_scores = (
        transactions["risk_score"].to_list()
        if "risk_score" in transactions.columns
        else [None] * len(transactions)
    )
    tx_levels = (
        transactions["risk_level"].to_list()
        if "risk_level" in transactions.columns
        else [None] * len(transactions)
    )
    tx_explanations = (
        transactions["explanation"].to_list()
        if "explanation" in transactions.columns
        else [None] * len(transactions)
    )
    tx_reasons = (
        transactions["reasons"].to_list()
        if "reasons" in transactions.columns
        else [None] * len(transactions)
    )

    # Compute minimal node stats if no account table was supplied.
    if accounts_df is None:
        stats: dict[str, dict] = {}
        for s, r, a in zip(senders, receivers, amounts):
            for acct in (s, r):
                stats.setdefault(
                    acct,
                    {
                        "account": acct,
                        "risk_score": None,
                        "risk_level": None,
                        "incoming_count": 0,
                        "outgoing_count": 0,
                        "total_received": 0.0,
                        "total_sent": 0.0,
                        "counterparty_count": None,
                        "potential_intermediary": False,
                        "is_new_account": False,
                        "account_roles": [],
                        "primary_role": "",
                        "pattern_ids": [],
                        "reasons": [],
                        "explanation": None,
                    },
                )
        for s, r, a in zip(senders, receivers, amounts):
            stats[s]["outgoing_count"] += 1
            stats[s]["total_sent"] += float(a)
            stats[r]["incoming_count"] += 1
            stats[r]["total_received"] += float(a)
            stats[s]["total_sent"] = _native(stats[s]["total_sent"])
            stats[r]["total_received"] = _native(stats[r]["total_received"])
        for acct, attrs in stats.items():
            if acct not in graph:
                graph.add_node(acct, **attrs)

    for i in range(len(transactions)):
        s = senders[i]
        r = receivers[i]
        for acct in (s, r):
            if acct not in graph:
                graph.add_node(
                    acct,
                    account=acct,
                    risk_score=None,
                    risk_level=None,
                    incoming_count=0,
                    outgoing_count=0,
                    total_received=0.0,
                    total_sent=0.0,
                    counterparty_count=None,
                    potential_intermediary=False,
                    is_new_account=False,
                    account_roles=[],
                    primary_role="",
                    pattern_ids=[],
                    reasons=[],
                    explanation=None,
                )
        key = tx_ids[i]
        graph.add_edge(
            s,
            r,
            key=key,
            transaction_id=key,
            sender_account=s,
            receiver_account=r,
            amount=float(amounts[i]),
            timestamp=timestamps[i],
            channel=channels[i],
            city=cities[i],
            risk_score=_native(tx_scores[i]),
            risk_level=_native(tx_levels[i]),
            explanation=tx_explanations[i],
            reasons=list(tx_reasons[i]) if isinstance(tx_reasons[i], (list, tuple)) else [],
            transaction_order=i,
        )

    return graph
