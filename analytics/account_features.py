"""Account-level feature aggregation.

Every account appearing as sender or receiver receives a row. Accounts that
only appear on one side are explicitly supported (missing-side statistics are
NaN / 0 as appropriate). All calculations are deterministic and derived only
from the transaction dataset and configuration.
"""

from __future__ import annotations

from collections import Counter, defaultdict

import numpy as np
import pandas as pd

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
    """Maximum number of distinct parties in any trailing window."""

    if len(positions) == 0:
        return 0
    order = np.argsort(times, kind="mergesort")
    t_sorted = times[order]
    p_sorted = parties[order]
    counts: Counter[str] = Counter()
    left = 0
    best = 0
    for right in range(len(t_sorted)):
        counts[p_sorted[right]] += 1
        cutoff = t_sorted[right] - window_ns
        while left <= right and t_sorted[left] < cutoff:
            party = p_sorted[left]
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
) -> pd.DataFrame:
    """Aggregate transaction activity into account-level features."""

    cfg = config or DEFAULT_CONFIG
    tx = (
        transactions.copy()
        if transaction_features is None
        else transaction_features.copy()
    )
    if len(tx) == 0:
        return pd.DataFrame(columns=["account"])

    tx = tx.reset_index(drop=True)
    senders = tx["sender_account"].astype(str).to_numpy()
    receivers = tx["receiver_account"].astype(str).to_numpy()
    amounts = tx["amount"].to_numpy(dtype=float)
    timestamps_ns = pd.to_datetime(tx["timestamp"]).astype("int64").to_numpy()
    tx_ids = tx["transaction_id"].astype(str).to_numpy()
    ages_sender = tx["sender_account_age_days"].to_numpy(dtype=float)

    # Transaction features (recompute cheaply if caller passed only raw data).
    if "fast_forward_severity" not in tx.columns:
        from analytics.transaction_features import calculate_transaction_features

        tx = calculate_transaction_features(tx, cfg)
        tx = tx.reset_index(drop=True)

    is_night = tx["is_nighttime"].to_numpy(dtype=bool)
    dev_ratio = tx["amount_deviation_ratio"].to_numpy(dtype=float)
    sender_out_count_tx = tx["sender_outgoing_count"].to_numpy(dtype=int)
    rapid_window_count = tx["rapid_outgoing_count_window"].to_numpy(dtype=int)
    ff_severity = tx["fast_forward_severity"].to_numpy(dtype=float)
    sender_ff_sev = tx["sender_fast_forward_severity"].to_numpy(dtype=float)
    receiver_ff_sev = tx["receiver_fast_forward_severity"].to_numpy(dtype=float)
    receiver_fwd_amount = tx["receiver_forwarded_amount"].to_numpy(dtype=float)
    receiver_fwd_ratio = tx["receiver_forwarded_ratio"].to_numpy(dtype=float)
    receiver_fwd_delay = tx["receiver_forward_first_delay_minutes"].to_numpy(dtype=float)
    layering_match = tx["is_layering_match"].to_numpy(dtype=bool)
    fanin_sev = tx["coordinated_fanin_severity"].to_numpy(dtype=float)

    outgoing_positions: dict[str, list[int]] = defaultdict(list)
    incoming_positions: dict[str, list[int]] = defaultdict(list)
    for pos in range(len(tx)):
        outgoing_positions[senders[pos]].append(pos)
        incoming_positions[receivers[pos]].append(pos)
    accounts = sorted(set(senders.tolist()) | set(receivers.tolist()))

    fan_window_ns = int(cfg.fan_in_window_hours * _NS_PER_HOUR)
    rows: list[dict] = []

    for account in accounts:
        out_pos = np.asarray(outgoing_positions.get(account, []), dtype=int)
        in_pos = np.asarray(incoming_positions.get(account, []), dtype=int)
        all_pos = np.unique(np.concatenate([out_pos, in_pos]))

        out_amounts = amounts[out_pos] if len(out_pos) else np.array([], dtype=float)
        in_amounts = amounts[in_pos] if len(in_pos) else np.array([], dtype=float)
        total_sent = float(out_amounts.sum()) if len(out_amounts) else 0.0
        total_received = float(in_amounts.sum()) if len(in_amounts) else 0.0

        unique_out_parties = set(receivers[out_pos].tolist()) if len(out_pos) else set()
        unique_in_parties = set(senders[in_pos].tolist()) if len(in_pos) else set()
        unique_parties = (unique_out_parties | unique_in_parties) - {account}

        times_all = np.sort(timestamps_ns[all_pos])
        span_days = (
            float(times_all[-1] - times_all[0]) / _NS_PER_DAY if len(times_all) >= 2 else 0.0
        )
        tx_count = int(len(all_pos))
        tx_frequency = tx_count / max(span_days, 1.0)
        if len(times_all) >= 2:
            avg_gap_minutes = float(np.diff(times_all).mean() / _NS_PER_MINUTE)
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

        # Forwarding statistics (receiver-side events on incoming transfers).
        if len(in_pos):
            fwd_mask = receiver_ff_sev[in_pos] > 0
            forwarded_incoming_count = int(fwd_mask.sum())
            matched_forwarded = float(
                np.minimum(
                    amounts[in_pos[fwd_mask]],
                    receiver_fwd_amount[in_pos[fwd_mask]],
                ).sum()
            )
            # Multiple overlapping inflows can reference the same outgoing
            # transfer; cap the matched amount by the account's actual total
            # outflow so a forwarding ratio can never exceed the pass-through
            # ratio.
            matched_forwarded = min(matched_forwarded, total_sent)
            if fwd_mask.any():
                delays = receiver_fwd_delay[in_pos[fwd_mask]]
                delays = delays[np.isfinite(delays)]
                avg_forward_delay = float(delays.mean()) if len(delays) else float("nan")
                min_forward_delay = float(delays.min()) if len(delays) else float("nan")
            else:
                avg_forward_delay = float("nan")
                min_forward_delay = float("nan")
        else:
            forwarded_incoming_count = 0
            matched_forwarded = 0.0
            avg_forward_delay = float("nan")
            min_forward_delay = float("nan")
        forwarded_volume_ratio = (
            min(1.0, matched_forwarded / total_received)
            if total_received > 0
            else 0.0
        )

        if len(out_pos):
            rapid_out_mask = sender_ff_sev[out_pos] > 0
            rapid_outgoing_count = int(rapid_out_mask.sum())
            rapid_outgoing_amount = float(amounts[out_pos[rapid_out_mask]].sum())
        else:
            rapid_outgoing_count = 0
            rapid_outgoing_amount = 0.0

        rapid_transfer_count = int((ff_severity[all_pos] > 0).sum())

        # Amount deviation history for this account's outgoing transfers.
        if len(out_pos):
            high_dev_mask = (dev_ratio[out_pos] >= cfg.amount_deviation_min_ratio) & (
                sender_out_count_tx[out_pos] >= 2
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

        high_dev_fraction = (
            high_dev_count / len(out_pos) if len(out_pos) else 0.0
        )

        nighttime_count = int(is_night[all_pos].sum())
        nighttime_fraction = nighttime_count / tx_count if tx_count else 0.0
        layering_count = int(layering_match[all_pos].sum())
        layering_outgoing = int(layering_match[out_pos].sum()) if len(out_pos) else 0
        layering_incoming = int(layering_match[in_pos].sum()) if len(in_pos) else 0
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

        known_ages = ages_sender[out_pos][np.isfinite(ages_sender[out_pos])]
        age_min = float(known_ages.min()) if len(known_ages) else float("nan")
        is_new_account = bool(
            np.isfinite(age_min) and age_min < cfg.new_account_age_days
        )

        # Intermediary candidate requires multiple supporting indicators, not
        # merely having both incoming and outgoing transactions.
        fast_speed = bool(
            np.isfinite(min_forward_delay)
            and min_forward_delay <= cfg.intermediary_fast_delay_minutes
        )
        layering_support = layering_count >= 1
        fan_in_support = fan_in_24h_max >= cfg.fan_in_min_distinct_senders
        new_strong_support = bool(
            is_new_account and forwarded_volume_ratio >= 0.75
        )
        support_flags = [
            fast_speed,
            layering_support,
            fan_in_support,
            new_strong_support,
        ]
        support_count = int(sum(support_flags))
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
                "total_received": total_received,
                "total_sent": total_sent,
                "median_incoming_amount": med_in,
                "median_outgoing_amount": med_out,
                "mean_incoming_amount": mean_in,
                "mean_outgoing_amount": mean_out,
                "unique_incoming_counterparties": int(len(unique_in_parties)),
                "unique_outgoing_counterparties": int(len(unique_out_parties)),
                "unique_counterparties": int(len(unique_parties)),
                "first_tx_timestamp": pd.Timestamp(int(times_all[0])),
                "last_tx_timestamp": pd.Timestamp(int(times_all[-1])),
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

    accounts_df = pd.DataFrame(rows).sort_values("account", kind="mergesort").reset_index(drop=True)
    return accounts_df
