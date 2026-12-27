"""Suspicious intermediary-chain detection.

A chain is a directed sequence of transfers

    Source -> Intermediary 1 -> ... -> Destination

where every internal node is a *potential intermediary* account identified
from multiple supporting account-level indicators (forwarding ratio, speed,
layering similarity, fan-in, new-account support), and every consecutive pair
of transfers satisfies:

* chronological order within the configured hop window (default 24 hours);
* plausible fund-forwarding amount ratio (default 25%-200% of the previous
  transfer), so unrelated transfers are not glued together;
* no repeated account in the path (cycles are excluded).

Only evidence from actual transactions is used. Chains are ranked by a
composite chain score and returned with full hop-level evidence.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

import networkx as nx
import pandas as pd

from analytics.risk_scoring import round_half_up
from core.config import AnalysisConfig, DEFAULT_CONFIG

_NS_PER_MINUTE = 60_000_000_000


def _iso(ts: Any) -> str:
    return pd.Timestamp(ts).isoformat(sep=" ")


def _edge_records(graph: nx.MultiDiGraph) -> list[dict[str, Any]]:
    edges: list[dict[str, Any]] = []
    for u, v, key, data in graph.edges(keys=True, data=True):
        edges.append(
            {
                "sender": str(u),
                "receiver": str(v),
                "transaction_id": str(data.get("transaction_id", key)),
                "amount": float(data.get("amount", 0.0) or 0.0),
                "timestamp": pd.Timestamp(data.get("timestamp")),
                "channel": str(data.get("channel", "") or ""),
                "city": str(data.get("city", "") or ""),
                "risk_score": int(data.get("risk_score") or 0),
                "risk_level": data.get("risk_level") or "",
                "explanation": data.get("explanation") or "",
            }
        )
    edges.sort(
        key=lambda e: (e["timestamp"], e["transaction_id"], e["sender"], e["receiver"])
    )
    return edges


def detect_intermediary_chains(
    graph: nx.MultiDiGraph,
    accounts_df: pd.DataFrame,
    config: AnalysisConfig | None = None,
) -> list[dict[str, Any]]:
    """Detect evidence-backed intermediary chains in the transaction graph."""

    cfg = config or DEFAULT_CONFIG
    if graph.number_of_edges() == 0 or accounts_df is None or len(accounts_df) == 0:
        return []

    account_info = {
        str(r["account"]): r for r in accounts_df.to_dict("records")
    }
    candidates = {
        acct
        for acct, info in account_info.items()
        if bool(info.get("potential_intermediary", False))
        and int(info.get("incoming_count", 0) or 0) >= 1
        and int(info.get("outgoing_count", 0) or 0) >= 1
    }
    if not candidates:
        return []

    edges = _edge_records(graph)
    outgoing: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for edge in edges:
        outgoing[edge["sender"]].append(edge)

    hop_window_ns = int(cfg.chain_hop_window_hours * 60 * _NS_PER_MINUTE)
    min_ratio = float(cfg.chain_min_amount_ratio)
    max_ratio = float(cfg.chain_max_amount_ratio)
    max_edges = int(cfg.chain_max_edges)

    raw_paths: list[list[dict[str, Any]]] = []
    raw_limit = 5000

    def _valid_transition(
        prev: dict[str, Any], nxt: dict[str, Any], visited: set[str]
    ) -> tuple[bool, float | None, float | None]:
        if nxt["receiver"] == prev["receiver"]:
            return False, None, None
        if nxt["receiver"] in visited:
            return False, None, None
        delta_ns = (
            nxt["timestamp"].value - prev["timestamp"].value
        )
        if delta_ns < 0:
            return False, None, None
        if delta_ns > hop_window_ns:
            return False, None, None
        if prev["amount"] <= 0:
            return False, None, None
        ratio = nxt["amount"] / prev["amount"]
        if ratio < min_ratio or ratio > max_ratio:
            return False, None, None
        return True, delta_ns / _NS_PER_MINUTE, ratio

    def _dfs(
        prev_edge: dict[str, Any],
        path: list[dict[str, Any]],
        visited_nodes: set[str],
    ) -> None:
        if len(raw_paths) >= raw_limit:
            return
        current = prev_edge["receiver"]
        if current not in candidates:
            return
        extended = False
        for nxt in outgoing.get(current, []):
            ok, _gap, _ratio = _valid_transition(prev_edge, nxt, visited_nodes)
            if not ok:
                continue
            extended = True
            new_path = path + [nxt]
            new_visited = visited_nodes | {nxt["receiver"]}
            if (
                nxt["receiver"] in candidates
                and len(new_path) < max_edges
            ):
                _dfs(nxt, new_path, new_visited)
            elif len(new_path) >= 2:
                raw_paths.append(new_path)
        if not extended and len(path) >= 2:
            raw_paths.append(path)

    for first_edge in edges:
        if len(raw_paths) >= raw_limit:
            break
        if first_edge["receiver"] not in candidates:
            continue
        # Start at the edge entering the first intermediary from outside the
        # candidate set to avoid duplicate sub-chains.
        if first_edge["sender"] in candidates:
            continue
        _dfs(
            first_edge,
            [first_edge],
            {first_edge["sender"], first_edge["receiver"]},
        )

    if not raw_paths:
        return []

    # Deduplicate identical transaction sequences.
    seen_tx_sets: set[tuple[str, ...]] = set()
    unique_paths: list[list[dict[str, Any]]] = []
    for path in sorted(raw_paths, key=lambda p: -len(p)):
        key = tuple(edge["transaction_id"] for edge in path)
        if key in seen_tx_sets:
            continue
        seen_tx_sets.add(key)
        unique_paths.append(path)

    chain_records: list[dict[str, Any]] = []
    for path in unique_paths:
        account_sequence = [path[0]["sender"]] + [e["receiver"] for e in path]
        intermediary_accounts = account_sequence[1:-1]
        hops: list[dict[str, Any]] = []
        prev_ts = None
        prev_amount = None
        for idx, edge in enumerate(path):
            if prev_ts is None:
                gap_minutes = 0.0
                amount_ratio = None
            else:
                gap_minutes = (
                    edge["timestamp"].value - prev_ts.value
                ) / _NS_PER_MINUTE
                amount_ratio = edge["amount"] / prev_amount if prev_amount else None
            hops.append(
                {
                    "hop_number": idx + 1,
                    "transaction_id": edge["transaction_id"],
                    "sender_account": edge["sender"],
                    "receiver_account": edge["receiver"],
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

        tx_scores = [hop["transaction_risk_score"] for hop in hops]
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

        # Evidence-based chain reasons.
        reasons: list[str] = []
        for node in intermediary_accounts[:2]:
            node_index = account_sequence.index(node)
            incoming = path[node_index - 1]
            outgoing_edge = path[node_index]
            ratio = (
                outgoing_edge["amount"] / incoming["amount"]
                if incoming["amount"] > 0
                else 0.0
            )
            gap = (
                outgoing_edge["timestamp"].value - incoming["timestamp"].value
            ) / _NS_PER_MINUTE
            reasons.append(
                f"Intermediary {node} received {incoming['amount']:,.0f} KZT from "
                f"{incoming['sender']} and forwarded {outgoing_edge['amount']:,.0f} KZT "
                f"({ratio * 100:.0f}% of the received amount) to "
                f"{outgoing_edge['receiver']} within {gap:.0f} minutes "
                f"(transaction {incoming['transaction_id']} -> "
                f"{outgoing_edge['transaction_id']})."
            )

        max_rel_diff = 0.0
        for prev, nxt in zip(path, path[1:]):
            denom = max(prev["amount"], nxt["amount"])
            if denom > 0:
                max_rel_diff = max(max_rel_diff, abs(prev["amount"] - nxt["amount"]) / denom)
        if max_rel_diff <= cfg.layering_max_relative_diff:
            reasons.append(
                f"Transfer amounts were preserved across {len(path)} hops with a "
                f"maximum relative difference of {max_rel_diff * 100:.1f}%, "
                f"consistent with near-identical layering."
            )
        else:
            initial = path[0]["amount"]
            final = path[-1]["amount"]
            reasons.append(
                f"Funds moved through {len(path)} directed transfers from "
                f"{path[0]['sender']} to {path[-1]['receiver']} within "
                f"{float((path[-1]['timestamp'].value - path[0]['timestamp'].value) / _NS_PER_MINUTE):.0f} minutes "
                f"(initial {initial:,.0f} KZT, final {final:,.0f} KZT)."
            )

        fanin_intermediaries = [
            (node, int(account_info.get(node, {}).get("fan_in_24h_max", 0) or 0))
            for node in intermediary_accounts
            if int(account_info.get(node, {}).get("fan_in_24h_max", 0) or 0) >= 3
        ]
        if fanin_intermediaries:
            node, fanin = fanin_intermediaries[0]
            reasons.append(
                f"Intermediary {node} received transfers from up to {fanin} distinct "
                f"senders within a 24-hour window, indicating coordinated collection "
                f"before forwarding."
            )

        new_intermediaries = [
            node
            for node in intermediary_accounts
            if bool(account_info.get(node, {}).get("is_new_account", False))
        ]
        if new_intermediaries:
            ages = []
            for node in new_intermediaries[:2]:
                age = account_info.get(node, {}).get("sender_age_days_min")
                if age is not None and pd.notna(age):
                    ages.append(f"{node} ({float(age):.0f} days old)")
                else:
                    ages.append(str(node))
            reasons.append(
                "Newly opened intermediary account(s) in the chain: "
                + ", ".join(ages)
                + "; account age is supporting context only."
            )

        high_count = sum(1 for s in tx_scores if s >= 70)
        medium_count = sum(1 for s in tx_scores if 40 <= s < 70)
        reasons.append(
            f"{high_count} of {len(tx_scores)} transfers in the chain are high-risk "
            f"and {medium_count} are medium-risk (highest transaction score {max_tx}; "
            f"highest account score along the chain {max_acct})."
        )

        chain_records.append(
            {
                "account_sequence": account_sequence,
                "intermediary_accounts": intermediary_accounts,
                "transaction_ids": [e["transaction_id"] for e in path],
                "hops": hops,
                "start_time": _iso(path[0]["timestamp"]),
                "end_time": _iso(path[-1]["timestamp"]),
                "duration_minutes": round(
                    (path[-1]["timestamp"].value - path[0]["timestamp"].value)
                    / _NS_PER_MINUTE,
                    2,
                ),
                "initial_amount": round(path[0]["amount"], 2),
                "final_amount": round(path[-1]["amount"], 2),
                "retention_ratio": round(
                    path[-1]["amount"] / path[0]["amount"], 4
                )
                if path[0]["amount"] > 0
                else None,
                "max_transaction_risk": int(max_tx),
                "avg_transaction_risk": round(float(avg_tx), 2),
                "max_account_risk": int(max_acct),
                "chain_risk_score": int(chain_score),
                "max_relative_amount_difference": round(max_rel_diff, 4),
                "reasons": reasons,
                "explanation": " ".join(reasons),
            }
        )

    chain_records.sort(
        key=lambda c: (
            -c["chain_risk_score"],
            c["start_time"],
            tuple(c["transaction_ids"]),
        )
    )
    chain_records = chain_records[: int(cfg.chain_max_chains)]
    for idx, record in enumerate(chain_records, start=1):
        record["chain_id"] = f"CHAIN-{idx:03d}"
    # Reorder keys with chain_id first for readability.
    ordered = []
    for record in chain_records:
        ordered.append({"chain_id": record.pop("chain_id"), **record})
    return ordered


def chains_to_dataframe(chains: list[dict[str, Any]]) -> pd.DataFrame:
    if not chains:
        return pd.DataFrame(
            columns=[
                "chain_id",
                "chain_risk_score",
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
                "explanation",
            ]
        )
    rows = []
    for chain in chains:
        rows.append(
            {
                "chain_id": chain["chain_id"],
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
                "explanation": chain["explanation"],
            }
        )
    return pd.DataFrame(rows)
