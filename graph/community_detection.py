"""Optional deterministic graph community detection (Milestone 2B Stage 6).

Method: Louvain community detection (``networkx.algorithms.community.louvain_communities``)
on an undirected, simple, amount-weighted projection of the canonical account graph.

Documented policy:
* Projection: every non-self account pair is one undirected edge.
* Edge aggregation: parallel transfers between the pair in either direction are
  aggregated; edge weight = sum of transfer amounts; transaction count tracked.
* Self-transfers are excluded from community projection/edge weights.
* Isolated accounts (no non-self edges) become singleton communities.
* Parameters: resolution=1.0, seed=42, threshold=1e-7; deterministic node order.
* Fallback: if Louvain fails, deterministic greedy modularity communities;
  otherwise weakly connected components.
* Community membership is structural context only. It NEVER changes canonical
  transaction/account risk scores or implies a fraud network.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

import networkx as nx
import pandas as pd

COMMUNITY_LIMITATIONS = (
    "Community detection is an optional structural grouping aid only. "
    "Membership does not imply fraud, guilt, coordination or elevated risk and "
    "does not alter canonical transaction or account scores. Graph modularity "
    "and community structure do not prove wrongdoing."
)

COMMUNITY_METHOD_NOTE = (
    "Undirected simple weighted projection of non-self transfers "
    "(parallel/bidirectional edges aggregated by summed amount; self-transfers "
    "excluded; isolated accounts are singleton communities)."
)


def undirected_community_graph(
    transactions: pd.DataFrame,
) -> tuple[nx.Graph, dict[str, dict[str, Any]]]:
    """Build deterministic undirected weighted projection + edge stats."""

    graph = nx.Graph()
    accounts = sorted(
        set(transactions["sender_account"].astype(str))
        | set(transactions["receiver_account"].astype(str))
    )
    graph.add_nodes_from(accounts)
    edge_stats: dict[str, dict[str, Any]] = {}
    for row in transactions.itertuples(index=False):
        sender = str(row.sender_account)
        receiver = str(row.receiver_account)
        if sender == receiver:
            continue
        a, b = sorted((sender, receiver))
        key = f"{a}||{b}"
        stat = edge_stats.setdefault(
            key,
            {
                "account_a": a,
                "account_b": b,
                "weight": 0.0,
                "transaction_count": 0,
                "directed_volumes": defaultdict(float),
            },
        )
        amount = float(row.amount)
        stat["weight"] += amount
        stat["transaction_count"] += 1
        stat["directed_volumes"][f"{sender}->{receiver}"] += amount
    for key in sorted(edge_stats):
        stat = edge_stats[key]
        if graph.has_edge(stat["account_a"], stat["account_b"]):
            graph[stat["account_a"]][stat["account_b"]]["weight"] += stat["weight"]
            graph[stat["account_a"]][stat["account_b"]]["transaction_count"] += stat["transaction_count"]
        else:
            graph.add_edge(
                stat["account_a"],
                stat["account_b"],
                weight=float(stat["weight"]),
                transaction_count=int(stat["transaction_count"]),
            )
    return graph, {
        k: {
            "account_a": v["account_a"],
            "account_b": v["account_b"],
            "weight": round(float(v["weight"]), 2),
            "transaction_count": int(v["transaction_count"]),
            "directed_volumes": {dk: round(float(dv), 2) for dk, dv in sorted(v["directed_volumes"].items())},
        }
        for k, v in edge_stats.items()
    }


def detect_communities(
    transactions: pd.DataFrame,
    accounts_df: pd.DataFrame,
    patterns: list[dict[str, Any]],
    *,
    seed: int = 42,
    resolution: float = 1.0,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Return (communities, summary) with deterministic ordering."""

    graph, edge_stats = undirected_community_graph(transactions)
    nodes = sorted(graph.nodes())
    method = "louvain"
    fallback_used = False
    try:
        if graph.number_of_edges() == 0:
            partitions = [{n} for n in nodes] if nodes else []
            method = "singleton_no_edges"
        else:
            partitions = [
                set(c)
                for c in nx.community.louvain_communities(
                    graph,
                    weight="weight",
                    resolution=float(resolution),
                    seed=int(seed),
                )
            ]
    except Exception:
        fallback_used = True
        try:
            partitions = [
                set(c)
                for c in nx.community.greedy_modularity_communities(
                    graph, weight="weight"
                )
            ]
            method = "greedy_modularity_fallback"
        except Exception:
            partitions = [
                set(c) for c in nx.weakly_connected_components(graph)
            ]
            method = "weakly_connected_fallback"
    covered = set().union(*partitions) if partitions else set()
    for node in nodes:
        if node not in covered:
            partitions.append({node})
    # Deterministic partition ordering: member list lexicographic by first account.
    partitions = sorted(
        [sorted(p) for p in partitions if p],
        key=lambda members: (members[0], len(members), members),
    )
    modularity = None
    try:
        modularity = round(
            float(
                nx.community.modularity(
                    graph,
                    [set(p) for p in partitions],
                    weight="weight",
                    resolution=float(resolution),
                )
            ),
            6,
        )
    except Exception:
        modularity = None

    acct_map = {str(r["account"]): r for r in accounts_df.to_dict("records")}
    tx_by_id = {
        str(r["transaction_id"]): r for r in transactions.to_dict("records")
    }
    communities: list[dict[str, Any]] = []
    for idx, members in enumerate(partitions, start=1):
        member_set = set(members)
        community_id = f"COMM-{idx:03d}"
        internal_txs: list[str] = []
        internal_volume = 0.0
        high_tx_count = 0
        for tx_id, row in tx_by_id.items():
            sender = str(row["sender_account"])
            receiver = str(row["receiver_account"])
            if sender == receiver:
                continue
            if sender in member_set and receiver in member_set:
                internal_txs.append(tx_id)
                internal_volume += float(row["amount"])
                if int(row.get("risk_score", 0) or 0) >= 70:
                    high_tx_count += 1
        internal_txs.sort()
        related_patterns = sorted(
            {
                str(p["pattern_id"])
                for p in patterns
                if any(str(a) in member_set for a in p.get("accounts", []))
            }
        )
        high_accounts = sorted(
            a
            for a in members
            if int(acct_map.get(a, {}).get("risk_score", 0) or 0) >= 70
        )
        role_counts: dict[str, int] = defaultdict(int)
        for a in members:
            for role in acct_map.get(a, {}).get("account_roles", []) or []:
                role_counts[str(role)] += 1
        major_accounts = []
        for a in sorted(
            members,
            key=lambda x: (
                -int(acct_map.get(x, {}).get("risk_score", 0) or 0),
                -float(acct_map.get(x, {}).get("total_sent", 0.0) or 0.0),
                str(x),
            ),
        )[:8]:
            ar = acct_map.get(a, {})
            major_accounts.append(
                {
                    "account": a,
                    "risk_score": int(ar.get("risk_score", 0) or 0),
                    "risk_level": str(ar.get("risk_level", "") or ""),
                    "primary_role": str(ar.get("primary_role", "") or ""),
                    "account_roles": list(ar.get("account_roles", []) or []),
                    "incoming_count": int(ar.get("incoming_count", 0) or 0),
                    "outgoing_count": int(ar.get("outgoing_count", 0) or 0),
                    "total_received": round(float(ar.get("total_received", 0.0) or 0.0), 2),
                    "total_sent": round(float(ar.get("total_sent", 0.0) or 0.0), 2),
                }
            )
        explanation = (
            f"Community {community_id} contains {len(members)} account(s) connected by "
            f"{len(internal_txs)} internal non-self transaction(s) totaling "
            f"{internal_volume:,.0f} KZT (structural grouping only; not a fraud network "
            f"and does not alter canonical risk scores)."
        )
        communities.append(
            {
                "community_id": community_id,
                "member_accounts": members,
                "member_count": len(members),
                "transaction_ids": internal_txs,
                "internal_transaction_count": len(internal_txs),
                "internal_transaction_volume": round(float(internal_volume), 2),
                "high_risk_transaction_count": int(high_tx_count),
                "high_risk_account_count": int(len(high_accounts)),
                "high_risk_accounts": high_accounts,
                "related_pattern_ids": related_patterns,
                "major_accounts": major_accounts,
                "role_counts": dict(sorted(role_counts.items())),
                "explanation": explanation,
                "limitations": COMMUNITY_LIMITATIONS,
                "method": method,
                "seed": int(seed),
                "resolution": float(resolution),
                "does_not_change_scores": True,
            }
        )
    summary = {
        "method": method,
        "fallback_used": bool(fallback_used),
        "seed": int(seed),
        "resolution": float(resolution),
        "projection": COMMUNITY_METHOD_NOTE,
        "modularity": modularity,
        "community_count": len(communities),
        "isolated_account_count": int(sum(1 for n in nodes if graph.degree(n) == 0)),
        "self_transfers_excluded_from_projection": True,
        "limitations": COMMUNITY_LIMITATIONS,
    }
    return communities, summary
