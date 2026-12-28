"""Centralized TRACE Lite analysis pipeline (Milestone 2A).

Pipeline order (Stage 4 contract)
---------------------------------
1. ingestion/normalization (outside this function when called via ``run_pipeline``)
2. base transaction features
3. base account features
4. behavioral patterns (Stage 2)
5. graph metrics
6. temporal network patterns (Stage 3)
7. evidence aggregation (indicators)
8. final transaction scores
9. final account scores
10. deterministic explanations
11. risk-colored graph
12. pattern ranking / overlap + legacy linear-chain view
13. canonical ``AnalysisResult`` consumed by UI and export

Both the Streamlit dashboard and the results.csv exporter call this module.
No other module calculates risk scores independently.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

import networkx as nx
import pandas as pd

from analytics.account_features import calculate_account_features
from analytics.anomaly_detection import (
    detect_account_anomalies,
    detect_transaction_anomalies,
)
from analytics.behavioral_patterns import detect_behavioral_patterns
from analytics.explanations import (
    generate_account_explanations,
    generate_transaction_explanations,
)
from analytics.monetary_matching import match_account_flows
from analytics.pattern_schema import (
    compute_pattern_overlaps,
    pattern_to_dataframe,
)
from analytics.risk_scoring import score_accounts, score_transactions
from analytics.roles_and_ranking import assign_account_roles, rank_patterns
from analytics.temporal_patterns import detect_temporal_patterns
from analytics.transaction_features import calculate_transaction_features
from core.config import AnalysisConfig, DEFAULT_CONFIG
from core.constants import BEHAVIORAL_PATTERN_TYPES, TEMPORAL_PATTERN_TYPES
from graph.chain_detection import chains_from_patterns, chains_to_dataframe
from graph.community_detection import detect_communities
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
    patterns: list[dict[str, Any]] = field(default_factory=list)
    patterns_df: pd.DataFrame = field(default_factory=pd.DataFrame)
    behavioral_patterns: list[dict[str, Any]] = field(default_factory=list)
    temporal_patterns: list[dict[str, Any]] = field(default_factory=list)
    scoring_summary: dict[str, Any] = field(default_factory=dict)
    account_roles: dict[str, str] = field(default_factory=dict)
    communities: list[dict[str, Any]] = field(default_factory=list)
    source_sha256: str | None = None

    @property
    def quality(self) -> dict[str, Any]:
        return self.ingestion_quality


def run_analysis_from_transactions(
    transactions: pd.DataFrame,
    config: AnalysisConfig | None = None,
    ingestion_quality: dict[str, Any] | None = None,
    rejected: pd.DataFrame | None = None,
    source_name: str = "uploaded.csv",
    source_sha256: str | None = None,
) -> AnalysisResult:
    """Run the deterministic analysis stages on normalized transactions."""

    cfg = config or DEFAULT_CONFIG
    if transactions is None or len(transactions) == 0:
        raise ValueError("Cannot analyse an empty transaction dataset.")

    # 1. Base transaction features (chronological FIFO monetary matching shared).
    matching = match_account_flows(transactions, cfg.fast_forward_window_hours)
    tx_base = calculate_transaction_features(transactions, cfg, matching=matching)

    # 2. Base account features.
    accounts_base = calculate_account_features(
        transactions, tx_base, cfg, matching=matching
    )

    # 3. Behavioral pattern layer (repeated transfers, coordinated amounts,
    #    takeover-like bursts) before graph/metrics/scoring.
    behavioral = detect_behavioral_patterns(transactions, tx_base, accounts_base, cfg)
    tx_features = behavioral.transactions
    accounts = behavioral.accounts

    # 4. Base graph + structural network metrics (fixed pure-Python PageRank).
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

    # 5. Temporal network pattern layer (linear/circular/aggregation/split).
    temporal = detect_temporal_patterns(
        transactions, tx_features, accounts, matching, cfg
    )
    patterns: list[dict[str, Any]] = behavioral.patterns + temporal.patterns
    patterns.sort(
        key=lambda p: (
            str(p.get("start_time", "")),
            str(p.get("pattern_id", "")),
        )
    )
    compute_pattern_overlaps(patterns)

    # 6. Evidence aggregation + final transaction scores.
    tx_detected = detect_transaction_anomalies(tx_features, cfg, patterns=patterns)
    tx_scored = score_transactions(tx_detected, cfg)

    # 7. Final account evidence + scores (uses canonical tx scores for contextual
    #    cluster exposure, capped so neighbour risk cannot drive High alone).
    accounts_detected = detect_account_anomalies(
        accounts, tx_scored, cfg, patterns=patterns
    )
    accounts_scored = score_accounts(accounts_detected, cfg)

    # 8. Account roles (source/intermediary/collection/distribution/circular/
    #    destination/exposure) from patterns + base evidence + exposure context.
    accounts_with_roles = assign_account_roles(
        accounts_scored, tx_scored, patterns, cfg
    )

    # 9. Deterministic explanations using effective contributions from scoring.
    tx_final = generate_transaction_explanations(tx_scored, cfg, patterns=patterns)
    accounts_final = generate_account_explanations(accounts_with_roles, cfg)

    # 10. Risk-colored graph.
    graph = build_transaction_graph(tx_final, accounts_final)
    network_summary = analyze_network(graph, accounts_final, cfg)

    # 11. Pattern ranking (uses final risk scores) + legacy linear-chain view.
    ranked_patterns = rank_patterns(patterns, tx_final, accounts_final, cfg)
    patterns_df = pattern_to_dataframe(ranked_patterns)
    chains = chains_from_patterns(ranked_patterns, tx_final, accounts_final, cfg)
    chains_df = chains_to_dataframe(chains)

    pattern_counts = dict(
        sorted(Counter(p["pattern_type"] for p in ranked_patterns).items())
    )
    network_summary["pattern_counts"] = pattern_counts
    network_summary["pattern_total"] = len(ranked_patterns)

    # 12. Optional community detection (structural context only; never alters
    #     canonical tx/account scores or patterns).
    communities, community_summary = detect_communities(
        tx_final, accounts_final, ranked_patterns
    )
    network_summary["communities"] = community_summary
    network_summary["community_count"] = len(communities)

    behavioral_patterns = [
        p for p in ranked_patterns if p["pattern_type"] in BEHAVIORAL_PATTERN_TYPES
    ]
    temporal_patterns = [
        p for p in ranked_patterns if p["pattern_type"] in TEMPORAL_PATTERN_TYPES
    ]
    account_roles = {
        str(r["account"]): str(r.get("primary_role", ""))
        for r in accounts_final.to_dict("records")
    }
    scoring_summary = {
        "method": cfg.scoring_method,
        "family_decay": cfg.family_decay,
        "transaction_levels": (
            tx_final["risk_level"].value_counts().to_dict()
            if "risk_level" in tx_final.columns
            else {}
        ),
        "account_levels": (
            accounts_final["risk_level"].value_counts().to_dict()
            if "risk_level" in accounts_final.columns
            else {}
        ),
        "pattern_counts": pattern_counts,
        "pattern_total": len(ranked_patterns),
        "community_count": len(communities),
    }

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
        patterns=ranked_patterns,
        patterns_df=patterns_df,
        behavioral_patterns=behavioral_patterns,
        temporal_patterns=temporal_patterns,
        scoring_summary=scoring_summary,
        account_roles=account_roles,
        communities=communities,
        source_sha256=source_sha256,
    )


def run_pipeline(
    source: Any, config: AnalysisConfig | None = None
) -> AnalysisResult:
    """Load, validate, normalize and analyse a CSV source end-to-end."""

    cfg = config or DEFAULT_CONFIG
    ingestion = ingest_transactions(source, cfg)
    source_sha256 = None
    try:
        import hashlib
        from pathlib import Path as _Path

        if isinstance(source, (bytes, bytearray)):
            source_sha256 = hashlib.sha256(bytes(source)).hexdigest()
        elif isinstance(source, (str, _Path)):
            p = _Path(source)
            if p.exists() and p.is_file():
                source_sha256 = hashlib.sha256(p.read_bytes()).hexdigest()
        elif hasattr(source, "getvalue"):
            data = source.getvalue()
            if isinstance(data, str):
                data = data.encode("utf-8")
            if isinstance(data, (bytes, bytearray)):
                source_sha256 = hashlib.sha256(bytes(data)).hexdigest()
        elif hasattr(source, "read"):
            pos = None
            try:
                pos = source.tell()
            except Exception:
                pos = None
            data = source.read()
            if isinstance(data, str):
                data = data.encode("utf-8")
            if isinstance(data, (bytes, bytearray)):
                source_sha256 = hashlib.sha256(bytes(data)).hexdigest()
            if pos is not None:
                try:
                    source.seek(pos)
                except Exception:
                    pass
    except Exception:
        source_sha256 = None
    return run_analysis_from_transactions(
        ingestion.transactions,
        config=cfg,
        ingestion_quality=ingestion.quality,
        rejected=ingestion.rejected,
        source_name=ingestion.source_name,
        source_sha256=source_sha256,
    )


def compute_overview_metrics(result: AnalysisResult) -> dict[str, Any]:
    """Metrics shown on the overview page (canonical source)."""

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
    pattern_counts = dict(
        sorted(Counter(p["pattern_type"] for p in result.patterns).items())
    )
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
        "patterns_detected": int(len(result.patterns)),
        "patterns_by_type": pattern_counts,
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
