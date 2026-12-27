"""Centralized TRACE Lite analysis pipeline.

Both the Streamlit dashboard and the results.csv exporter call this module.
No other module calculates risk scores independently.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import networkx as nx
import numpy as np
import pandas as pd

from analytics.account_features import calculate_account_features
from analytics.anomaly_detection import (
    detect_account_anomalies,
    detect_transaction_anomalies,
)
from analytics.explanations import (
    generate_account_explanations,
    generate_transaction_explanations,
)
from analytics.risk_scoring import score_accounts, score_transactions
from analytics.transaction_features import calculate_transaction_features
from core.config import AnalysisConfig, DEFAULT_CONFIG
from graph.chain_detection import chains_to_dataframe, detect_intermediary_chains
from graph.graph_builder import build_transaction_graph
from graph.network_analysis import analyze_network, compute_network_metrics
from ingestion.validator import ingest_transactions


@dataclass
class AnalysisResult:
    transactions: pd.DataFrame
    accounts: pd.DataFrame
    graph: nx.MultiDiGraph
    network_summary: dict[str, Any]
    chains: list[dict[str, Any]]
    chains_df: pd.DataFrame
    ingestion_quality: dict[str, Any] = field(default_factory=dict)
    rejected: pd.DataFrame = field(default_factory=pd.DataFrame)
    config: AnalysisConfig = DEFAULT_CONFIG
    source_name: str = "uploaded.csv"

    @property
    def quality(self) -> dict[str, Any]:
        return self.ingestion_quality


def run_analysis_from_transactions(
    transactions: pd.DataFrame,
    config: AnalysisConfig | None = None,
    ingestion_quality: dict[str, Any] | None = None,
    rejected: pd.DataFrame | None = None,
    source_name: str = "uploaded.csv",
) -> AnalysisResult:
    """Run the deterministic analysis stages on normalized transactions."""

    cfg = config or DEFAULT_CONFIG
    if transactions is None or len(transactions) == 0:
        raise ValueError("Cannot analyse an empty transaction dataset.")

    # 1. Transaction-level features
    tx_features = calculate_transaction_features(transactions, cfg)

    # 2. Account-level features
    accounts = calculate_account_features(transactions, tx_features, cfg)

    # 3. Graph structure + network metrics (needed for account scoring)
    base_graph = build_transaction_graph(transactions)
    network_metrics = compute_network_metrics(base_graph)
    accounts = accounts.merge(network_metrics, on="account", how="left")
    for col in (
        "unique_in_neighbors",
        "unique_out_neighbors",
        "betweenness_centrality",
        "pagerank",
        "degree_centrality",
    ):
        if col in accounts.columns:
            accounts[col] = accounts[col].fillna(0)

    # 4. Transaction anomaly detection and scoring
    tx_detected = detect_transaction_anomalies(tx_features, cfg)
    tx_scored = score_transactions(tx_detected, cfg)

    # 5. Account anomaly detection and scoring (uses canonical tx scores)
    accounts_detected = detect_account_anomalies(accounts, tx_scored, cfg)
    accounts_scored = score_accounts(accounts_detected, cfg)

    # 6. Deterministic explanations
    tx_final = generate_transaction_explanations(tx_scored, cfg)
    accounts_final = generate_account_explanations(accounts_scored, cfg)

    # 7. Final graph (with risk attributes) + network summary + chains
    graph = build_transaction_graph(tx_final, accounts_final)
    network_summary = analyze_network(graph, accounts_final, cfg)
    chains = detect_intermediary_chains(graph, accounts_final, cfg)
    chains_df = chains_to_dataframe(chains)

    # Reinforce the tiny-dataset color for testing determinism: no randomness.
    return AnalysisResult(
        transactions=tx_final,
        accounts=accounts_final,
        graph=graph,
        network_summary=network_summary,
        chains=chains,
        chains_df=chains_df,
        ingestion_quality=ingestion_quality or {},
        rejected=rejected if rejected is not None else pd.DataFrame(),
        config=cfg,
        source_name=source_name,
    )


def run_pipeline(
    source: Any, config: AnalysisConfig | None = None
) -> AnalysisResult:
    """Load, validate, normalize and analyse a CSV source end-to-end."""

    cfg = config or DEFAULT_CONFIG
    ingestion = ingest_transactions(source, cfg)
    return run_analysis_from_transactions(
        ingestion.transactions,
        config=cfg,
        ingestion_quality=ingestion.quality,
        rejected=ingestion.rejected,
        source_name=ingestion.source_name,
    )


def compute_overview_metrics(result: AnalysisResult) -> dict[str, Any]:
    """Metrics shown on the overview page and in reports (canonical source)."""

    tx = result.transactions
    accounts = result.accounts
    quality = result.ingestion_quality or {}
    high_tx = int((tx["risk_level"] == "High").sum())
    med_tx = int((tx["risk_level"] == "Medium").sum())
    low_tx = int((tx["risk_level"] == "Low").sum())
    high_acc = int((accounts["risk_level"] == "High").sum())
    med_acc = int((accounts["risk_level"] == "Medium").sum())
    low_acc = int((accounts["risk_level"] == "Low").sum())
    total_volume = float(tx["amount"].sum())
    return {
        "source_name": result.source_name,
        "accepted_rows": int(quality.get("accepted_rows", len(tx))),
        "rejected_rows": int(quality.get("rejected_rows", 0)),
        "total_rows": int(quality.get("total_rows", len(tx))),
        "total_transactions": int(len(tx)),
        "unique_accounts": int(len(accounts)),
        "total_volume": total_volume,
        "high_risk_transactions": high_tx,
        "medium_risk_transactions": med_tx,
        "low_risk_transactions": low_tx,
        "high_risk_accounts": high_acc,
        "medium_risk_accounts": med_acc,
        "low_risk_accounts": low_acc,
        "suspicious_chains": int(len(result.chains)),
        "potential_intermediaries": int(
            accounts.get("potential_intermediary", pd.Series(dtype=bool)).sum()
        ),
        "mean_transaction_risk": float(tx["risk_score"].mean()) if len(tx) else 0.0,
        "mean_account_risk": (
            float(accounts["risk_score"].mean()) if len(accounts) else 0.0
        ),
        "max_transaction_risk": int(tx["risk_score"].max()) if len(tx) else 0,
        "max_account_risk": (
            int(accounts["risk_score"].max()) if len(accounts) else 0
        ),
    }
