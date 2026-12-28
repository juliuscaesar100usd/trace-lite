"""Intermediary chain views over detected linear temporal flow patterns.

Milestone 2A detects temporal network patterns before scoring in
:mod:`analytics.temporal_patterns`. This module converts ranked linear-flow
patterns into the legacy chain records consumed by the dashboard and tests,
adding final transaction/account risk scores and overlap disclosure. Circular,
aggregation and split patterns are exposed separately in ``AnalysisResult.patterns``.
"""

from __future__ import annotations

from typing import Any

import networkx as nx
import pandas as pd

from analytics.risk_scoring import round_half_up
from analytics.temporal_patterns import _detect_linear_flows
from core.config import AnalysisConfig, DEFAULT_CONFIG


def _iso(ts: Any) -> str:
    return pd.Timestamp(ts).isoformat(sep=" ")


def _chain_reasons(
    chain: dict[str, Any],
    pattern: dict[str, Any] | None,
    config: AnalysisConfig,
) -> list[str]:
    reasons: list[str] = []
    path = chain.get("_path")
    if not path:
        return ["Linear flow pattern requires review; no hop evidence available."]
    sequence = chain["account_sequence"]
    intermediaries = chain["intermediary_accounts"]
    for node in intermediaries[:2]:
        node_index = sequence.index(node)
        incoming = path[node_index - 1]
        outgoing_edge = path[node_index]
        ratio = (
            outgoing_edge["amount"] / incoming["amount"]
            if incoming["amount"] > 0
            else 0.0
        )
        gap = (
            pd.Timestamp(outgoing_edge["timestamp"]).value
            - pd.Timestamp(incoming["timestamp"]).value
        ) / 60_000_000_000
        reasons.append(
            f"Intermediary {node} received {incoming['amount']:,.0f} KZT from "
            f"{incoming['sender_account']} and forwarded {outgoing_edge['amount']:,.0f} KZT "
            f"({ratio * 100:.0f}% of the received amount) to "
            f"{outgoing_edge['receiver_account']} within {gap:.0f} minutes "
            f"(transaction {incoming['transaction_id']} -> "
            f"{outgoing_edge['transaction_id']})."
        )
    max_rel_diff = float(
        (pattern or {}).get("consistency", {}).get(
            "max_relative_difference_consecutive", 0.0
        )
        or 0.0
    )
    if max_rel_diff <= config.layering_max_relative_diff:
        reasons.append(
            f"Transfer amounts were preserved across {len(path)} hops with a "
            f"maximum relative difference of {max_rel_diff * 100:.1f}%, "
            f"consistent with near-identical layering (timing/amount evidence, "
            f"not proof of fund provenance)."
        )
    else:
        initial = path[0]["amount"]
        final = path[-1]["amount"]
        duration = (
            pd.Timestamp(path[-1]["timestamp"]).value
            - pd.Timestamp(path[0]["timestamp"]).value
        ) / 60_000_000_000
        reasons.append(
            f"Transfers moved through {len(path)} chronologically ordered hops "
            f"from {path[0]['sender_account']} to {path[-1]['receiver_account']} "
            f"within {duration:.0f} minutes (initial {initial:,.0f} KZT, final "
            f"{final:,.0f} KZT); temporal/amount consistency is an allocation "
            f"hypothesis, not proof of fund tracing."
        )
    if pattern is not None:
        overlap = pattern.get("overlap", {}).get("pattern_ids", [])
        overlap_text = (
            f" Overlaps with pattern(s) {', '.join(overlap[:6])}."
            if overlap
            else ""
        )
        reasons.append(
            f"Pattern {pattern.get('pattern_id')} strength "
            f"{float(pattern.get('strength', 0.0)):.2f};{overlap_text} "
            f"Limitation: {pattern.get('limitations', '')}"
        )
    high_count = sum(1 for h in chain["hops"] if h["transaction_risk_score"] >= 70)
    medium_count = sum(
        1 for h in chain["hops"] if 40 <= h["transaction_risk_score"] < 70
    )
    reasons.append(
        f"{high_count} of {len(chain['hops'])} transfers in the chain are high-risk "
        f"and {medium_count} are medium-risk (highest transaction score "
        f"{chain['max_transaction_risk']}; highest account score along the chain "
        f"{chain['max_account_risk']})."
    )
    return reasons


