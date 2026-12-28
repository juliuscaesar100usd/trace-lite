"""Network-level metrics and neighborhood extraction."""

from __future__ import annotations

from typing import Any

import networkx as nx
import numpy as np
import pandas as pd

from core.config import AnalysisConfig, DEFAULT_CONFIG


def structural_graph(graph: nx.MultiDiGraph) -> nx.DiGraph:
    """Collapse parallel transfers into a simple directed graph for metrics.

    Node-level structural metrics (centrality, PageRank) benefit from a simple
    view so that a single pair with many transfers does not dominate. Edge
    weight is the summed amount between each ordered pair.
    """

    simple = nx.DiGraph()
    simple.add_nodes_from(graph.nodes())
    for u, v, data in graph.edges(data=True):
        amount = float(data.get("amount", 0.0) or 0.0)
        if simple.has_edge(u, v):
            simple[u][v]["weight"] += amount
            simple[u][v]["transaction_count"] += 1
        else:
            simple.add_edge(u, v, weight=amount, transaction_count=1)
    return simple


def weighted_pagerank(
    simple: nx.DiGraph,
    alpha: float = 0.85,
    tol: float = 1e-10,
    max_iter: int = 200,
) -> dict[str, float]:
    """Deterministic pure-Python weighted PageRank on a simple DiGraph.

    Implemented locally so the pipeline has no SciPy dependency (NetworkX's
    ``pagerank`` uses SciPy sparse solvers). Edge weights are non-negative
    amounts; zero-weight edges are skipped; dangling nodes distribute their
    rank uniformly. Returns ``{}`` for an empty graph and uniform values for a
    graph without edges (which is the mathematically valid solution there).
    """

    nodes = sorted(str(n) for n in simple.nodes())
    n = len(nodes)
    if n == 0:
        return {}
    if n == 1:
        return {nodes[0]: 1.0}
    index = {node: i for i, node in enumerate(nodes)}
    out_weight = [0.0] * n
    edges_by_u: list[list[tuple[int, float]]] = [[] for _ in range(n)]
    for u, v, data in simple.edges(data=True):
        if u == v:
            continue
        try:
            w = float(data.get("weight", 0.0) or 0.0)
        except (TypeError, ValueError):
            w = 0.0
        if not np.isfinite(w) or w <= 0:
            w = 1.0
        ui = index[str(u)]
        vi = index[str(v)]
        edges_by_u[ui].append((vi, w))
        out_weight[ui] += w
    rank = [1.0 / n] * n
    for _ in range(max_iter):
        new = [(1.0 - alpha) / n] * n
        dangling = 0.0
        for ui in range(n):
            if out_weight[ui] <= 0.0:
                dangling += rank[ui]
                continue
            contribution = alpha * rank[ui] / out_weight[ui]
            for vi, w in edges_by_u[ui]:
                new[vi] += contribution * w
        if dangling > 0:
            add = alpha * dangling / n
            for i in range(n):
                new[i] += add
        diff = sum(abs(new[i] - rank[i]) for i in range(n))
        rank = new
        if diff < tol:
            break
    total = sum(rank)
    if total > 0:
        rank = [r / total for r in rank]
    return {nodes[i]: float(rank[i]) for i in range(n)}


def compute_network_metrics(graph: nx.MultiDiGraph) -> pd.DataFrame:
    """Return structural graph metrics per account node."""

    nodes = list(graph.nodes())
    if not nodes:
        return pd.DataFrame(
            columns=[
                "account",
                "unique_in_neighbors",
                "unique_out_neighbors",
                "betweenness_centrality",
                "pagerank",
                "degree_centrality",
            ]
        )
    simple = structural_graph(graph)
    try:
        betweenness = nx.betweenness_centrality(simple, normalized=True)
    except Exception:
        betweenness = {n: 0.0 for n in nodes}
    pagerank = weighted_pagerank(simple, alpha=0.85)
    degree_cent = nx.degree_centrality(simple) if len(simple) else {n: 0.0 for n in nodes}

    rows = []
    for node in sorted(nodes):
        in_neighbors = set(simple.predecessors(node)) if node in simple else set()
        out_neighbors = set(simple.successors(node)) if node in simple else set()
        rows.append(
            {
                "account": node,
                "unique_in_neighbors": len(in_neighbors),
                "unique_out_neighbors": len(out_neighbors),
                "betweenness_centrality": float(betweenness.get(node, 0.0)),
                "pagerank": float(pagerank.get(node, 0.0)),
                "degree_centrality": float(degree_cent.get(node, 0.0)),
            }
        )
    return pd.DataFrame(rows).sort_values("account", kind="mergesort").reset_index(drop=True)


