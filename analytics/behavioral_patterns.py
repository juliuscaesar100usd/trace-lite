"""Configurable behavioral pattern detection (Milestone 2A Stage 2).

Detectors
---------
1. Repeated near-identical transfers to the same recipient (with round-amount
   structuring flag).
2. Coordinated multi-sender near-identical amounts into a receiver.
3. Account-takeover-like nighttime rapid outgoing burst to new recipients.

All detectors are deterministic, row-order invariant and evidence-based.
They operate on the chronologically normalised transaction frame and emit
unified pattern records plus per-transaction/per-account evidence columns.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from analytics.pattern_schema import build_pattern_record
from core.config import AnalysisConfig, DEFAULT_CONFIG
from core.constants import PATTERN_LIMITATIONS

_NS_PER_MINUTE = 60_000_000_000
_NS_PER_HOUR = 60 * _NS_PER_MINUTE
_NS_PER_DAY = 24 * _NS_PER_HOUR


@dataclass
class BehavioralPatternResult:
    transactions: pd.DataFrame
    accounts: pd.DataFrame
    patterns: list[dict[str, Any]]


def _near_round(amount: float, step: float, tolerance: float) -> bool:
    if step <= 0 or not np.isfinite(amount) or amount <= 0:
        return False
    nearest = max(1.0, float(round(amount / step))) * step
    if nearest <= 0:
        return False
    return abs(float(amount) - nearest) / nearest <= tolerance


def _fmt_kzt(value: Any) -> str:
    return f"{float(value):,.0f} KZT"


def _detect_repeated_transfers(
    tx: pd.DataFrame, config: AnalysisConfig
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]], dict[str, list[dict[str, Any]]], dict[str, dict[str, Any]]]:
    tx_metrics: dict[str, dict[str, Any]] = {}
    account_events: dict[str, list[dict[str, Any]]] = defaultdict(list)
    patterns: list[dict[str, Any]] = []
    account_metrics: dict[str, dict[str, Any]] = {}

    if len(tx) == 0:
        return tx_metrics, patterns, account_events, account_metrics

    fields = tx[
        [
            "transaction_id",
            "sender_account",
            "receiver_account",
            "amount",
            "timestamp",
            "channel",
            "city",
        ]
    ].reset_index(drop=True)
    ts_ns = pd.to_datetime(fields["timestamp"]).astype("int64").to_numpy()
    tx_ids = fields["transaction_id"].astype(str).to_numpy()
    senders = fields["sender_account"].astype(str).to_numpy()
    receivers = fields["receiver_account"].astype(str).to_numpy()
    amounts = fields["amount"].astype(float).to_numpy()

    pairs: dict[tuple[str, str], list[int]] = defaultdict(list)
    for i in range(len(fields)):
        s, r = senders[i], receivers[i]
        if s == r:
            continue
        pairs[(s, r)].append(i)

    min_count = int(config.repeated_transfer_min_count)
    window_ns = int(float(config.repeated_transfer_window_hours) * _NS_PER_HOUR)
    max_rel = float(config.repeated_transfer_max_relative_range)
    round_step = float(config.repeated_transfer_round_step)
    round_tol = float(config.repeated_transfer_round_tolerance)

    raw_clusters: list[dict[str, Any]] = []
    for (sender, receiver) in sorted(pairs.keys()):
        idxs = sorted(pairs[(sender, receiver)], key=lambda i: (int(ts_ns[i]), str(tx_ids[i])))
        n = len(idxs)
        if n < min_count:
            continue
        candidates: list[tuple[int, int, float]] = []
        for start in range(n):
            for end in range(start + min_count - 1, n):
                span = int(ts_ns[idxs[end]] - ts_ns[idxs[start]])
                if span > window_ns:
                    break
                seg_idx = idxs[start : end + 1]
                seg_amt = amounts[seg_idx]
                mx = float(seg_amt.max())
                mn = float(seg_amt.min())
                rel = (mx - mn) / mx if mx > 0 else 1.0
                if rel <= max_rel:
                    candidates.append((start, end, float(rel)))
        if not candidates:
            continue
        # Prefer maximal clusters (longest then earliest chronological) and
        # keep them disjoint so one transfer group is not double-emitted.
        candidates.sort(key=lambda c: (-(c[1] - c[0] + 1), c[0], c[1]))
        assigned: set[int] = set()
        selected: list[tuple[int, int, float]] = []
        for start, end, rel in candidates:
            members = set(range(start, end + 1))
            if members & assigned:
                continue
            selected.append((start, end, rel))
            assigned |= members
        for start, end, rel in selected:
            seg = idxs[start : end + 1]
            seg_ts = [int(ts_ns[i]) for i in seg]
            seg_amt = [float(amounts[i]) for i in seg]
            count = len(seg)
            total = float(sum(seg_amt))
            round_flags = [
                _near_round(a, round_step, round_tol) for a in seg_amt
            ]
            is_round = bool(
                round_flags
                and (sum(round_flags) / len(round_flags)) >= 0.8
            )
            severity = min(
                1.0,
                0.65
                + 0.10 * (count - min_count)
                + (0.04 if is_round else 0.0),
            )
            raw_clusters.append(
                {
                    "sender": sender,
                    "receiver": receiver,
                    "idxs": seg,
                    "ts_ns": seg_ts,
                    "amounts": seg_amt,
                    "count": count,
                    "total": total,
                    "relative_range": float(rel),
                    "is_round": is_round,
                    "severity": float(severity),
                    "duration_minutes": (max(seg_ts) - min(seg_ts)) / _NS_PER_MINUTE,
                    "start_ts": min(seg_ts),
                    "start_time": pd.Timestamp(min(seg_ts)),
                    "tx_ids": [str(tx_ids[i]) for i in seg],
                }
            )

    raw_clusters.sort(
        key=lambda c: (
            int(c["start_ts"]),
            c["sender"],
            c["receiver"],
            tuple(c["tx_ids"]),
        )
    )
    for counter, c in enumerate(raw_clusters, start=1):
        pattern_id = f"PAT-REP-{counter:03d}"
        sender = c["sender"]
        receiver = c["receiver"]
        seg = c["idxs"]
        edges = [
            {
                "sender_account": sender,
                "receiver_account": receiver,
                "transaction_id": str(tx_ids[i]),
                "amount": float(amounts[i]),
                "timestamp": fields.loc[i, "timestamp"],
            }
            for i in seg
        ]
        amounts_text = f"{min(c['amounts']):,.0f}–{max(c['amounts']):,.0f} KZT"
        explanation = (
            f"Sender {sender} made {c['count']} transfers to the same recipient "
            f"{receiver} within {c['duration_minutes']:.0f} minutes totaling "
            f"{_fmt_kzt(c['total'])}; amounts ranged {amounts_text} "
            f"(max relative range {c['relative_range'] * 100:.1f}%)."
            + (
                " The repeated amounts are also close to round multiples, "
                "consistent with possible structuring."
                if c["is_round"]
                else ""
            )
            + " This is pattern evidence requiring review, not proof of structuring."
        )
        record = build_pattern_record(
            pattern_id=pattern_id,
            pattern_type="repeated_transfer",
            accounts=[sender, receiver],
            edges=edges,
            roles={sender: ["source"], receiver: ["destination"]},
            strength=c["severity"],
            explanation=explanation,
            supporting_evidence={
                "transfer_count": c["count"],
                "threshold_count": min_count,
                "window_hours": float(config.repeated_transfer_window_hours),
                "duration_minutes": round(c["duration_minutes"], 2),
                "relative_amount_range": round(c["relative_range"], 6),
                "max_allowed_relative_range": max_rel,
                "near_round_amounts": bool(c["is_round"]),
                "round_step": round_step,
                "round_tolerance": round_tol,
            },
            limitations=PATTERN_LIMITATIONS["repeated_transfer"],
        )
        patterns.append(record)
        for i in seg:
            tid = str(tx_ids[i])
            tx_metrics[tid] = {
                "repeated_transfer_pattern_id": pattern_id,
                "repeated_transfer_count": c["count"],
                "repeated_transfer_total_amount": c["total"],
                "repeated_transfer_relative_range": c["relative_range"],
                "repeated_transfer_is_round": bool(c["is_round"]),
                "repeated_transfer_severity": c["severity"],
                "structuring_round_severity": c["severity"] if c["is_round"] else 0.0,
            }
        account_events[sender].append(
            {"pattern_id": pattern_id, "direction": "outgoing", "severity": c["severity"], "count": c["count"], "total": c["total"], "is_round": bool(c["is_round"])}
        )
        account_events[receiver].append(
            {"pattern_id": pattern_id, "direction": "incoming", "severity": c["severity"], "count": c["count"], "total": c["total"], "is_round": bool(c["is_round"])}
        )

    for acct, events in account_events.items():
        out_events = [e for e in events if e["direction"] == "outgoing"]
        in_events = [e for e in events if e["direction"] == "incoming"]
        round_events = [e for e in events if e.get("is_round")]
        account_metrics[acct] = {
            "repeated_transfer_cluster_count": len(events),
            "repeated_transfer_outgoing_cluster_count": len(out_events),
            "repeated_transfer_incoming_cluster_count": len(in_events),
            "repeated_transfer_max_group_size": max(e["count"] for e in events),
            "repeated_transfer_max_severity": max(e["severity"] for e in events),
            "repeated_transfer_total_amount": float(sum(e["total"] for e in out_events)),
            "repeated_transfer_round_cluster_count": len(round_events),
            "repeated_transfer_round_max_severity": max((e["severity"] for e in round_events), default=0.0),
        }
    return tx_metrics, patterns, account_events, account_metrics


def _best_amount_subset(
    window_indices: list[int],
    ts_ns: np.ndarray,
    tx_ids: np.ndarray,
    senders: np.ndarray,
    amounts: np.ndarray,
    tolerance: float,
    min_count: int,
    min_senders: int,
) -> tuple[list[int], int, float] | None:
    """Find the largest near-identical-amount subset with >= min_senders."""

    if len(window_indices) < min_count:
        return None
    # Sort by amount, deterministic tie-break by timestamp/tx id.
    ordered = sorted(
        window_indices,
        key=lambda i: (float(amounts[i]), int(ts_ns[i]), str(tx_ids[i])),
    )
    best: tuple[tuple[int, int, tuple[str, ...]], list[int], int, float] | None = None
    left = 0
    # Sliding amount window: max/min ratio >= 1 - tolerance.
    sender_counts: dict[str, int] = defaultdict(int)
    for right in range(len(ordered)):
        r_idx = ordered[right]
        sender_counts[str(senders[r_idx])] += 1
        while left <= right:
            lo_idx = ordered[left]
            hi_idx = ordered[right]
            lo_amt = float(amounts[lo_idx])
            hi_amt = float(amounts[hi_idx])
            rel = (hi_amt - lo_amt) / hi_amt if hi_amt > 0 else 1.0
            if rel <= tolerance:
                break
            l_idx = ordered[left]
            sender_counts[str(senders[l_idx])] -= 1
            if sender_counts[str(senders[l_idx])] == 0:
                del sender_counts[str(senders[l_idx])]
            left += 1
        subset = ordered[left : right + 1]
        distinct = len({str(senders[i]) for i in subset})
        size = len(subset)
        if size < min_count or distinct < min_senders:
            continue
        span = int(max(ts_ns[i] for i in subset) - min(ts_ns[i] for i in subset))
        rel_range = 0.0
        if size >= 2:
            mx = max(float(amounts[i]) for i in subset)
            mn = min(float(amounts[i]) for i in subset)
            rel_range = (mx - mn) / mx if mx > 0 else 0.0
        key = (distinct, size, tuple(sorted(str(tx_ids[i]) for i in subset)))
        _ = span, key[0]
        # Prefer more distinct senders then size; deterministic tie-break by
        # sorted transaction IDs.
        if (
            best is None
            or distinct > best[2]
            or (distinct == best[2] and size > best[1])
            or (
                distinct == best[2]
                and size == best[1]
                and key[2] < best[0][2]
            )
        ):
            best = (key, list(subset), distinct, rel_range)
    if best is None:
        return None
    return best[1], best[2], best[3]


def _detect_coordinated_amounts(
    tx: pd.DataFrame, config: AnalysisConfig
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]], dict[str, dict[str, Any]]]:
    tx_metrics: dict[str, dict[str, Any]] = {}
    account_metrics: dict[str, dict[str, Any]] = {}
    patterns: list[dict[str, Any]] = []

    if len(tx) == 0:
        return tx_metrics, patterns, account_metrics
    fields = tx[
        [
            "transaction_id",
            "sender_account",
            "receiver_account",
            "amount",
            "timestamp",
        ]
    ].reset_index(drop=True)
    ts_ns = pd.to_datetime(fields["timestamp"]).astype("int64").to_numpy()
    tx_ids = fields["transaction_id"].astype(str).to_numpy()
    senders = fields["sender_account"].astype(str).to_numpy()
    receivers = fields["receiver_account"].astype(str).to_numpy()
    amounts = fields["amount"].astype(float).to_numpy()

    min_count = int(config.coordinated_amount_min_count)
    min_senders = int(config.coordinated_amount_min_senders)
    window_ns = int(float(config.coordinated_amount_window_hours) * _NS_PER_HOUR)
    tolerance = float(config.coordinated_amount_max_relative_diff)
    dominant_share = float(config.coordinated_amount_dominant_share)

    by_receiver: dict[str, list[int]] = defaultdict(list)
    for i in range(len(fields)):
        if senders[i] == receivers[i]:
            continue
        by_receiver[receivers[i]].append(i)

    raw_clusters: list[dict[str, Any]] = []
    for receiver in sorted(by_receiver.keys()):
        idxs = sorted(
            by_receiver[receiver], key=lambda i: (int(ts_ns[i]), str(tx_ids[i]))
        )
        n = len(idxs)
        if n < min_count:
            continue
        candidates: dict[tuple[str, ...], dict[str, Any]] = {}
        for start in range(n):
            window_indices = []
            for end in range(start, n):
                if int(ts_ns[idxs[end]] - ts_ns[idxs[start]]) > window_ns:
                    break
                window_indices.append(idxs[end])
            if len(window_indices) < min_count:
                continue
            best = _best_amount_subset(
                window_indices,
                ts_ns,
                tx_ids,
                senders,
                amounts,
                tolerance,
                min_count,
                min_senders,
            )
            if best is None:
                continue
            subset, distinct, rel_range = best
            key = tuple(sorted(str(tx_ids[i]) for i in subset))
            if key not in candidates:
                candidates[key] = {
                    "subset": subset,
                    "distinct_senders": distinct,
                    "rel_range": rel_range,
                }
        if not candidates:
            continue
        ordered_candidates = sorted(
            candidates.values(),
            key=lambda c: (
                -c["distinct_senders"],
                -len(c["subset"]),
                min(int(ts_ns[i]) for i in c["subset"]),
                tuple(sorted(str(tx_ids[i]) for i in c["subset"])),
            ),
        )
        assigned: set[int] = set()
        for cand in ordered_candidates:
            subset = cand["subset"]
            if set(subset) & assigned:
                continue
            assigned |= set(subset)
            subset_sorted = sorted(
                subset, key=lambda i: (int(ts_ns[i]), str(tx_ids[i]))
            )
            seg_ts = [int(ts_ns[i]) for i in subset_sorted]
            seg_amt = [float(amounts[i]) for i in subset_sorted]
            count = len(subset_sorted)
            distinct = int(len({str(senders[i]) for i in subset_sorted}))
            total = float(sum(seg_amt))
            span_ns = max(seg_ts) - min(seg_ts)
            # Share of this receiver's incoming amount within the cluster span.
            rec_in_window = [
                j for j in by_receiver[receiver]
                if min(seg_ts) <= int(ts_ns[j]) <= max(seg_ts)
            ]
            rec_total_window = float(sum(float(amounts[j]) for j in rec_in_window))
            share = total / rec_total_window if rec_total_window > 0 else 0.0
            severity = min(
                1.0,
                0.65
                + 0.08 * (distinct - min_senders)
                + 0.04 * (count - min_count)
                + (0.05 if share >= dominant_share else 0.0),
            )
            raw_clusters.append(
                {
                    "receiver": receiver,
                    "subset": subset_sorted,
                    "tx_ids": [str(tx_ids[i]) for i in subset_sorted],
                    "senders": [str(senders[i]) for i in subset_sorted],
                    "amounts": seg_amt,
                    "count": count,
                    "distinct_senders": distinct,
                    "total": total,
                    "rel_range": float(cand["rel_range"]),
                    "span_minutes": span_ns / _NS_PER_MINUTE,
                    "share": share,
                    "severity": float(severity),
                    "start_ts": min(seg_ts),
                    "start_time": pd.Timestamp(min(seg_ts)),
                }
            )

    raw_clusters.sort(
        key=lambda c: (int(c["start_ts"]), c["receiver"], tuple(c["tx_ids"]))
    )
    for counter, c in enumerate(raw_clusters, start=1):
        pattern_id = f"PAT-CAM-{counter:03d}"
        receiver = c["receiver"]
        edges = [
            {
                "sender_account": str(senders[i]),
                "receiver_account": receiver,
                "transaction_id": str(tx_ids[i]),
                "amount": float(amounts[i]),
                "timestamp": fields.loc[i, "timestamp"],
            }
            for i in c["subset"]
        ]
        unique_senders = sorted(set(c["senders"]))
        accounts = unique_senders + [receiver]
        roles: dict[str, list[str]] = {s: ["source"] for s in unique_senders}
        roles[receiver] = ["collection"]
        explanation = (
            f"Receiver {receiver} received {c['count']} transfers from "
            f"{c['distinct_senders']} distinct senders totaling {_fmt_kzt(c['total'])} "
            f"within {c['span_minutes']:.0f} minutes, with near-identical amounts "
            f"({min(c['amounts']):,.0f}–{max(c['amounts']):,.0f} KZT; max relative "
            f"difference {c['rel_range'] * 100:.1f}%). This is consistent with "
            f"coordinated multi-sender payments (possibly smurfing or a shared "
            f"collection) and requires review; it is not proof of illicit intent."
        )
        record = build_pattern_record(
            pattern_id=pattern_id,
            pattern_type="coordinated_amount",
            accounts=accounts,
            edges=edges,
            roles=roles,
            strength=c["severity"],
            explanation=explanation,
            supporting_evidence={
                "distinct_senders": c["distinct_senders"],
                "transfer_count": c["count"],
                "threshold_distinct_senders": min_senders,
                "threshold_count": min_count,
                "window_hours": float(config.coordinated_amount_window_hours),
                "duration_minutes": round(c["span_minutes"], 2),
                "relative_amount_range": round(c["rel_range"], 6),
                "max_allowed_relative_diff": tolerance,
                "group_share_of_receiver_window_inflows": round(c["share"], 4),
                "dominant_share_threshold": dominant_share,
            },
            limitations=PATTERN_LIMITATIONS["coordinated_amount"],
        )
        patterns.append(record)
        for i in c["subset"]:
            tid = str(tx_ids[i])
            tx_metrics[tid] = {
                "coordinated_amount_pattern_id": pattern_id,
                "coordinated_amount_sender_count": c["distinct_senders"],
                "coordinated_amount_transfer_count": c["count"],
                "coordinated_amount_total": c["total"],
                "coordinated_amount_relative_range": c["rel_range"],
                "coordinated_amount_severity": c["severity"],
            }
        prev = account_metrics.get(receiver)
        if prev is None or c["severity"] > prev["coordinated_amount_max_severity"]:
            account_metrics[receiver] = {
                "coordinated_amount_pattern_count": int(prev["coordinated_amount_pattern_count"] + 1) if prev else 1,
                "coordinated_amount_max_senders": max(int(prev["coordinated_amount_max_senders"]) if prev else 0, c["distinct_senders"]),
                "coordinated_amount_max_transfer_count": max(int(prev["coordinated_amount_max_transfer_count"]) if prev else 0, c["count"]),
                "coordinated_amount_total_amount": (float(prev["coordinated_amount_total_amount"]) if prev else 0.0) + c["total"],
                "coordinated_amount_max_severity": c["severity"],
            }
        else:
            prev["coordinated_amount_pattern_count"] = int(prev["coordinated_amount_pattern_count"]) + 1
            prev["coordinated_amount_total_amount"] = float(prev["coordinated_amount_total_amount"]) + c["total"]
    return tx_metrics, patterns, account_metrics


def _detect_takeover_bursts(
    tx: pd.DataFrame, tx_features: pd.DataFrame, config: AnalysisConfig
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]], dict[str, dict[str, Any]]]:
    tx_metrics: dict[str, dict[str, Any]] = {}
    account_metrics: dict[str, dict[str, Any]] = {}
    patterns: list[dict[str, Any]] = []

    if len(tx) == 0:
        return tx_metrics, patterns, account_metrics
    fields = tx[
        [
            "transaction_id",
            "sender_account",
            "receiver_account",
            "amount",
            "timestamp",
        ]
    ].reset_index(drop=True)
    ts_ns = pd.to_datetime(fields["timestamp"]).astype("int64").to_numpy()
    tx_ids = fields["transaction_id"].astype(str).to_numpy()
    senders = fields["sender_account"].astype(str).to_numpy()
    receivers = fields["receiver_account"].astype(str).to_numpy()
    amounts = fields["amount"].astype(float).to_numpy()
    is_night = tx_features["is_nighttime"].to_numpy(dtype=bool)
    is_new = tx_features["is_new_recipient"].to_numpy(dtype=bool)

    window_ns = int(config.takeover_burst_window_minutes * _NS_PER_MINUTE)
    min_tx = int(config.takeover_burst_min_transactions)
    min_night = float(config.takeover_burst_min_night_fraction)
    min_new = float(config.takeover_burst_min_new_recipient_fraction)
    max_duration = float(config.takeover_burst_max_duration_minutes)
    ratio_threshold = float(config.takeover_burst_anomaly_ratio_threshold)

    by_sender: dict[str, list[int]] = defaultdict(list)
    for i in range(len(fields)):
        if senders[i] == receivers[i]:
            continue
        by_sender[senders[i]].append(i)

    raw_bursts: list[dict[str, Any]] = []
    for sender in sorted(by_sender.keys()):
        idxs = sorted(
            by_sender[sender], key=lambda i: (int(ts_ns[i]), str(tx_ids[i]))
        )
        n = len(idxs)
        if n < min_tx:
            continue
        candidates: list[tuple[int, int, float, float]] = []
        for start in range(n):
            for end in range(start + min_tx - 1, n):
                span_ns = int(ts_ns[idxs[end]] - ts_ns[idxs[start]])
                if span_ns > window_ns:
                    break
                seg = idxs[start : end + 1]
                seg_night = float(is_night[seg].mean())
                seg_new = float(is_new[seg].mean())
                if span_ns / _NS_PER_MINUTE > max_duration:
                    continue
                if seg_night >= min_night and seg_new >= min_new:
                    candidates.append((start, end, seg_night, seg_new))
        if not candidates:
            continue
        candidates.sort(key=lambda c: (-(c[1] - c[0] + 1), c[0], c[1]))
        assigned: set[int] = set()
        selected: list[tuple[int, int, float, float]] = []
        for cand in candidates:
            members = set(range(cand[0], cand[1] + 1))
            if members & assigned:
                continue
            selected.append(cand)
            assigned |= members
        all_out_amounts = [float(amounts[i]) for i in idxs]
        for start, end, night_frac, new_frac in selected:
            seg = idxs[start : end + 1]
            seg_ts = [int(ts_ns[i]) for i in seg]
            seg_amt = [float(amounts[i]) for i in seg]
            burst_set = set(seg)
            others = [
                float(amounts[i]) for i in idxs if i not in burst_set
            ]
            baseline_median = float(np.median(others)) if others else float("nan")
            burst_mean = float(np.mean(seg_amt))
            anomaly_ratio = (
                burst_mean / baseline_median
                if np.isfinite(baseline_median) and baseline_median > 0
                else float("nan")
            )
            count = len(seg)
            total = float(sum(seg_amt))
            duration = (max(seg_ts) - min(seg_ts)) / _NS_PER_MINUTE
            severity = (
                0.65
                + 0.07 * (count - min_tx)
                + 0.10 * night_frac
                + 0.10 * new_frac
                + (
                    0.10
                    if np.isfinite(anomaly_ratio) and anomaly_ratio >= ratio_threshold
                    else 0.0
                )
            )
            severity = float(min(1.0, max(0.0, severity)))
            raw_bursts.append(
                {
                    "sender": sender,
                    "seg": seg,
                    "tx_ids": [str(tx_ids[i]) for i in seg],
                    "amounts": seg_amt,
                    "count": count,
                    "total": total,
                    "night_fraction": night_frac,
                    "new_recipient_fraction": new_frac,
                    "anomaly_ratio": anomaly_ratio,
                    "baseline_median": baseline_median,
                    "severity": severity,
                    "duration_minutes": duration,
                    "start_ts": min(seg_ts),
                    "start_time": pd.Timestamp(min(seg_ts)),
                }
            )

    raw_bursts.sort(
        key=lambda b: (int(b["start_ts"]), b["sender"], tuple(b["tx_ids"]))
    )
    for counter, b in enumerate(raw_bursts, start=1):
        pattern_id = f"PAT-TOB-{counter:03d}"
        sender = b["sender"]
        seg = b["seg"]
        recipients = []
        for i in seg:
            rec = str(receivers[i])
            if rec not in recipients:
                recipients.append(rec)
        edges = [
            {
                "sender_account": sender,
                "receiver_account": str(receivers[i]),
                "transaction_id": str(tx_ids[i]),
                "amount": float(amounts[i]),
                "timestamp": fields.loc[i, "timestamp"],
            }
            for i in seg
        ]
        roles: dict[str, list[str]] = {sender: ["source"]}
        for rec in recipients:
            roles[rec] = ["destination"]
        ratio_text = (
            f"{b['anomaly_ratio']:.2f}x the sender's median other outgoing amount"
            if np.isfinite(b["anomaly_ratio"])
            else "no prior baseline available"
        )
        explanation = (
            f"Sender {sender} made {b['count']} outgoing transfers totaling "
            f"{_fmt_kzt(b['total'])} to {len(recipients)} recipient(s) within "
            f"{b['duration_minutes']:.0f} minutes; {b['night_fraction'] * 100:.0f}% "
            f"occurred in the configured nighttime window and "
            f"{b['new_recipient_fraction'] * 100:.0f}% went to recipients new to "
            f"this sender. Burst amount was {ratio_text}. This pattern is "
            f"consistent with a possible account-takeover-like burst and "
            f"requires human review; it is not proof of takeover or fraud."
        )
        record = build_pattern_record(
            pattern_id=pattern_id,
            pattern_type="takeover_burst",
            accounts=[sender] + recipients,
            edges=edges,
            roles=roles,
            strength=b["severity"],
            explanation=explanation,
            supporting_evidence={
                "transfer_count": b["count"],
                "threshold_count": min_tx,
                "duration_minutes": round(b["duration_minutes"], 2),
                "max_duration_minutes": max_duration,
                "night_fraction": round(b["night_fraction"], 4),
                "min_night_fraction": min_night,
                "new_recipient_fraction": round(b["new_recipient_fraction"], 4),
                "min_new_recipient_fraction": min_new,
                "burst_mean_amount": round(float(np.mean(b["amounts"])), 2),
                "sender_other_median_outgoing": (
                    round(float(b["baseline_median"]), 2)
                    if np.isfinite(b["baseline_median"])
                    else None
                ),
                "anomaly_ratio_vs_median": (
                    round(float(b["anomaly_ratio"]), 4)
                    if np.isfinite(b["anomaly_ratio"])
                    else None
                ),
                "anomaly_ratio_threshold": ratio_threshold,
                "window_minutes": int(config.takeover_burst_window_minutes),
            },
            limitations=PATTERN_LIMITATIONS["takeover_burst"],
        )
        patterns.append(record)
        for i in seg:
            tid = str(tx_ids[i])
            tx_metrics[tid] = {
                "takeover_burst_pattern_id": pattern_id,
                "takeover_burst_count": b["count"],
                "takeover_burst_total_amount": b["total"],
                "takeover_burst_duration_minutes": b["duration_minutes"],
                "takeover_burst_night_fraction": b["night_fraction"],
                "takeover_burst_new_recipient_fraction": b["new_recipient_fraction"],
                "takeover_burst_anomaly_ratio": b["anomaly_ratio"],
                "takeover_burst_severity": b["severity"],
            }
        prev = account_metrics.get(sender)
        account_metrics[sender] = {
            "takeover_burst_count": (int(prev["takeover_burst_count"]) + 1) if prev else 1,
            "takeover_burst_max_tx_count": max(int(prev["takeover_burst_max_tx_count"]) if prev else 0, b["count"]),
            "takeover_burst_max_total_amount": max(float(prev["takeover_burst_max_total_amount"]) if prev else 0.0, b["total"]),
            "takeover_burst_max_night_fraction": max(float(prev["takeover_burst_max_night_fraction"]) if prev else 0.0, b["night_fraction"]),
            "takeover_burst_max_new_recipient_fraction": max(float(prev["takeover_burst_max_new_recipient_fraction"]) if prev else 0.0, b["new_recipient_fraction"]),
            "takeover_burst_max_anomaly_ratio": max(float(prev["takeover_burst_max_anomaly_ratio"]) if prev and np.isfinite(prev["takeover_burst_max_anomaly_ratio"]) else -1.0, b["anomaly_ratio"] if np.isfinite(b["anomaly_ratio"]) else -1.0),
            "takeover_burst_max_severity": max(float(prev["takeover_burst_max_severity"]) if prev else 0.0, b["severity"]),
        }
    return tx_metrics, patterns, account_metrics


def detect_behavioral_patterns(
    transactions: pd.DataFrame,
    transaction_features: pd.DataFrame,
    accounts: pd.DataFrame,
    config: AnalysisConfig | None = None,
) -> BehavioralPatternResult:
    """Run all Stage 2 behavioral detectors and attach evidence columns."""

    cfg = config or DEFAULT_CONFIG
    tx = transactions.reset_index(drop=True).copy()
    feats = transaction_features.reset_index(drop=True).copy()
    idx_by_tx = {
        str(tid): i for i, tid in enumerate(tx["transaction_id"].astype(str).tolist())
    }

    rep_tx, rep_patterns, _, rep_accounts = _detect_repeated_transfers(tx, cfg)
    cam_tx, cam_patterns, cam_accounts = _detect_coordinated_amounts(tx, cfg)
    tob_tx, tob_patterns, tob_accounts = _detect_takeover_bursts(tx, feats, cfg)

    def _assign(metrics: dict[str, dict[str, Any]], schema: dict[str, tuple[Any, str]]) -> None:
        for col, (default, dtype) in schema.items():
            values = []
            for tid in tx["transaction_id"].astype(str):
                m = metrics.get(str(tid), {})
                val = m.get(col, default)
                values.append(val)
            if dtype == "bool":
                feats[col] = pd.Series(values, dtype=bool)
            elif dtype == "str":
                feats[col] = pd.Series(values, dtype="object").fillna("")
            elif dtype == "int":
                feats[col] = pd.Series(values, dtype=float).fillna(0).astype(int)
            else:
                feats[col] = pd.Series(values, dtype=float)

    _assign(
        rep_tx,
        {
            "repeated_transfer_pattern_id": ("", "str"),
            "repeated_transfer_count": (0, "int"),
            "repeated_transfer_total_amount": (0.0, "float"),
            "repeated_transfer_relative_range": (np.nan, "float"),
            "repeated_transfer_is_round": (False, "bool"),
            "repeated_transfer_severity": (0.0, "float"),
            "structuring_round_severity": (0.0, "float"),
        },
    )
    _assign(
        cam_tx,
        {
            "coordinated_amount_pattern_id": ("", "str"),
            "coordinated_amount_sender_count": (0, "int"),
            "coordinated_amount_transfer_count": (0, "int"),
            "coordinated_amount_total": (0.0, "float"),
            "coordinated_amount_relative_range": (np.nan, "float"),
            "coordinated_amount_severity": (0.0, "float"),
        },
    )
    _assign(
        tob_tx,
        {
            "takeover_burst_pattern_id": ("", "str"),
            "takeover_burst_count": (0, "int"),
            "takeover_burst_total_amount": (0.0, "float"),
            "takeover_burst_duration_minutes": (np.nan, "float"),
            "takeover_burst_night_fraction": (0.0, "float"),
            "takeover_burst_new_recipient_fraction": (0.0, "float"),
            "takeover_burst_anomaly_ratio": (np.nan, "float"),
            "takeover_burst_severity": (0.0, "float"),
        },
    )

    accounts_out = accounts.copy()
    base_cols = {
        "repeated_transfer_cluster_count": (0, "int"),
        "repeated_transfer_outgoing_cluster_count": (0, "int"),
        "repeated_transfer_incoming_cluster_count": (0, "int"),
        "repeated_transfer_max_group_size": (0, "int"),
        "repeated_transfer_max_severity": (0.0, "float"),
        "repeated_transfer_total_amount": (0.0, "float"),
        "repeated_transfer_round_cluster_count": (0, "int"),
        "repeated_transfer_round_max_severity": (0.0, "float"),
        "coordinated_amount_pattern_count": (0, "int"),
        "coordinated_amount_max_senders": (0, "int"),
        "coordinated_amount_max_transfer_count": (0, "int"),
        "coordinated_amount_total_amount": (0.0, "float"),
        "coordinated_amount_max_severity": (0.0, "float"),
        "takeover_burst_count": (0, "int"),
        "takeover_burst_max_tx_count": (0, "int"),
        "takeover_burst_max_total_amount": (0.0, "float"),
        "takeover_burst_max_night_fraction": (0.0, "float"),
        "takeover_burst_max_new_recipient_fraction": (0.0, "float"),
        "takeover_burst_max_anomaly_ratio": (np.nan, "float"),
        "takeover_burst_max_severity": (0.0, "float"),
    }
    combined_accounts: dict[str, dict[str, Any]] = {}
    for source in (rep_accounts, cam_accounts, tob_accounts):
        for acct, vals in source.items():
            combined_accounts.setdefault(acct, {}).update(vals)
    for acct in accounts_out["account"].astype(str):
        combined_accounts.setdefault(acct, {})
    for col, (default, dtype) in base_cols.items():
        values = []
        for acct in accounts_out["account"].astype(str):
            val = combined_accounts.get(acct, {}).get(col, default)
            if isinstance(val, float) and not np.isfinite(val) and not pd.isna(default):
                val = default
            if col == "takeover_burst_max_anomaly_ratio" and isinstance(val, (int, float)) and val < 0:
                val = np.nan
            values.append(val)
        if dtype == "int":
            accounts_out[col] = pd.Series(values, dtype=float).fillna(0).astype(int)
        else:
            accounts_out[col] = pd.Series(values, dtype=float)

    patterns = rep_patterns + cam_patterns + tob_patterns
    patterns.sort(key=lambda p: (p["start_time"], p["pattern_id"]))
    # Keep deterministic type prefixes while sorting globally by time.
    return BehavioralPatternResult(
        transactions=feats,
        accounts=accounts_out,
        patterns=patterns,
    )
