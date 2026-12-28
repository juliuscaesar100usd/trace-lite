"""Unified pattern schema helpers shared by behavioral and temporal detectors.

Every detected pattern (linear, circular, aggregation, split, repeated-transfer,
coordinated-amount, takeover-burst) is represented with the same auditable
structure:

``pattern_id``, ``pattern_type``, ``accounts``, ``transaction_ids``,
``directed_relations``, ``timestamps``, ``amounts``, ``duration_minutes``,
``consistency``, ``strength``, ``roles``, ``evidence_family``, ``explanation``,
``limitations``, ``overlap`` and ``supporting_evidence``.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from core.constants import PATTERN_LIMITATIONS, PATTERN_TYPE_LABELS

_NS_PER_MINUTE = 60_000_000_000


def iso_time(ts: Any) -> str:
    return pd.Timestamp(ts).isoformat(sep=" ")


def relation_from_edge(edge: dict[str, Any]) -> dict[str, Any]:
    return {
        "sender_account": str(edge["sender_account"]),
        "receiver_account": str(edge["receiver_account"]),
        "transaction_id": str(edge["transaction_id"]),
        "amount": round(float(edge["amount"]), 2),
        "timestamp": iso_time(edge["timestamp"]),
    }


def build_pattern_record(
    pattern_id: str,
    pattern_type: str,
    accounts: list[str],
    edges: list[dict[str, Any]],
    roles: dict[str, list[str]],
    strength: float,
    explanation: str,
    supporting_evidence: dict[str, Any] | None = None,
    evidence_family: str | None = None,
    limitations: str | None = None,
) -> dict[str, Any]:
    """Construct a unified pattern record from participating directed edges."""

    ordered_edges = sorted(
        edges,
        key=lambda e: (
            pd.Timestamp(e["timestamp"]),
            str(e.get("transaction_id", "")),
            str(e.get("sender_account", "")),
            str(e.get("receiver_account", "")),
        ),
    )
    relations = [relation_from_edge(e) for e in ordered_edges]
    timestamps = [r["timestamp"] for r in relations]
    amounts = [float(r["amount"]) for r in relations]
    tx_ids = [str(e["transaction_id"]) for e in ordered_edges]

    start_ts = pd.Timestamp(ordered_edges[0]["timestamp"]) if ordered_edges else None
    end_ts = pd.Timestamp(ordered_edges[-1]["timestamp"]) if ordered_edges else None
    duration_minutes = (
        max(0.0, (end_ts.value - start_ts.value) / _NS_PER_MINUTE)
        if start_ts is not None and end_ts is not None
        else 0.0
    )

    max_rel_diff = 0.0
    if len(amounts) >= 2:
        max_diff_val = max(amounts)
        if max_diff_val > 0:
            max_rel_diff = max(
                abs(a - b) / max(a, b, 1e-9)
                for a, b in zip(amounts, amounts[1:])
            )
    amount_min = min(amounts) if amounts else 0.0
    amount_max = max(amounts) if amounts else 0.0
    total_amount = float(sum(amounts))
    retention_ratio = (
        float(amounts[-1] / amounts[0]) if amounts and amounts[0] > 0 else None
    )
    consistency = {
        "max_relative_difference_consecutive": round(float(max_rel_diff), 6),
        "amount_range_relative": round(
            float((amount_max - amount_min) / amount_max) if amount_max > 0 else 0.0,
            6,
        ),
        "min_amount": round(float(amount_min), 2),
        "max_amount": round(float(amount_max), 2),
        "total_amount": round(total_amount, 2),
        "retention_ratio": round(retention_ratio, 6) if retention_ratio is not None else None,
        "distinct_senders": len({r["sender_account"] for r in relations}),
        "distinct_receivers": len({r["receiver_account"] for r in relations}),
    }
    normalized_roles: dict[str, list[str]] = {}
    for acct, role_value in roles.items():
        if isinstance(role_value, str):
            normalized_roles[str(acct)] = [role_value]
        else:
            normalized_roles[str(acct)] = [str(r) for r in role_value]
    if evidence_family is None:
        evidence_family = (
            "temporal_network"
            if pattern_type in {"linear", "circular", "aggregation", "split"}
            else "behavioral_pattern"
        )
    return {
        "pattern_id": str(pattern_id),
        "pattern_type": str(pattern_type),
        "pattern_label": PATTERN_TYPE_LABELS.get(pattern_type, pattern_type),
        "accounts": [str(a) for a in accounts],
        "transaction_ids": tx_ids,
        "directed_relations": relations,
        "timestamps": timestamps,
        "amounts": amounts,
        "start_time": iso_time(start_ts) if start_ts is not None else "",
        "end_time": iso_time(end_ts) if end_ts is not None else "",
        "duration_minutes": round(float(duration_minutes), 2),
        "consistency": consistency,
        "strength": round(float(max(0.0, min(1.0, strength))), 4),
        "roles": normalized_roles,
        "evidence_family": evidence_family,
        "explanation": explanation,
        "limitations": limitations or PATTERN_LIMITATIONS.get(pattern_type, ""),
        "overlap": {"pattern_ids": [], "shared_transaction_ids": []},
        "supporting_evidence": supporting_evidence or {},
    }


def compute_pattern_overlaps(patterns: list[dict[str, Any]]) -> None:
    """Populate each pattern's overlap block with shared tx IDs/pattern IDs."""

    tx_to_patterns: dict[str, list[str]] = {}
    for p in patterns:
        for tx_id in p.get("transaction_ids", []):
            tx_to_patterns.setdefault(str(tx_id), []).append(str(p["pattern_id"]))
    for p in patterns:
        pid = str(p["pattern_id"])
        my_tx = {str(t) for t in p.get("transaction_ids", [])}
        other_ids: set[str] = set()
        shared_tx: set[str] = set()
        for tx_id in my_tx:
            for other in tx_to_patterns.get(tx_id, []):
                if other != pid:
                    other_ids.add(other)
                    shared_tx.add(tx_id)
        p["overlap"] = {
            "pattern_ids": sorted(other_ids),
            "shared_transaction_ids": sorted(shared_tx),
        }