def get_neighborhood(
    graph: nx.MultiDiGraph, account: str, hops: int = 1
) -> dict[str, Any]:
    """Extract the 1- or 2-hop neighborhood around an account.

    Neighbors are found using the undirected view (both incoming and outgoing
    links count as immediate relationships). Returned edges are the original
    directed edges induced by the selected nodes.
    """

    account = str(account)
    if account not in graph:
        raise KeyError(f"Account {account!r} is not in the transaction graph.")
    hops = int(hops)
    if hops < 0 or hops > 2:
        raise ValueError("hops must be 0, 1 or 2")
    undirected = graph.to_undirected(as_view=True)
    distances = nx.single_source_shortest_path_length(
        undirected, account, cutoff=hops
    )
    selected = set(distances.keys())
    subgraph = graph.subgraph(selected).copy()

    neighbors = []
    account_attrs = dict(graph.nodes[account])
    for node, dist in sorted(distances.items(), key=lambda kv: (kv[1], str(kv[0]))):
        if node == account:
            continue
        attrs = graph.nodes[node]
        out_edges = list(graph.get_edge_data(account, node, default={}).values()) if graph.has_edge(account, node) else []
        in_edges = list(graph.get_edge_data(node, account, default={}).values()) if graph.has_edge(node, account) else []
        if out_edges and in_edges:
            direction = "both"
        elif out_edges:
            direction = "outgoing"
        elif in_edges:
            direction = "incoming"
        else:
            direction = "indirect"
        neighbors.append(
            {
                "account": node,
                "hop": int(dist),
                "direction": direction,
                "risk_score": attrs.get("risk_score"),
                "risk_level": attrs.get("risk_level"),
                "potential_intermediary": bool(attrs.get("potential_intermediary", False)),
                "is_new_account": bool(attrs.get("is_new_account", False)),
                "incoming_count": attrs.get("incoming_count"),
                "outgoing_count": attrs.get("outgoing_count"),
                "total_received": attrs.get("total_received"),
                "total_sent": attrs.get("total_sent"),
                "edges_to_selected": len(out_edges) + len(in_edges),
                "volume_to_selected": float(
                    sum(float(e.get("amount", 0.0)) for e in out_edges + in_edges)
                ),
            }
        )
    neighbors_df = pd.DataFrame(
        neighbors,
        columns=[
            "account",
            "hop",
            "direction",
            "risk_score",
            "risk_level",
            "potential_intermediary",
            "is_new_account",
            "incoming_count",
            "outgoing_count",
            "total_received",
            "total_sent",
            "edges_to_selected",
            "volume_to_selected",
        ],
    )
    return {
        "account": account,
        "hops": hops,
        "node_count": len(selected),
        "edge_count": subgraph.number_of_edges(),
        "nodes": sorted(selected),
        "hop_map": dict(distances),
        "subgraph": subgraph,
        "neighbors": neighbors_df,
        "first_degree_count": int(sum(1 for d in distances.values() if d == 1)),
        "second_degree_count": int(sum(1 for d in distances.values() if d == 2)),
        "account_attrs": account_attrs,
    }


def analyze_network(
    graph: nx.MultiDiGraph,
    accounts_df: pd.DataFrame | None = None,
    config: AnalysisConfig | None = None,
) -> dict[str, Any]:
    """Compute a deterministic network summary for the overview and UI."""

    _ = config or DEFAULT_CONFIG
    metrics = compute_network_metrics(graph)
    node_count = graph.number_of_nodes()
    edge_count = graph.number_of_edges()
    simple = structural_graph(graph)
    density = float(nx.density(simple)) if node_count > 1 else 0.0
    weak_components = list(nx.weakly_connected_components(graph)) if node_count else []
    strong_components = list(nx.strongly_connected_components(graph)) if node_count else []
    isolated = [n for n, d in graph.degree() if d == 0]
    top_betweenness = (
        metrics.sort_values(
            ["betweenness_centrality", "account"], ascending=[False, True], kind="mergesort"
        )
        .head(5)
        .to_dict("records")
        if len(metrics)
        else []
    )
    intermediaries = []
    if accounts_df is not None and len(accounts_df) > 0:
        flag_col = accounts_df.get("potential_intermediary")
        if flag_col is not None:
            sub = accounts_df[accounts_df["potential_intermediary"] == True]  # noqa: E712
            if "risk_score" in sub.columns:
                sub = sub.sort_values(
                    ["risk_score", "account"], ascending=[False, True], kind="mergesort"
                )
            intermediaries = [
                {
                    "account": str(r["account"]),
                    "risk_score": r.get("risk_score"),
                    "risk_level": r.get("risk_level"),
                    "forwarded_volume_ratio": _float_or_none(r.get("forwarded_volume_ratio")),
                    "min_forward_delay_minutes": _float_or_none(
                        r.get("min_forward_delay_minutes")
                    ),
                    "layering_event_count": int(r.get("layering_event_count", 0) or 0),
                    "fan_in_24h_max": int(r.get("fan_in_24h_max", 0) or 0),
                }
                for r in sub.to_dict("records")
            ]
    return {
        "node_count": int(node_count),
        "edge_count": int(edge_count),
        "pagerank_method": "pure_python_weighted_power_iteration",
        "density": density,
        "weakly_connected_components": len(weak_components),
        "strongly_connected_components": len(strong_components),
        "largest_weak_component_size": max((len(c) for c in weak_components), default=0),
        "isolated_node_count": len(isolated),
        "top_betweenness": top_betweenness,
        "potential_intermediaries": intermediaries,
        "potential_intermediary_count": len(intermediaries),
        "metrics": metrics,
    }


def _float_or_none(value: Any) -> float | None:
    try:
        if value is None or pd.isna(value):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None
