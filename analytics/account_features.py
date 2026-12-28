"""Account-level base feature aggregation (Milestone 2A).

Every account appearing as sender or receiver receives a row. All metrics are
deterministic and derived only from the transaction dataset, transaction
features and bounded FIFO monetary matching.

Semantics
---------
* Self-transfers (sender == receiver) are counted separately and excluded
  from flow totals, counterparties, forwarding, bursts and baselines so they
  cannot create fictitious intermediary evidence or double counting.
* Forwarded amounts/delays come from the chronological FIFO matching result
  (:mod:`analytics.monetary_matching`): each inflow/outflow is allocated at
  most up to its amount and identical timestamps are not treated as sequential
  forwarding.
* Percentages/ratios are guarded against division by zero and one-sided
  accounts retain explicit NaN/0 values.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

import numpy as np
import pandas as pd

from analytics.monetary_matching import MonetaryMatchingResult, match_account_flows
from core.config import AnalysisConfig, DEFAULT_CONFIG

_NS_PER_MINUTE = 60_000_000_000
_NS_PER_HOUR = 60 * _NS_PER_MINUTE
_NS_PER_DAY = 24 * _NS_PER_HOUR


def _sliding_max_distinct(
    positions: np.ndarray,
    times: np.ndarray,
    parties: np.ndarray,
    window_ns: int,
) -> int:
    """Maximum number of distinct parties in any closed trailing window."""

    if len(positions) == 0:
        return 0
    order = np.argsort(times, kind="mergesort")
    t_sorted = times[order]
    p_sorted = parties[order]
    counts: Counter[str] = Counter()
    left = 0
    best = 0
    for right in range(len(t_sorted)):
        counts[str(p_sorted[right])] += 1
        cutoff = t_sorted[right] - window_ns
        while left <= right and t_sorted[left] < cutoff:
            party = str(p_sorted[left])
            counts[party] -= 1
            if counts[party] == 0:
                del counts[party]
            left += 1
        best = max(best, len(counts))
    return int(best)


def calculate_account_features(
    transactions: pd.DataFrame,
    transaction_features: pd.DataFrame | None = None,
    config: AnalysisConfig | None = None,
    matching: MonetaryMatchingResult | None = None,
) -> pd.DataFrame:
    """Aggregate transaction activity into account-level base features."""

    cfg = config or DEFAULT_CONFIG
    tx = (
        transactions.copy()
        if transaction_features is None
        else transaction_features.copy()
    )
    if len(tx) == 0:
        return pd.DataFrame(columns=["account"])

    tx = tx.reset_index(drop=True)
    if "fast_forward_severity" not in tx.columns:
        from analytics.transaction_features import calculate_transaction_features

        tx = calculate_transaction_features(tx, cfg, matching=matching)
        tx = tx.reset_index(drop=True)

    if matching is None:
        matching = match_account_flows(tx, cfg.fast_forward_window_hours)

    senders = tx["sender_account"].astype(str).to_numpy()
    receivers = tx["receiver_account"].astype(str).to_numpy()
    amounts = tx["amount"].to_numpy(dtype=float)
    timestamps_ns = pd.to_datetime(tx["timestamp"]).astype("int64").to_numpy()
    tx_ids = tx["transaction_id"].astype(str).to_numpy()
    ages_sender = tx["sender_account_age_days"].to_numpy(dtype=float)
    self_mask = senders == receivers

    is_night = tx["is_nighttime"].to_numpy(dtype=bool)
    dev_ratio = tx["amount_deviation_ratio"].to_numpy(dtype=float)
    baseline_conf = (
        tx["sender_baseline_confidence"].to_numpy(dtype=float)
        if "sender_baseline_confidence" in tx.columns
        else np.ones(len(tx), dtype=float)
    )
    rapid_window_count = tx["rapid_outgoing_count_window"].to_numpy(dtype=int)
    ff_severity = tx["fast_forward_severity"].to_numpy(dtype=float)
    sender_ff_sev = tx["sender_fast_forward_severity"].to_numpy(dtype=float)
    receiver_ff_sev = tx["receiver_fast_forward_severity"].to_numpy(dtype=float)
    layering_match = tx["is_layering_match"].to_numpy(dtype=bool)
    fanin_sev = tx["coordinated_fanin_severity"].to_numpy(dtype=float)

    outgoing_positions: dict[str, list[int]] = defaultdict(list)
    incoming_positions: dict[str, list[int]] = defaultdict(list)
    self_positions: dict[str, list[int]] = defaultdict(list)
    for pos in range(len(tx)):
        if self_mask[pos]:
            self_positions[senders[pos]].append(pos)
            continue
        outgoing_positions[senders[pos]].append(pos)
        incoming_positions[receivers[pos]].append(pos)
    accounts = sorted(set(senders.tolist()) | set(receivers.tolist()))

    fan_window_ns = int(cfg.fan_in_window_hours * _NS_PER_HOUR)
    rows: list[dict[str, Any]] = []

    for account in accounts:
        out_pos = np.asarray(outgoing_positions.get(account, []), dtype=int)
        in_pos = np.asarray(incoming_positions.get(account, []), dtype=int)
        self_pos = np.asarray(self_positions.get(account, []), dtype=int)
        flow_pos = np.unique(np.concatenate([out_pos, in_pos]))
        activity_pos = np.unique(np.concatenate([flow_pos, self_pos]))

        out_amounts = amounts[out_pos] if len(out_pos) else np.array([], dtype=float)
        in_amounts = amounts[in_pos] if len(in_pos) else np.array([], dtype=float)
        total_sent = float(out_amounts.sum()) if len(out_amounts) else 0.0
        total_received = float(in_amounts.sum()) if len(in_amounts) else 0.0
        self_amount = float(amounts[self_pos].sum()) if len(self_pos) else 0.0

        unique_out_parties = (
            set(receivers[out_pos].tolist()) if len(out_pos) else set()
        )
        unique_in_parties = (
            set(senders[in_pos].tolist()) if len(in_pos) else set()
        )
        unique_parties = (unique_out_parties | unique_in_parties) - {account}

        activity_times = np.sort(timestamps_ns[activity_pos])
        span_days = (
            float(activity_times[-1] - activity_times[0]) / _NS_PER_DAY
            if len(activity_times) >= 2
            else 0.0
        )
        tx_count = int(len(activity_pos))
        tx_frequency = tx_count / max(span_days, 1.0)
        if len(activity_times) >= 2:
            avg_gap_minutes = float(np.diff(activity_times).mean() / _NS_PER_MINUTE)
        else:
            avg_gap_minutes = float("nan")

        pass_through_ratio = (
            min(total_sent, total_received) / total_received
            if total_received > 0
            else 0.0
        )
        incoming_outgoing_ratio = (
            total_received / total_sent if total_sent > 0 else float("nan")
        )

        # FIFO-matched forwarding stats for this account.
        matched_forwarded = 0.0
        forwarded_incoming_count = 0
        per_incoming_delays: list[float] = []
        for pos in in_pos:
            tx_id = str(tx_ids[pos])
            matches_in = matching.incoming_matches.get(tx_id, [])
            if not matches_in:
                continue
            forwarded = float(sum(m.matched_amount for m in matches_in))
            forwarded = min(forwarded, float(amounts[pos]))
            if forwarded > 1e-9:
                matched_forwarded += forwarded
                ratio = forwarded / float(amounts[pos]) if amounts[pos] > 0 else 0.0
                if ratio >= cfg.fast_forward_min_ratio:
                    forwarded_incoming_count += 1
                per_incoming_delays.append(
                    max(0.0, min(float(m.delay_minutes) for m in matches_in))
                )
            _ = receiver_ff_sev[pos]  # kept for feature compatibility/evidence
        matched_forwarded = min(matched_forwarded, total_sent, total_received)
        forwarded_volume_ratio = (
            min(1.0, matched_forwarded / total_received)
            if total_received > 0
            else 0.0
        )
        if per_incoming_delays:
            avg_forward_delay = float(np.mean(per_incoming_delays))
            min_forward_delay = float(np.min(per_incoming_delays))
        else:
            avg_forward_delay = float("nan")
            min_forward_delay = float("nan")

        # Sender-side funded-forward counts.
        if len(out_pos):
            rapid_out_mask = sender_ff_sev[out_pos] > 0
            rapid_outgoing_count = int(rapid_out_mask.sum())
            rapid_outgoing_amount = float(amounts[out_pos[rapid_out_mask]].sum())
        else:
            rapid_outgoing_count = 0
            rapid_outgoing_amount = 0.0

        rapid_transfer_count = (
            int((ff_severity[flow_pos] > 0).sum()) if len(flow_pos) else 0
        )

        # Amount deviation history (LOO baseline; confidence-gated).
        if len(out_pos):
            high_dev_mask = (dev_ratio[out_pos] >= cfg.amount_deviation_min_ratio) & (
                baseline_conf[out_pos] >= cfg.amount_baseline_single_history_confidence
            )
            high_dev_count = int(high_dev_mask.sum())
            max_dev_ratio = float(dev_ratio[out_pos].max())
            med_in = float(np.median(in_amounts)) if len(in_amounts) else float("nan")
            med_out = float(np.median(out_amounts))
            mean_in = float(in_amounts.mean()) if len(in_amounts) else float("nan")
            mean_out = float(out_amounts.mean())
        else:
            high_dev_count = 0
            max_dev_ratio = float("nan")
            med_in = float(np.median(in_amounts)) if len(in_amounts) else float("nan")
            med_out = float("nan")
            mean_in = float(in_amounts.mean()) if len(in_amounts) else float("nan")
            mean_out = float("nan")

        high_dev_fraction = high_dev_count / len(out_pos) if len(out_pos) else 0.0

        nighttime_count = int(is_night[flow_pos].sum()) if len(flow_pos) else 0
        nighttime_fraction = nighttime_count / tx_count if tx_count else 0.0
        layering_count = int(layering_match[flow_pos].sum()) if len(flow_pos) else 0
        layering_outgoing = (
            int(layering_match[out_pos].sum()) if len(out_pos) else 0
        )
        layering_incoming = (
            int(layering_match[in_pos].sum()) if len(in_pos) else 0
        )
        max_out_1h = int(rapid_window_count[out_pos].max()) if len(out_pos) else 0
        fan_in_events = int((fanin_sev[in_pos] > 0).sum()) if len(in_pos) else 0

        fan_in_24h_max = _sliding_max_distinct(
            in_pos,
            timestamps_ns[in_pos] if len(in_pos) else np.array([], dtype=np.int64),
            senders[in_pos] if len(in_pos) else np.array([], dtype=str),
            fan_window_ns,
        )
        fan_out_24h_max = _sliding_max_distinct(
            out_pos,
            timestamps_ns[out_pos] if len(out_pos) else np.array([], dtype=np.int64),
            receivers[out_pos] if len(out_pos) else np.array([], dtype=str),
            fan_window_ns,
        )

        known_ages = ages_sender[out_pos][np.isfinite(ages_sender[out_pos])] if len(out_pos) else np.array([], dtype=float)
        age_min = float(known_ages.min()) if len(known_ages) else float("nan")
        is_new_account = bool(
            np.isfinite(age_min) and age_min < cfg.new_account_age_days
        )

        fast_speed = bool(
            np.isfinite(min_forward_delay)
            and min_forward_delay <= cfg.intermediary_fast_delay_minutes
        )
        layering_support = layering_count >= 1
        fan_in_support = fan_in_24h_max >= cfg.fan_in_min_distinct_senders
        new_strong_support = bool(
            is_new_account and forwarded_volume_ratio >= 0.75
        )
        support_count = int(
            sum([fast_speed, layering_support, fan_in_support, new_strong_support])
        )
        potential_intermediary = bool(
            len(in_pos) >= 1
            and len(out_pos) >= 1
            and forwarded_incoming_count >= 1
            and forwarded_volume_ratio >= cfg.intermediary_min_forwarded_ratio
            and pass_through_ratio >= 0.5
            and support_count >= 2
        )

        rows.append(
            {
                "account": account,
                "incoming_count": int(len(in_pos)),
                "outgoing_count": int(len(out_pos)),
                "self_transfer_count": int(len(self_pos)),
                "self_transfer_amount": self_amount,
                "total_received": total_received,
                "total_sent": total_sent,
                "median_incoming_amount": med_in,
                "median_outgoing_amount": med_out,
                "mean_incoming_amount": mean_in,
                "mean_outgoing_amount": mean_out,
                "unique_incoming_counterparties": int(len(unique_in_parties)),
                "unique_outgoing_counterparties": int(len(unique_out_parties)),
                "unique_counterparties": int(len(unique_parties)),
                "first_tx_timestamp": pd.Timestamp(int(activity_times[0])),
                "last_tx_timestamp": pd.Timestamp(int(activity_times[-1])),
                "active_span_days": span_days,
                "tx_frequency_per_day": tx_frequency,
                "avg_time_between_transactions_minutes": avg_gap_minutes,
                "incoming_outgoing_ratio": incoming_outgoing_ratio,
                "pass_through_ratio": pass_through_ratio,
                "forwarded_incoming_count": forwarded_incoming_count,
                "forwarded_matched_amount": matched_forwarded,
                "forwarded_volume_ratio": forwarded_volume_ratio,
                "rapid_outgoing_count": rapid_outgoing_count,
                "rapid_outgoing_amount": rapid_outgoing_amount,
                "rapid_transfer_count": rapid_transfer_count,
                "avg_forward_delay_minutes": avg_forward_delay,
                "min_forward_delay_minutes": min_forward_delay,
                "high_deviation_outgoing_count": high_dev_count,
                "max_amount_deviation_ratio": max_dev_ratio,
                "amount_deviation_outgoing_fraction": high_dev_fraction,
                "nighttime_tx_count": nighttime_count,
                "nighttime_fraction": nighttime_fraction,
                "layering_event_count": layering_count,
                "layering_outgoing_count": layering_outgoing,
                "layering_incoming_count": layering_incoming,
                "max_outgoing_1h": max_out_1h,
                "fan_in_24h_max": fan_in_24h_max,
                "fan_out_24h_max": fan_out_24h_max,
                "fan_in_events": fan_in_events,
                "sender_age_days_min": age_min,
                "is_new_account": is_new_account,
                "intermediary_support_count": support_count,
                "potential_intermediary": potential_intermediary,
            }
        )

    accounts_df = (
        pd.DataFrame(rows)
        .sort_values("account", kind="mergesort")
        .reset_index(drop=True)
    )
    return accounts_df