def pattern_tx_index(patterns: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Map transaction_id -> list of pattern membership summaries."""

    index: dict[str, list[dict[str, Any]]] = {}
    for p in patterns:
        for tx_id in p.get("transaction_ids", []):
            index.setdefault(str(tx_id), []).append(
                {
                    "pattern_id": p["pattern_id"],
                    "pattern_type": p["pattern_type"],
                    "strength": float(p.get("strength", 0.0)),
                    "roles": p.get("roles", {}),
                }
            )
    return index


def pattern_account_index(patterns: list[dict[str, Any]]) -> dict[str, list[str]]:
    index: dict[str, list[str]] = {}
    for p in patterns:
        for acct in p.get("accounts", []):
            index.setdefault(str(acct), []).append(str(p["pattern_id"]))
    return index


def pattern_to_dataframe(patterns: list[dict[str, Any]]) -> pd.DataFrame:
    """Flat summary frame for tables/exports/UI."""

    columns = [
        "pattern_id",
        "pattern_type",
        "pattern_label",
        "strength",
        "rank",
        "pattern_risk_score",
        "accounts_count",
        "transaction_count",
        "start_time",
        "end_time",
        "duration_minutes",
        "total_amount",
        "accounts",
        "transaction_ids",
        "roles",
        "overlap_pattern_ids",
        "explanation",
        "limitations",
    ]
    if not patterns:
        return pd.DataFrame(columns=columns)
    rows = []
    for p in patterns:
        rows.append(
            {
                "pattern_id": p["pattern_id"],
                "pattern_type": p["pattern_type"],
                "pattern_label": p.get("pattern_label", p["pattern_type"]),
                "strength": float(p.get("strength", 0.0)),
                "rank": p.get("rank", 0),
                "pattern_risk_score": p.get("pattern_risk_score"),
                "accounts_count": len(p.get("accounts", [])),
                "transaction_count": len(p.get("transaction_ids", [])),
                "start_time": p.get("start_time", ""),
                "end_time": p.get("end_time", ""),
                "duration_minutes": float(p.get("duration_minutes", 0.0)),
                "total_amount": float(
                    p.get("consistency", {}).get("total_amount", 0.0)
                ),
                "accounts": ", ".join(p.get("accounts", [])),
                "transaction_ids": ", ".join(p.get("transaction_ids", [])),
                "roles": "; ".join(
                    f"{acct}: {'/'.join(roles)}"
                    for acct, roles in sorted(p.get("roles", {}).items())
                ),
                "overlap_pattern_ids": ", ".join(
                    p.get("overlap", {}).get("pattern_ids", [])
                ),
                "explanation": p.get("explanation", ""),
                "limitations": p.get("limitations", ""),
            }
        )
    return pd.DataFrame(rows, columns=columns)