def chains_from_patterns(
    patterns: list[dict[str, Any]],
    transactions_df: pd.DataFrame,
    accounts_df: pd.DataFrame,
    config: AnalysisConfig | None = None,
) -> list[dict[str, Any]]:
    """Build legacy chain records from linear temporal patterns (with final scores)."""

    cfg = config or DEFAULT_CONFIG
    tx_by_id = {
        str(r["transaction_id"]): r for r in transactions_df.to_dict("records")
    }
    account_info = {
        str(r["account"]): r for r in accounts_df.to_dict("records")
    }
    linear = [p for p in patterns if p.get("pattern_type") == "linear"]
    linear.sort(
        key=lambda p: (
            -int(p.get("pattern_risk_score", 0)),
            -float(p.get("strength", 0.0)),
            str(p.get("start_time", "")),
            str(p.get("pattern_id", "")),
        )
    )
    chains: list[dict[str, Any]] = []
    for idx, p in enumerate(linear, start=1):
        relations = sorted(
            p.get("directed_relations", []),
            key=lambda r: (str(r.get("timestamp", "")), str(r.get("transaction_id", ""))),
        )
        path: list[dict[str, Any]] = []
        for rel in relations:
            tx = tx_by_id.get(str(rel["transaction_id"]))
            if tx is None:
                continue
            path.append(
                {
                    "sender_account": str(rel["sender_account"]),
                    "receiver_account": str(rel["receiver_account"]),
                    "transaction_id": str(rel["transaction_id"]),
                    "amount": float(rel["amount"]),
                    "timestamp": pd.Timestamp(tx["timestamp"]),
                    "channel": str(tx.get("channel", "") or ""),
                    "city": str(tx.get("city", "") or ""),
                    "risk_score": int(round(float(tx.get("risk_score", 0) or 0))),
                    "risk_level": str(tx.get("risk_level", "") or ""),
                    "explanation": str(tx.get("explanation", "") or ""),
                }
            )
        if len(path) < 2:
            continue
        account_sequence = [path[0]["sender_account"]] + [
            e["receiver_account"] for e in path
        ]
        intermediary_accounts = account_sequence[1:-1]
        hops: list[dict[str, Any]] = []
        prev_ts = None
        prev_amount = None
        for hidx, edge in enumerate(path):
            if prev_ts is None:
                gap_minutes = 0.0
                amount_ratio = None
            else:
                gap_minutes = (
                    edge["timestamp"].value - prev_ts.value
                ) / 60_000_000_000
                amount_ratio = (
                    edge["amount"] / prev_amount if prev_amount else None
                )
            hops.append(
                {
                    "hop_number": hidx + 1,
                    "transaction_id": edge["transaction_id"],
                    "sender_account": edge["sender_account"],
                    "receiver_account": edge["receiver_account"],
                    "amount": round(edge["amount"], 2),
                    "timestamp": _iso(edge["timestamp"]),
                    "channel": edge["channel"],
                    "city": edge["city"],
                    "transaction_risk_score": edge["risk_score"],
                    "transaction_risk_level": edge["risk_level"],
                    "explanation": edge["explanation"],
                    "minutes_since_previous": round(gap_minutes, 2),
                    "amount_ratio_vs_previous": (
                        round(amount_ratio, 4) if amount_ratio is not None else None
                    ),
                }
            )
            prev_ts = edge["timestamp"]
            prev_amount = edge["amount"]

        tx_scores = [h["transaction_risk_score"] for h in hops]
        acct_scores = [
            int(account_info.get(acct, {}).get("risk_score", 0) or 0)
            for acct in account_sequence
        ]
        max_tx = max(tx_scores)
        avg_tx = sum(tx_scores) / len(tx_scores)
        max_acct = max(acct_scores)
        chain_score = round_half_up(
            min(
                100.0,
                0.40 * max_tx
                + 0.20 * avg_tx
                + 0.30 * max_acct
                + 0.10 * min(100.0, 25.0 * len(intermediary_accounts)),
            )
        )
        max_rel_diff = float(
            p.get("consistency", {}).get("max_relative_difference_consecutive", 0.0)
            or 0.0
        )
        retention = (
            path[-1]["amount"] / path[0]["amount"] if path[0]["amount"] > 0 else None
        )
        chain = {
            "chain_id": f"CHAIN-{idx:03d}",
            "pattern_id": p.get("pattern_id"),
            "pattern_type": "linear",
            "account_sequence": account_sequence,
            "intermediary_accounts": intermediary_accounts,
            "transaction_ids": [e["transaction_id"] for e in path],
            "hops": hops,
            "start_time": _iso(path[0]["timestamp"]),
            "end_time": _iso(path[-1]["timestamp"]),
            "duration_minutes": round(
                (
                    path[-1]["timestamp"].value - path[0]["timestamp"].value
                )
                / 60_000_000_000,
                2,
            ),
            "initial_amount": round(path[0]["amount"], 2),
            "final_amount": round(path[-1]["amount"], 2),
            "retention_ratio": round(retention, 4) if retention is not None else None,
            "max_transaction_risk": int(max_tx),
            "avg_transaction_risk": round(float(avg_tx), 2),
            "max_account_risk": int(max_acct),
            "chain_risk_score": int(chain_score),
            "max_relative_amount_difference": round(max_rel_diff, 4),
            "strength": float(p.get("strength", 0.0)),
            "consistency": dict(p.get("consistency", {})),
            "roles": dict(p.get("roles", {})),
            "overlap": dict(p.get("overlap", {})),
            "limitations": str(p.get("limitations", "")),
            "_path": path,
        }
        chain["reasons"] = _chain_reasons(chain, p, cfg)
        chain["explanation"] = " ".join(chain["reasons"])
        chain.pop("_path", None)
        chains.append(chain)
    return chains


