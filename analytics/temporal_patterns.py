"""Temporal network pattern layer (Milestone 2A Stage 3).

Detects four network pattern types on top of base transaction/account features
and bounded FIFO monetary matching:

* **linear** flows: chronologically ordered intermediary paths with plausible
  amount continuation and strict time ordering (identical timestamps are not
  treated as proven sequential forwarding).
* **circular** flows: timed, amount-consistent directed cycles (simple cycles,
  bounded length) returning to the origin.
* **aggregation** flows: many distinct senders' recent inflows matched (via
  FIFO allocation) to consolidated outgoing transfer(s).
* **split** flows: a matched inflow split across multiple outgoing recipients.

All patterns use the unified schema from :mod:`analytics.pattern_schema`.
Patterns are detected using base evidence only (no final risk scores), so the
temporal layer can feed the final evidence aggregation and scoring stages.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from analytics.monetary_matching import MonetaryMatchingResult
from analytics.pattern_schema import build_pattern_record
from core.config import AnalysisConfig, DEFAULT_CONFIG
from core.constants import PATTERN_LIMITATIONS

_NS_PER_MINUTE = 60_000_000_000


@dataclass
class TemporalPatternResult:
    patterns: list[dict[str, Any]]
    linear_flows: list[dict[str, Any]]
    circular_flows: list[dict[str, Any]]
    aggregation_flows: list[dict[str, Any]]
    split_flows: list[dict[str, Any]]


def _speed_factor(delay_minutes: float, window_hours: float) -> float:
    if not np.isfinite(delay_minutes):
        return 0.5
    if delay_minutes <= 30:
        return 1.0
    if delay_minutes <= 120:
        return 0.85
    if delay_minutes <= 360:
        return 0.75
    if delay_minutes <= window_hours * 60:
        return 0.55
    return 0.4


def _fmt_kzt(value: Any) -> str:
    return f"{float(value):,.0f} KZT"


def _edge_dicts(transactions: pd.DataFrame) -> list[dict[str, Any]]:
    tx = transactions.reset_index(drop=True)
    ts = pd.to_datetime(tx["timestamp"])
    edges: list[dict[str, Any]] = []
    for i in range(len(tx)):
        sender = str(tx.loc[i, "sender_account"])
        receiver = str(tx.loc[i, "receiver_account"])
        if sender == receiver:
            continue
        edges.append(
            {
                "sender_account": sender,
                "receiver_account": receiver,
                "transaction_id": str(tx.loc[i, "transaction_id"]),
                "amount": float(tx.loc[i, "amount"]),
                "timestamp": tx.loc[i, "timestamp"],
                "timestamp_ns": int(pd.Timestamp(tx.loc[i, "timestamp"]).value),
                "channel": str(tx.loc[i, "channel"]) if "channel" in tx.columns else "",
                "city": str(tx.loc[i, "city"]) if "city" in tx.columns else "",
                "pos": i,
            }
        )
    edges.sort(
        key=lambda e: (
            e["timestamp_ns"],
            e["transaction_id"],
            e["sender_account"],
            e["receiver_account"],
        )
    )
    return edges


# ----------------------------------------------------------------------
# Linear flows
# ----------------------------------------------------------------------
def _detect_linear_flows(
    transactions: pd.DataFrame,
    accounts: pd.DataFrame,
    config: AnalysisConfig,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    edges = _edge_dicts(transactions)
    if not edges or accounts is None or len(accounts) == 0:
        return [], []
    info = {str(r["account"]): r for r in accounts.to_dict("records")}
    candidates = {
        acct
        for acct, r in info.items()
        if bool(r.get("potential_intermediary", False))
        and int(r.get("incoming_count", 0) or 0) >= 1
        and int(r.get("outgoing_count", 0) or 0) >= 1
    }
    if not candidates:
        return [], []
    outgoing: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for e in edges:
        outgoing[e["sender_account"]].append(e)

    hop_window_ns = int(config.chain_hop_window_hours * 60 * _NS_PER_MINUTE)
    min_ratio = float(config.chain_min_amount_ratio)
    max_ratio = float(config.chain_max_amount_ratio)
    max_edges = int(config.chain_max_edges)
    raw_paths: list[list[dict[str, Any]]] = []
    raw_limit = 5000

    def _valid_transition(
        prev: dict[str, Any], nxt: dict[str, Any], visited: set[str]
    ) -> tuple[bool, float | None]:
        if nxt["receiver_account"] == prev["receiver_account"]:
            return False, None
        if nxt["receiver_account"] in visited:
            return False, None
        delta_ns = int(nxt["timestamp_ns"] - prev["timestamp_ns"])
        # Strict ordering: identical timestamps are simultaneous, not proven
        # sequential forwarding.
        if delta_ns <= 0 or delta_ns > hop_window_ns:
            return False, None
        if prev["amount"] <= 0:
            return False, None
        ratio = nxt["amount"] / prev["amount"]
        if ratio < min_ratio or ratio > max_ratio:
            return False, None
        return True, delta_ns / _NS_PER_MINUTE

    def _dfs(
        prev_edge: dict[str, Any],
        path: list[dict[str, Any]],
        visited_nodes: set[str],
    ) -> None:
        if len(raw_paths) >= raw_limit:
            return
        current = prev_edge["receiver_account"]
        if current not in candidates:
            return
        extended = False
        for nxt in outgoing.get(current, []):
            ok, _gap = _valid_transition(prev_edge, nxt, visited_nodes)
            if not ok:
                continue
            extended = True
            new_path = path + [nxt]
            new_visited = visited_nodes | {nxt["receiver_account"]}
            if nxt["receiver_account"] in candidates and len(new_path) < max_edges:
                _dfs(nxt, new_path, new_visited)
            elif len(new_path) >= 2:
                raw_paths.append(new_path)
        if not extended and len(path) >= 2:
            raw_paths.append(path)

    for first_edge in edges:
        if len(raw_paths) >= raw_limit:
            break
        if first_edge["receiver_account"] not in candidates:
            continue
        if first_edge["sender_account"] in candidates:
            continue
        _dfs(
            first_edge,
            [first_edge],
            {first_edge["sender_account"], first_edge["receiver_account"]},
        )

    if not raw_paths:
        return [], []

    seen: set[tuple[str, ...]] = set()
    unique_paths: list[list[dict[str, Any]]] = []
    for path in sorted(
        raw_paths,
        key=lambda p: (
            -len(p),
            p[0]["timestamp_ns"],
            tuple(e["transaction_id"] for e in p),
        ),
    ):
        key = tuple(e["transaction_id"] for e in path)
        if key in seen:
            continue
        seen.add(key)
        unique_paths.append(path)

    unique_paths = unique_paths[: int(config.chain_max_chains)]
    raw_linear: list[dict[str, Any]] = []
    for path in unique_paths:
        accounts_seq = [path[0]["sender_account"]] + [
            e["receiver_account"] for e in path
        ]
        intermediaries = accounts_seq[1:-1]
        edges_clean = [
            {k: v for k, v in e.items() if k != "pos"} for e in path
        ]
        max_rel_diff = 0.0
        for prev, nxt in zip(path, path[1:]):
            denom = max(prev["amount"], nxt["amount"])
            if denom > 0:
                max_rel_diff = max(
                    max_rel_diff,
                    abs(prev["amount"] - nxt["amount"]) / denom,
                )
        duration_minutes = (
            path[-1]["timestamp_ns"] - path[0]["timestamp_ns"]
        ) / _NS_PER_MINUTE
        hop_minutes = [
            (b["timestamp_ns"] - a["timestamp_ns"]) / _NS_PER_MINUTE
            for a, b in zip(path, path[1:])
        ]
        avg_hop = float(np.mean(hop_minutes)) if hop_minutes else 0.0
        max_hop = float(max(hop_minutes)) if hop_minutes else 0.0
        preservation = 1.0 - min(
            1.0, max_rel_diff / max(0.05, float(config.layering_max_relative_diff))
        )
        speed = _speed_factor(avg_hop, float(config.chain_hop_window_hours))
        strength = min(
            1.0,
            0.35
            + 0.25 * preservation
            + 0.20 * speed
            + 0.20 * min(1.0, len(intermediaries) / 2.0),
        )
        roles: dict[str, list[str]] = {}
        roles[accounts_seq[0]] = ["source"]
        for acct in intermediaries:
            roles[acct] = ["intermediary"]
        roles[accounts_seq[-1]] = ["destination"]
        retention = (
            path[-1]["amount"] / path[0]["amount"] if path[0]["amount"] > 0 else None
        )
        explanation = (
            f"Linear flow across {len(path)} transfers from {accounts_seq[0]} to "
            f"{accounts_seq[-1]} via {len(intermediaries)} intermediary account(s) "
            f"({', '.join(intermediaries)}) within {duration_minutes:.0f} minutes; "
            f"amounts moved from {_fmt_kzt(path[0]['amount'])} to "
            f"{_fmt_kzt(path[-1]['amount'])} "
            f"(retention {retention * 100:.0f}% where applicable; maximum relative "
            f"difference between consecutive hops {max_rel_diff * 100:.1f}%). "
            f"Timing and amounts are consistent with possible layering/pass-through, "
            f"not proof of fund provenance or illicit intent."
        )
        raw_linear.append(
            {
                "accounts": accounts_seq,
                "edges": edges_clean,
                "path": path,
                "roles": roles,
                "strength": float(strength),
                "explanation": explanation,
                "supporting_evidence": {
                    "hop_count": len(path),
                    "intermediary_accounts": intermediaries,
                    "max_relative_difference": round(max_rel_diff, 6),
                    "retention_ratio": round(retention, 6) if retention is not None else None,
                    "duration_minutes": round(duration_minutes, 2),
                    "avg_hop_minutes": round(avg_hop, 2),
                    "max_hop_minutes": round(max_hop, 2),
                    "hop_window_hours": float(config.chain_hop_window_hours),
                    "min_amount_ratio": min_ratio,
                    "max_amount_ratio": max_ratio,
                },
            }
        )

    raw_linear.sort(
        key=lambda c: (
            pd.Timestamp(c["edges"][0]["timestamp"]),
            tuple(c["accounts"]),
            tuple(e["transaction_id"] for e in c["edges"]),
        )
    )
    records: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_linear, start=1):
        pid = f"PAT-LIN-{idx:03d}"
        record = build_pattern_record(
            pattern_id=pid,
            pattern_type="linear",
            accounts=item["accounts"],
            edges=item["edges"],
            roles=item["roles"],
            strength=item["strength"],
            explanation=item["explanation"],
            supporting_evidence=item["supporting_evidence"],
            limitations=PATTERN_LIMITATIONS["linear"],
        )
        records.append(record)
        item["pattern"] = record
    return records, raw_linear


# ----------------------------------------------------------------------
# Circular flows
# ----------------------------------------------------------------------
def _detect_circular_flows(
    transactions: pd.DataFrame, config: AnalysisConfig
) -> list[dict[str, Any]]:
    edges = _edge_dicts(transactions)
    if not edges:
        return []
    outgoing: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for e in edges:
        outgoing[e["sender_account"]].append(e)

    min_len = max(3, int(config.cycle_min_length))
    max_len = max(min_len, int(config.cycle_max_length))
    hop_window_ns = int(config.cycle_max_hop_hours * 60 * _NS_PER_MINUTE)
    max_duration_ns = int(config.cycle_max_duration_hours * 60 * _NS_PER_MINUTE)
    min_ratio = float(config.cycle_min_amount_ratio)
    max_ratio = float(config.cycle_max_amount_ratio)

    found: dict[tuple[str, ...], list[dict[str, Any]]] = {}

    def _dfs(
        start_edge: dict[str, Any],
        path: list[dict[str, Any]],
        visited: set[str],
    ) -> None:
        if len(found) >= int(config.cycle_max_cycles) * 3:
            return
        prev = path[-1]
        current = prev["receiver_account"]
        if current == start_edge["sender_account"]:
            if len(path) >= min_len:
                duration = path[-1]["timestamp_ns"] - start_edge["timestamp_ns"]
                if 0 < duration <= max_duration_ns:
                    ratios_ok = True
                    for a, b in zip(path, path[1:]):
                        if a["amount"] <= 0:
                            ratios_ok = False
                            break
                        r = b["amount"] / a["amount"]
                        if r < min_ratio or r > max_ratio:
                            ratios_ok = False
                            break
                    if ratios_ok:
                        close_ratio = path[0]["amount"] / path[-1]["amount"]
                        if min_ratio <= close_ratio <= max_ratio:
                            # Canonical rotation: chronological sequence starts
                            # at its earliest edge; key by sorted tx ids.
                            key = tuple(sorted(e["transaction_id"] for e in path))
                            if key not in found:
                                found[key] = list(path)
            return
        if len(path) >= max_len:
            return
        for nxt in outgoing.get(current, []):
            delta = int(nxt["timestamp_ns"] - prev["timestamp_ns"])
            if delta <= 0 or delta > hop_window_ns:
                continue
            if nxt["amount"] <= 0 or prev["amount"] <= 0:
                continue
            ratio = nxt["amount"] / prev["amount"]
            if ratio < min_ratio or ratio > max_ratio:
                continue
            total_delta = int(nxt["timestamp_ns"] - start_edge["timestamp_ns"])
            if total_delta > max_duration_ns:
                continue
            if nxt["receiver_account"] == start_edge["sender_account"]:
                if len(path) + 1 >= min_len:
                    _dfs(start_edge, path + [nxt], visited | {nxt["receiver_account"]})
                continue
            if nxt["receiver_account"] in visited:
                continue
            _dfs(
                start_edge,
                path + [nxt],
                visited | {nxt["receiver_account"]},
            )

    for start_edge in edges:
        _dfs(
            start_edge,
            [start_edge],
            {start_edge["sender_account"], start_edge["receiver_account"]},
        )
        if len(found) >= int(config.cycle_max_cycles) * 3:
            break

    raw_cycles: list[dict[str, Any]] = []
    for path in found.values():
        accounts_seq = [path[0]["sender_account"]] + [
            e["receiver_account"] for e in path[:-1]
        ]
        edges_clean = [
            {k: v for k, v in e.items() if k != "pos"} for e in path
        ]
        max_rel_diff = 0.0
        ratios = []
        for a, b in zip(path, path[1:]):
            denom = max(a["amount"], b["amount"])
            if denom > 0:
                max_rel_diff = max(
                    max_rel_diff, abs(a["amount"] - b["amount"]) / denom
                )
            ratios.append(b["amount"] / a["amount"])
        close_ratio = path[0]["amount"] / path[-1]["amount"]
        ratios.append(close_ratio)
        duration = (
            path[-1]["timestamp_ns"] - path[0]["timestamp_ns"]
        ) / _NS_PER_MINUTE
        hop_minutes = [
            (b["timestamp_ns"] - a["timestamp_ns"]) / _NS_PER_MINUTE
            for a, b in zip(path, path[1:])
        ]
        max_hop = max(hop_minutes) if hop_minutes else 0.0
        retention = (
            path[-1]["amount"] / path[0]["amount"] if path[0]["amount"] > 0 else None
        )
        preservation = 1.0 - min(1.0, max_rel_diff / 0.10)
        loop_closeness = 1.0 - min(1.0, abs(close_ratio - 1.0) / 0.5)
        speed = _speed_factor(max_hop, float(config.cycle_max_hop_hours))
        strength = min(
            1.0,
            0.30
            + 0.30 * preservation
            + 0.15 * loop_closeness
            + 0.15 * speed
            + 0.10 * min(1.0, len(path) / 4.0),
        )
        roles = {acct: ["circular"] for acct in accounts_seq}
        explanation = (
            f"Circular flow {accounts_seq[0]} → {' → '.join(accounts_seq[1:])} → "
            f"{accounts_seq[0]} across {len(path)} transfers "
            f"({', '.join(e['transaction_id'] for e in path)}) within "
            f"{duration:.0f} minutes; amounts moved from "
            f"{_fmt_kzt(path[0]['amount'])} back to "
            f"{_fmt_kzt(path[-1]['amount'])} (retention "
            f"{(retention or 0.0) * 100:.1f}%, maximum relative difference between "
            f"consecutive hops {max_rel_diff * 100:.1f}%). Round-trip timing and "
            f"amount consistency is consistent with possible circular movement / "
            f"layering; it is not proof of illicit intent."
        )
        raw_cycles.append(
            {
                "accounts": accounts_seq,
                "edges": edges_clean,
                "roles": roles,
                "strength": float(strength),
                "explanation": explanation,
                "supporting_evidence": {
                    "hop_count": len(path),
                    "duration_minutes": round(duration, 2),
                    "max_hop_minutes": round(max_hop, 2),
                    "max_relative_difference": round(max_rel_diff, 6),
                    "retention_ratio": round(retention, 6) if retention is not None else None,
                    "loop_close_amount_ratio": round(close_ratio, 6),
                    "hop_amount_ratios": [round(r, 6) for r in ratios],
                    "cycle_min_length": min_len,
                    "cycle_max_length": max_len,
                    "cycle_max_hop_hours": float(config.cycle_max_hop_hours),
                    "cycle_max_duration_hours": float(config.cycle_max_duration_hours),
                    "amount_ratio_bounds": [min_ratio, max_ratio],
                },
            }
        )

    raw_cycles.sort(
        key=lambda c: (
            pd.Timestamp(c["edges"][0]["timestamp"]),
            tuple(c["accounts"]),
            tuple(e["transaction_id"] for e in c["edges"]),
        )
    )
    raw_cycles = raw_cycles[: int(config.cycle_max_cycles)]
    records: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_cycles, start=1):
        pattern_id = f"PAT-CIR-{idx:03d}"
        records.append(
            build_pattern_record(
                pattern_id=pattern_id,
                pattern_type="circular",
                accounts=item["accounts"],
                edges=item["edges"],
                roles=item["roles"],
                strength=item["strength"],
                explanation=item["explanation"],
                supporting_evidence=item["supporting_evidence"],
                limitations=PATTERN_LIMITATIONS["circular"],
            )
        )
    return records


# ----------------------------------------------------------------------
# Aggregation flows (fan-in -> consolidated outflow via FIFO matching)
# ----------------------------------------------------------------------
def _collect_account_matches(
    matching: MonetaryMatchingResult, account: str
) -> dict[str, list[Any]]:
    by_out: dict[str, list[Any]] = defaultdict(list)
    for tx_matches in matching.outgoing_matches.values():
        for m in tx_matches:
            if m.account == account:
                by_out[m.outgoing_tx_id].append(m)
    return by_out


def _detect_aggregation_flows(
    transactions: pd.DataFrame,
    accounts: pd.DataFrame,
    matching: MonetaryMatchingResult,
    config: AnalysisConfig,
) -> list[dict[str, Any]]:
    if len(transactions) == 0:
        return []
    tx_by_id = {
        str(r["transaction_id"]): r for r in transactions.to_dict("records")
    }
    info = {str(r["account"]): r for r in accounts.to_dict("records")}
    min_senders = int(config.aggregation_min_senders)
    min_ratio = float(config.aggregation_min_forwarded_ratio)
    pass_min = 0.5
    window_hours = float(config.fast_forward_window_hours)
    raw: list[dict[str, Any]] = []

    for account in sorted(info.keys()):
        row = info[account]
        if int(row.get("incoming_count", 0) or 0) < min_senders:
            continue
        if int(row.get("outgoing_count", 0) or 0) < 1:
            continue
        pass_through = float(row.get("pass_through_ratio", 0.0) or 0.0)
        fwd_vol = float(row.get("forwarded_volume_ratio", 0.0) or 0.0)
        total_received = float(row.get("total_received", 0.0) or 0.0)
        if pass_through < pass_min or fwd_vol < min_ratio or total_received <= 0:
            continue
        by_out = _collect_account_matches(matching, account)
        if not by_out:
            continue
        groups: list[list[Any]] = []
        # Per-outflow aggregation episodes: each outgoing transfer must be
        # matched (FIFO) to recent inflows from >= min_senders distinct senders.
        for out_id, matches in sorted(by_out.items()):
            distinct = len({m.incoming_sender for m in matches})
            if distinct >= min_senders:
                groups.append(list(matches))
        seen_out_sets: set[tuple[str, ...]] = set()
        for matches in groups:
            out_ids = sorted({m.outgoing_tx_id for m in matches})
            key = tuple(out_ids)
            if key in seen_out_sets:
                continue
            seen_out_sets.add(key)
            distinct_senders = sorted({m.incoming_sender for m in matches})
            matched_inflow_sum = float(sum(m.matched_amount for m in matches))
            out_amounts = [
                float(tx_by_id[oid]["amount"]) if oid in tx_by_id else 0.0
                for oid in out_ids
            ]
            outflow_total = float(sum(out_amounts))
            if outflow_total <= 0:
                continue
            outflow_coverage = matched_inflow_sum / outflow_total
            if outflow_coverage < min_ratio:
                continue
            inflow_tx_ids = sorted({m.incoming_tx_id for m in matches})
            matched_to_received = matched_inflow_sum / total_received
            coverage = min(1.0, matched_inflow_sum / outflow_total)
            sender_component = min(1.0, len(distinct_senders) / 8.0)
            latest_inflow_ns = max(int(m.incoming_time.value) for m in matches)
            earliest_out_ns = min(pd.Timestamp(tx_by_id[oid]["timestamp"]).value for oid in out_ids if oid in tx_by_id)
            delay_minutes = max(0.0, (earliest_out_ns - latest_inflow_ns) / _NS_PER_MINUTE)
            speed = _speed_factor(delay_minutes, window_hours)
            strength = min(
                1.0,
                0.40
                + 0.20 * sender_component
                + 0.20 * coverage
                + 0.20 * speed,
            )
            inflow_edges = []
            for tid in inflow_tx_ids:
                r = tx_by_id[tid]
                inflow_edges.append(
                    {
                        "sender_account": str(r["sender_account"]),
                        "receiver_account": str(r["receiver_account"]),
                        "transaction_id": tid,
                        "amount": float(r["amount"]),
                        "timestamp": r["timestamp"],
                    }
                )
            outflow_edges = []
            for oid in out_ids:
                r = tx_by_id[oid]
                outflow_edges.append(
                    {
                        "sender_account": str(r["sender_account"]),
                        "receiver_account": str(r["receiver_account"]),
                        "transaction_id": oid,
                        "amount": float(r["amount"]),
                        "timestamp": r["timestamp"],
                    }
                )
            all_edges = inflow_edges + outflow_edges
            receiver_accounts = []
            for e in outflow_edges:
                if e["receiver_account"] not in receiver_accounts:
                    receiver_accounts.append(e["receiver_account"])
            accounts_list = distinct_senders + [account] + receiver_accounts
            roles: dict[str, list[str]] = {s: ["source"] for s in distinct_senders}
            roles[account] = ["collection"]
            for rec in receiver_accounts:
                roles[rec] = ["destination"]
            out_ids_text = ", ".join(out_ids)
            explanation = (
                f"Aggregation hub {account}: {len(distinct_senders)} distinct senders "
                f"transferred recent inflows totaling {_fmt_kzt(matched_inflow_sum)} "
                f"matched amount (account total received {_fmt_kzt(total_received)}) "
                f"and the hub forwarded to {', '.join(receiver_accounts)} via "
                f"transaction(s) {out_ids_text} totaling {_fmt_kzt(outflow_total)}; "
                f"matched inflow covers {coverage * 100:.0f}% of the outflow and the "
                f"latest matched inflow preceded the outflow by {delay_minutes:.0f} "
                f"minutes. This is an allocation hypothesis consistent with possible "
                f"collection/consolidation, not proof of fund origin."
            )
            raw.append(
                {
                    "accounts": accounts_list,
                    "edges": all_edges,
                    "roles": roles,
                    "strength": float(strength),
                    "explanation": explanation,
                    "supporting_evidence": {
                        "hub_account": account,
                        "distinct_matched_senders": len(distinct_senders),
                        "threshold_min_senders": min_senders,
                        "inflow_transaction_ids": inflow_tx_ids,
                        "outflow_transaction_ids": out_ids,
                        "matched_inflow_amount": round(matched_inflow_sum, 2),
                        "matched_inflow_to_received_ratio": round(matched_to_received, 4),
                        "outflow_total_amount": round(outflow_total, 2),
                        "matched_inflow_to_outflow_ratio": round(outflow_coverage, 4),
                        "pass_through_ratio": round(pass_through, 4),
                        "forwarded_volume_ratio": round(fwd_vol, 4),
                        "latest_inflow_to_outflow_delay_minutes": round(delay_minutes, 2),
                        "matching_window_hours": window_hours,
                        "matched_flows": [
                            {
                                "incoming_tx_id": m.incoming_tx_id,
                                "outgoing_tx_id": m.outgoing_tx_id,
                                "incoming_sender": m.incoming_sender,
                                "outgoing_receiver": m.outgoing_receiver,
                                "matched_amount": round(m.matched_amount, 2),
                                "delay_minutes": round(m.delay_minutes, 2),
                            }
                            for m in sorted(
                                matches,
                                key=lambda x: (x.incoming_time, x.outgoing_time, x.incoming_tx_id, x.outgoing_tx_id),
                            )
                        ],
                    },
                    "start_ts": min(int(m.incoming_time.value) for m in matches),
                }
            )

    raw.sort(
        key=lambda c: (
            int(c["start_ts"]),
            tuple(c["accounts"]),
            tuple(e["transaction_id"] for e in c["edges"]),
        )
    )
    records: list[dict[str, Any]] = []
    for idx, item in enumerate(raw[:100], start=1):
        pid = f"PAT-AGG-{idx:03d}"
        records.append(
            build_pattern_record(
                pattern_id=pid,
                pattern_type="aggregation",
                accounts=item["accounts"],
                edges=item["edges"],
                roles=item["roles"],
                strength=item["strength"],
                explanation=item["explanation"],
                supporting_evidence=item["supporting_evidence"],
                limitations=PATTERN_LIMITATIONS["aggregation"],
            )
        )
    return records


# ----------------------------------------------------------------------
# Split flows (matched inflow -> multiple outgoing recipients)
# ----------------------------------------------------------------------
def _detect_split_flows(
    transactions: pd.DataFrame,
    matching: MonetaryMatchingResult,
    config: AnalysisConfig,
) -> list[dict[str, Any]]:
    if len(transactions) == 0:
        return []
    tx_by_id = {
        str(r["transaction_id"]): r for r in transactions.to_dict("records")
    }
    min_recipients = int(config.split_min_recipients)
    min_ratio = float(config.split_min_forwarded_ratio)
    max_ratio = float(config.split_max_forwarded_ratio)
    window_hours = float(config.fast_forward_window_hours)
    raw: list[dict[str, Any]] = []

    for in_tx_id, matches_all in sorted(matching.incoming_matches.items()):
        if not matches_all or in_tx_id not in tx_by_id:
            continue
        hub = matches_all[0].account
        matches = [m for m in matches_all if m.account == hub]
        if not matches:
            continue
        by_out: dict[str, list[Any]] = defaultdict(list)
        for m in matches:
            by_out[m.outgoing_tx_id].append(m)
        out_ids = sorted(by_out.keys())
        recipients = []
        for oid in out_ids:
            if oid in tx_by_id:
                rec = str(tx_by_id[oid]["receiver_account"])
                if rec not in recipients:
                    recipients.append(rec)
        if len(recipients) < min_recipients:
            continue
        matched_total = float(sum(m.matched_amount for m in matches))
        incoming_row = tx_by_id[in_tx_id]
        incoming_amount = float(incoming_row["amount"])
        if incoming_amount <= 0:
            continue
        forward_ratio = matched_total / incoming_amount
        if forward_ratio < min_ratio:
            continue
        if forward_ratio > max_ratio + 1e-9:
            continue
        outflow_total = float(
            sum(float(tx_by_id[oid]["amount"]) for oid in out_ids if oid in tx_by_id)
        )
        out_times_ns = [
            int(pd.Timestamp(tx_by_id[oid]["timestamp"]).value)
            for oid in out_ids
            if oid in tx_by_id
        ]
        if not out_times_ns:
            continue
        in_time_ns = int(pd.Timestamp(incoming_row["timestamp"]).value)
        duration_minutes = max(0.0, (max(out_times_ns) - in_time_ns) / _NS_PER_MINUTE)
        first_out_delay = max(0.0, (min(out_times_ns) - in_time_ns) / _NS_PER_MINUTE)
        speed = _speed_factor(first_out_delay, window_hours)
        strength = min(
            1.0,
            0.40
            + 0.25 * min(1.0, forward_ratio)
            + 0.20 * min(1.0, len(recipients) / 3.0)
            + 0.15 * speed,
        )
        edges = [
            {
                "sender_account": str(incoming_row["sender_account"]),
                "receiver_account": str(incoming_row["receiver_account"]),
                "transaction_id": in_tx_id,
                "amount": incoming_amount,
                "timestamp": incoming_row["timestamp"],
            }
        ]
        for oid in out_ids:
            r = tx_by_id[oid]
            edges.append(
                {
                    "sender_account": str(r["sender_account"]),
                    "receiver_account": str(r["receiver_account"]),
                    "transaction_id": oid,
                    "amount": float(r["amount"]),
                    "timestamp": r["timestamp"],
                }
            )
        source_account = str(incoming_row["sender_account"])
        accounts_list = [source_account, hub] + recipients
        roles = {source_account: ["source"], hub: ["distribution"]}
        for rec in recipients:
            roles[rec] = ["destination"]
        explanation = (
            f"Split-flow: {hub} received {_fmt_kzt(incoming_amount)} from "
            f"{source_account} (transaction {in_tx_id}) and FIFO-matched "
            f"{_fmt_kzt(matched_total)} ({forward_ratio * 100:.0f}%) across "
            f"{len(out_ids)} outgoing transfer(s) to {len(recipients)} recipient(s) "
            f"({', '.join(recipients)}) within {duration_minutes:.0f} minutes "
            f"(outflows totaling {_fmt_kzt(outflow_total)}). This allocation "
            f"hypothesis is consistent with possible split-flow distribution, not "
            f"proof of fund flow or illicit intent."
        )
        raw.append(
            {
                "accounts": accounts_list,
                "edges": edges,
                "roles": roles,
                "strength": float(strength),
                "explanation": explanation,
                "supporting_evidence": {
                    "hub_account": hub,
                    "incoming_transaction_id": in_tx_id,
                    "incoming_sender": source_account,
                    "incoming_amount": round(incoming_amount, 2),
                    "outflow_transaction_ids": out_ids,
                    "outflow_recipients": recipients,
                    "distinct_recipients": len(recipients),
                    "threshold_min_recipients": min_recipients,
                    "matched_outflow_amount": round(matched_total, 2),
                    "outflow_total_amount": round(outflow_total, 2),
                    "forwarded_ratio": round(forward_ratio, 4),
                    "min_forwarded_ratio": min_ratio,
                    "max_forwarded_ratio": max_ratio,
                    "duration_minutes": round(duration_minutes, 2),
                    "first_outflow_delay_minutes": round(first_out_delay, 2),
                    "matching_window_hours": window_hours,
                    "matched_flows": [
                        {
                            "incoming_tx_id": m.incoming_tx_id,
                            "outgoing_tx_id": m.outgoing_tx_id,
                            "outgoing_receiver": m.outgoing_receiver,
                            "matched_amount": round(m.matched_amount, 2),
                            "delay_minutes": round(m.delay_minutes, 2),
                        }
                        for m in sorted(
                            matches,
                            key=lambda x: (x.outgoing_time, x.outgoing_tx_id),
                        )
                    ],
                },
                "start_ts": int(in_time_ns),
            }
        )

    # Deduplicate identical transaction sets (keep strongest).
    dedup: dict[tuple[str, ...], dict[str, Any]] = {}
    for item in raw:
        key = tuple(sorted(e["transaction_id"] for e in item["edges"]))
        if key not in dedup or item["strength"] > dedup[key]["strength"]:
            dedup[key] = item
    items = sorted(
        dedup.values(),
        key=lambda c: (
            int(c["start_ts"]),
            tuple(c["accounts"]),
            tuple(e["transaction_id"] for e in c["edges"]),
        ),
    )
    records: list[dict[str, Any]] = []
    for idx, item in enumerate(items[:100], start=1):
        pid = f"PAT-SPL-{idx:03d}"
        records.append(
            build_pattern_record(
                pattern_id=pid,
                pattern_type="split",
                accounts=item["accounts"],
                edges=item["edges"],
                roles=item["roles"],
                strength=item["strength"],
                explanation=item["explanation"],
                supporting_evidence=item["supporting_evidence"],
                limitations=PATTERN_LIMITATIONS["split"],
            )
        )
    return records


def detect_temporal_patterns(
    transactions: pd.DataFrame,
    transaction_features: pd.DataFrame,
    accounts: pd.DataFrame,
    matching: MonetaryMatchingResult,
    config: AnalysisConfig | None = None,
) -> TemporalPatternResult:
    """Detect all temporal network pattern types before scoring."""

    cfg = config or DEFAULT_CONFIG
    _ = transaction_features
    linear_records, _raw_linear = _detect_linear_flows(transactions, accounts, cfg)
    circular_records = _detect_circular_flows(transactions, cfg)
    aggregation_records = _detect_aggregation_flows(
        transactions, accounts, matching, cfg
    )
    split_records = _detect_split_flows(transactions, matching, cfg)
    patterns = linear_records + circular_records + aggregation_records + split_records
    patterns.sort(key=lambda p: (p["start_time"], p["pattern_id"]))
    return TemporalPatternResult(
        patterns=patterns,
        linear_flows=linear_records,
        circular_flows=circular_records,
        aggregation_flows=aggregation_records,
        split_flows=split_records,
    )
