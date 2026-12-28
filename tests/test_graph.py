"""Graph, neighborhood and intermediary-chain tests."""

from __future__ import annotations

import networkx as nx
import pandas as pd
import pytest

from analytics.account_features import calculate_account_features
from analytics.transaction_features import calculate_transaction_features
from conftest import make_row, normalized_df
from graph.chain_detection import detect_intermediary_chains
from graph.graph_builder import build_transaction_graph
from graph.network_analysis import analyze_network, get_neighborhood
from services.analysis_service import run_analysis_from_transactions


def test_directed_graph_preserves_edge_direction():
    rows = [
        make_row("T1", sender="A", receiver="B", amount=1000),
        make_row("T2", timestamp="2026-12-01 11:00:00", sender="B", receiver="C", amount=900),
    ]
    graph = build_transaction_graph(normalized_df(rows))
    assert isinstance(graph, nx.MultiDiGraph)
    assert set(graph.nodes) == {"A", "B", "C"}
    assert graph.has_edge("A", "B")
    assert graph.has_edge("B", "C")
    assert not graph.has_edge("B", "A")
    assert not graph.has_edge("C", "B")
    edge = next(iter(graph.get_edge_data("A", "B").values()))
    assert edge["transaction_id"] == "T1"
    assert edge["amount"] == pytest.approx(1000)


def test_multiple_transactions_between_same_accounts_are_preserved():
    rows = [
        make_row("T1", timestamp="2026-12-01 10:00:00", sender="A", receiver="B", amount=1000),
        make_row("T2", timestamp="2026-12-01 11:00:00", sender="A", receiver="B", amount=2500),
        make_row("T3", timestamp="2026-12-01 12:00:00", sender="B", receiver="A", amount=500),
    ]
    graph = build_transaction_graph(normalized_df(rows))
    assert graph.number_of_nodes() == 2
    assert graph.number_of_edges() == 3
    ab_edges = graph.get_edge_data("A", "B")
    assert len(ab_edges) == 2
    assert {e["transaction_id"] for e in ab_edges.values()} == {"T1", "T2"}
    assert {e["amount"] for e in ab_edges.values()} == {1000, 2500}
    assert len(graph.get_edge_data("B", "A")) == 1


def test_two_hop_neighborhood_extraction():
    rows = [
        make_row("T1", sender="A", receiver="B", amount=100),
        make_row("T2", timestamp="2026-12-01 11:00:00", sender="B", receiver="C", amount=100),
        make_row("T3", timestamp="2026-12-01 12:00:00", sender="C", receiver="D", amount=100),
    ]
    graph = build_transaction_graph(normalized_df(rows))
    one = get_neighborhood(graph, "A", hops=1)
    assert set(one["nodes"]) == {"A", "B"}
    assert one["first_degree_count"] == 1
    assert one["second_degree_count"] == 0
    two = get_neighborhood(graph, "A", hops=2)
    assert set(two["nodes"]) == {"A", "B", "C"}
    assert two["first_degree_count"] == 1
    assert two["second_degree_count"] == 1
    assert two["neighbors"].set_index("account").loc["B", "direction"] == "outgoing"
    with pytest.raises(KeyError):
        get_neighborhood(graph, "UNKNOWN", hops=1)


def test_graph_with_isolated_accounts_remains_valid():
    rows = [make_row("T1", sender="A", receiver="B", amount=1000)]
    tx = normalized_df(rows)
    accounts = calculate_account_features(tx)
    extra = pd.DataFrame(
        [
            {
                **{c: accounts.iloc[0][c] for c in accounts.columns},
                "account": "ISOLATED",
                "incoming_count": 0,
                "outgoing_count": 0,
                "total_received": 0.0,
                "total_sent": 0.0,
                "unique_counterparties": 0,
            }
        ]
    )
    accounts_with_isolated = pd.concat([accounts, extra], ignore_index=True)
    graph = build_transaction_graph(tx, accounts_with_isolated)
    assert "ISOLATED" in graph.nodes
    assert graph.degree("ISOLATED") == 0
    metrics = analyze_network(graph, accounts_with_isolated)
    assert metrics["node_count"] == 3
    assert metrics["isolated_node_count"] == 1
    assert metrics["edge_count"] == 1