def detect_intermediary_chains(
    graph: nx.MultiDiGraph,
    accounts_df: pd.DataFrame,
    config: AnalysisConfig | None = None,
) -> list[dict[str, Any]]:
    """Compatibility helper: extract linear chains from a risk-colored graph."""

    cfg = config or DEFAULT_CONFIG
    if graph.number_of_edges() == 0 or accounts_df is None:
        return []
    rows = []
    for u, v, key, data in graph.edges(keys=True, data=True):
        rows.append(
            {
                "transaction_id": str(data.get("transaction_id", key)),
                "timestamp": data.get("timestamp"),
                "sender_account": str(u),
                "receiver_account": str(v),
                "amount": float(data.get("amount", 0.0) or 0.0),
                "channel": str(data.get("channel", "") or ""),
                "city": str(data.get("city", "") or ""),
            }
        )
    tx_df = pd.DataFrame(rows)
    if len(tx_df) == 0:
        return []
    _records, raw_linear = _detect_linear_flows(tx_df, accounts_df, cfg)
    # Convert raw linear flows into minimal pattern-like records and reuse.
    patterns = []
    for item in raw_linear:
        patterns.append(
            {
                "pattern_id": "PAT-LIN-TMP",
                "pattern_type": "linear",
                "accounts": item["accounts"],
                "transaction_ids": [e["transaction_id"] for e in item["edges"]],
                "directed_relations": [
                    {
                        "sender_account": e["sender_account"],
                        "receiver_account": e["receiver_account"],
                        "transaction_id": e["transaction_id"],
                        "amount": float(e["amount"]),
                        "timestamp": _iso(e["timestamp"]),
                    }
                    for e in item["edges"]
                ],
                "start_time": _iso(item["edges"][0]["timestamp"]),
                "roles": item["roles"],
                "strength": item["strength"],
                "consistency": {},
                "limitations": "",
                "overlap": {"pattern_ids": [], "shared_transaction_ids": []},
            }
        )
    # Enrich transactions with graph risk attributes where available.
    edge_risk = {}
    for u, v, key, data in graph.edges(keys=True, data=True):
        edge_risk[str(data.get("transaction_id", key))] = {
            "risk_score": data.get("risk_score", 0),
            "risk_level": data.get("risk_level", ""),
            "explanation": data.get("explanation", ""),
        }
    for r in rows:
        risk = edge_risk.get(r["transaction_id"], {})
        r.update(
            {
                "risk_score": risk.get("risk_score", 0),
                "risk_level": risk.get("risk_level", ""),
                "explanation": risk.get("explanation", ""),
            }
        )
    tx_df = pd.DataFrame(rows)
    return chains_from_patterns(patterns, tx_df, accounts_df, cfg)


def chains_to_dataframe(chains: list[dict[str, Any]]) -> pd.DataFrame:
    columns = [
        "chain_id",
        "pattern_id",
        "chain_risk_score",
        "length",
        "account_sequence",
        "intermediary_accounts",
        "transaction_ids",
        "start_time",
        "end_time",
        "duration_minutes",
        "initial_amount",
        "final_amount",
        "max_transaction_risk",
        "max_account_risk",
        "overlap_pattern_ids",
        "explanation",
        "limitations",
    ]
    if not chains:
        return pd.DataFrame(columns=columns)
    rows = []
    for chain in chains:
        rows.append(
            {
                "chain_id": chain["chain_id"],
                "pattern_id": chain.get("pattern_id", ""),
                "chain_risk_score": chain["chain_risk_score"],
                "length": len(chain["transaction_ids"]),
                "account_sequence": " -> ".join(chain["account_sequence"]),
                "intermediary_accounts": ", ".join(chain["intermediary_accounts"]),
                "transaction_ids": ", ".join(chain["transaction_ids"]),
                "start_time": chain["start_time"],
                "end_time": chain["end_time"],
                "duration_minutes": chain["duration_minutes"],
                "initial_amount": chain["initial_amount"],
                "final_amount": chain["final_amount"],
                "max_transaction_risk": chain["max_transaction_risk"],
                "max_account_risk": chain["max_account_risk"],
                "overlap_pattern_ids": ", ".join(
                    chain.get("overlap", {}).get("pattern_ids", [])
                ),
                "explanation": chain["explanation"],
                "limitations": chain.get("limitations", ""),
            }
        )
    return pd.DataFrame(rows, columns=columns)