def test_intermediary_chain_detected_with_evidence():
    rows = [
        make_row("T1", timestamp="2026-12-01 10:00:00", sender="A", receiver="B", amount=10000, age=500),
        make_row("T2", timestamp="2026-12-01 10:10:00", sender="B", receiver="C", amount=9500, age=10),
    ]
    result = run_analysis_from_transactions(normalized_df(rows))
    b = result.accounts[result.accounts["account"] == "B"].iloc[0]
    assert bool(b["potential_intermediary"]) is True
    assert len(result.chains) == 1
    chain = result.chains[0]
    assert chain["account_sequence"] == ["A", "B", "C"]
    assert chain["transaction_ids"] == ["T1", "T2"]
    assert chain["intermediary_accounts"] == ["B"]
    assert chain["hops"][1]["minutes_since_previous"] == pytest.approx(10.0)
    assert chain["hops"][1]["amount"] == pytest.approx(9500)
    assert "forwarded" in chain["explanation"].lower()
    assert "95%" in chain["explanation"]
    assert "10 minutes" in chain["explanation"]
    assert len(chain["reasons"]) >= 2


def test_non_intermediary_with_both_sides_and_partial_forwarding_not_flagged():
    rows = [
        make_row("T1", timestamp="2026-12-01 10:00:00", sender="A", receiver="B", amount=10000, age=500),
        # B only forwards 40% within window -> not a substantial pass-through.
        make_row("T2", timestamp="2026-12-01 10:10:00", sender="B", receiver="C", amount=4000, age=500),
    ]
    result = run_analysis_from_transactions(normalized_df(rows))
    b = result.accounts[result.accounts["account"] == "B"].iloc[0]
    assert bool(b["potential_intermediary"]) is False
    assert result.chains == []


def test_slow_forwarding_outside_window_does_not_form_chain():
    rows = [
        make_row("T1", timestamp="2026-12-01 10:00:00", sender="A", receiver="B", amount=10000, age=500),
        make_row("T2", timestamp="2026-12-03 10:00:00", sender="B", receiver="C", amount=9500, age=500),
    ]
    result = run_analysis_from_transactions(normalized_df(rows))
    b = result.accounts[result.accounts["account"] == "B"].iloc[0]
    assert bool(b["potential_intermediary"]) is False
    assert result.chains == []


def test_chain_detection_function_returns_serializable_records(sample_result):
    chain = sample_result.chains[0]
    assert isinstance(chain["chain_id"], str) and chain["chain_id"].startswith("CHAIN-")
    assert chain["account_sequence"][0] == chain["hops"][0]["sender_account"]
    assert chain["account_sequence"][-1] == chain["hops"][-1]["receiver_account"]
    for hop in chain["hops"]:
        assert hop["transaction_id"] in sample_result.transactions["transaction_id"].values
    # All internal accounts are flagged candidates with forwarding evidence.
    for acct in chain["intermediary_accounts"]:
        row = sample_result.accounts[sample_result.accounts["account"] == acct].iloc[0]
        assert bool(row["potential_intermediary"]) is True
        assert row["forwarded_volume_ratio"] >= 0.5


def test_graph_edge_attributes_include_risk_scores_after_pipeline(sample_result):
    graph = sample_result.graph
    edge = next(iter(graph.edges(keys=True, data=True)))
    _u, _v, _key, data = edge
    assert data["transaction_id"].startswith("TXN")
    assert "risk_score" in data and "timestamp" in data and "amount" in data
    assert "risk_score" in graph.nodes[next(iter(graph.nodes))]


def test_weighted_pagerank_is_variable_deterministic_and_normalized():
    from graph.network_analysis import compute_network_metrics, weighted_pagerank

    rows = [
        make_row("T1", sender="A", receiver="B", amount=1000),
        make_row("T2", sender="B", receiver="C", amount=1000),
        make_row("T3", sender="A", receiver="C", amount=50),
        make_row("T4", sender="C", receiver="D", amount=500),
    ]
    graph = build_transaction_graph(normalized_df(rows))
    metrics = compute_network_metrics(graph).set_index("account")
    assert metrics["pagerank"].nunique() > 1
    assert metrics["pagerank"].sum() == pytest.approx(1.0, abs=1e-6)
    again = weighted_pagerank(graph)
    values = {str(k): float(v) for k, v in again.items()}
    assert len(set(round(v, 8) for v in values.values())) > 1
    # Upstream accounts receive less PageRank mass than downstream connectors/sink.
    assert metrics.loc["C", "pagerank"] > metrics.loc["A", "pagerank"]
    assert metrics.loc["B", "pagerank"] > metrics.loc["A", "pagerank"]


def test_pagerank_handles_empty_and_edgeless_graphs():
    from graph.network_analysis import weighted_pagerank

    empty = nx.DiGraph()
    assert weighted_pagerank(empty) == {}
    single = nx.DiGraph()
    single.add_node("A")
    assert weighted_pagerank(single) == {"A": 1.0}
    disconnected = nx.DiGraph()
    disconnected.add_nodes_from(["A", "B"])
    result = weighted_pagerank(disconnected)
    assert result["A"] == pytest.approx(0.5)
    assert result["B"] == pytest.approx(0.5)
