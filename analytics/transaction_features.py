"""Transaction-level feature engineering (deterministic, chronological).

Correctness semantics (Milestone 2A)
------------------------------------
* All arrays computed on the internal chronological copy are mapped back to
  the caller's original row order via the ``assign``/``assign_str`` helpers
  (fixes the Milestone 1 row-order bug in convenience flags).
* Self-transfers (sender == receiver) are accepted by ingestion but excluded
  from flow, forwarding, layering, fan-in, rapid-burst and baselines. They
  cannot create fictitious intermediary evidence and receive neutral defaults.
* Sequential flow features (faster forwarding, layering, chain transitions)
  require strict temporal ordering: inflows must be strictly earlier than
  outflows. Identical timestamps are treated as simultaneous activity, not
  proven sequential forwarding. Equal timestamps are ordered deterministically
  by ``transaction_id`` for non-sequential bookkeeping (e.g. new-recipient /
  first-occurrence tie-breaks).
* Forwarding uses chronological, bounded FIFO monetary matching
  (:mod:`analytics.monetary_matching`): each inflow/outflow can be matched at
  most up to its amount, preventing the same inflow from funding multiple
  outflows or the same outflow being counted against multiple inflows.
* Amount deviation uses a leave-one-out sender median baseline (current
  transaction excluded) with reduced confidence for sparse history
  (1 other outgoing transaction) and no deviation claim when no other
  outgoing transfer exists.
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


def _speed_factor(delay_minutes: float, window_hours: float) -> float:
    if not np.isfinite(delay_minutes):
        return 0.5
    if delay_minutes <= 30:
        return 1.0
    if delay_minutes <= 120:
        return 0.85
    if delay_minutes <= 360:
        return 0.7
    if delay_minutes <= window_hours * 60:
        return 0.5
    return 0.4


def _prefix_sum(values: np.ndarray) -> np.ndarray:
    out = np.zeros(len(values) + 1, dtype=float)
    if len(values):
        out[1:] = np.cumsum(values, dtype=float)
    return out


def calculate_transaction_features(
    df: pd.DataFrame,
    config: AnalysisConfig | None = None,
    matching: MonetaryMatchingResult | None = None,
) -> pd.DataFrame:
    """Return a copy of ``df`` with all transaction-level features added."""

    cfg = config or DEFAULT_CONFIG
    if len(df) == 0:
        return df.copy()

    work = df.reset_index(drop=True).copy()
    n = len(work)
    order = work.sort_values(
        ["timestamp", "transaction_id"], kind="mergesort"
    ).index.to_numpy()
    sorted_df = work.loc[order].reset_index(drop=True)

    senders = sorted_df["sender_account"].astype(str).to_numpy()
    receivers = sorted_df["receiver_account"].astype(str).to_numpy()
    amounts = sorted_df["amount"].to_numpy(dtype=float)
    ts = sorted_df["timestamp"].astype("int64").to_numpy(dtype=np.int64)
    tx_ids = sorted_df["transaction_id"].astype(str).to_numpy()
    dt = pd.to_datetime(sorted_df["timestamp"])
    hours = dt.dt.hour.to_numpy()
    minutes = dt.dt.minute.to_numpy().astype(float) + dt.dt.second.to_numpy().astype(float) / 60.0
    minute_of_day = hours.astype(float) * 60.0 + minutes
    self_mask = senders == receivers
    flow_positions = np.where(~self_mask)[0]

    out = work.copy()

    def assign(column: str, values: Any) -> None:
        series = pd.Series(values, index=order)
        out[column] = series.reindex(out.index).to_numpy()

    def assign_str(column: str, values: list) -> None:
        series = pd.Series(values, index=order, dtype="object")
        out[column] = series.reindex(out.index).to_numpy()

    # ------------------------------------------------------------------
    # Positions / baselines (non-self flow transactions only)
    # ------------------------------------------------------------------
    sender_positions: dict[str, list[int]] = defaultdict(list)
    receiver_positions: dict[str, list[int]] = defaultdict(list)
    for pos in flow_positions:
        sender_positions[senders[pos]].append(int(pos))
        receiver_positions[receivers[pos]].append(int(pos))

    sender_out_count = np.zeros(n, dtype=int)
    sender_prior_history = np.zeros(n, dtype=int)
    sender_historical_prior_count = np.zeros(n, dtype=int)
    sender_median = np.full(n, np.nan, dtype=float)
    sender_prior_median = np.full(n, np.nan, dtype=float)
    baseline_confidence = np.zeros(n, dtype=float)
    amount_deviation_ratio = np.ones(n, dtype=float)
    amount_deviation_ratio_prior = np.ones(n, dtype=float)

    for sender, positions in sender_positions.items():
        pos_arr = np.asarray(positions, dtype=int)
        vals = amounts[pos_arr]
        count = len(pos_arr)
        sender_out_count[pos_arr] = count
        for j, pos in enumerate(pos_arr):
            # Leave-one-out median: current transaction excluded so the
            # sender's own outlier cannot inflate its own baseline.
            others = np.delete(vals, j)
            n_other = len(others)
            sender_prior_history[pos] = n_other
            # Historical baseline: strictly earlier outgoing transfers only.
            prior_vals = vals[:j]
            sender_historical_prior_count[pos] = int(len(prior_vals))
            if len(prior_vals) > 0:
                prior_med = float(np.median(prior_vals))
                sender_prior_median[pos] = prior_med
                if prior_med > 0:
                    amount_deviation_ratio_prior[pos] = float(vals[j] / prior_med)
            if n_other == 0:
                sender_median[pos] = np.nan
                baseline_confidence[pos] = 0.0
                amount_deviation_ratio[pos] = 1.0
                continue
            med = float(np.median(others))
            sender_median[pos] = med
            amount_deviation_ratio[pos] = float(vals[j] / med) if med > 0 else 1.0
            baseline_confidence[pos] = (
                1.0
                if n_other >= cfg.amount_baseline_full_history_min
                else float(cfg.amount_baseline_single_history_confidence)
            )

    # Nighttime window with documented 24-hour endpoint support.
    start_h = int(cfg.night_start_hour)
    end_h = int(cfg.night_end_hour)
    if start_h == 0 and end_h >= 24:
        is_night = np.ones(n, dtype=bool)
    elif start_h < end_h:
        is_night = (hours >= start_h) & (hours < min(end_h, 24))
    elif start_h > end_h:
        is_night = (hours >= start_h) | (hours < end_h)
    else:
        is_night = np.zeros(n, dtype=bool)
    is_night = is_night & (~self_mask)

    # ------------------------------------------------------------------
    # Rapid outgoing activity (non-self flows; closed trailing window)
    # ------------------------------------------------------------------
    rapid_window_ns = int(cfg.rapid_window_minutes * _NS_PER_MINUTE)
    rapid_count = np.zeros(n, dtype=int)
    rapid_amount = np.zeros(n, dtype=float)
    for sender, positions in sender_positions.items():
        pos_arr = np.asarray(positions, dtype=int)
        times = ts[pos_arr]
        vals = amounts[pos_arr]
        prefix = _prefix_sum(vals)
        for j, pos in enumerate(pos_arr):
            t = times[j]
            lo = int(np.searchsorted(times, t - rapid_window_ns, side="left"))
            hi = int(np.searchsorted(times, t, side="right"))
            rapid_count[pos] = hi - lo
            rapid_amount[pos] = prefix[hi] - prefix[lo]

    # ------------------------------------------------------------------
    # Chronological new-recipient + sender historical novelty rate
    # ------------------------------------------------------------------
    is_new_recipient = np.zeros(n, dtype=bool)
    new_recipient_prior_count = np.zeros(n, dtype=int)
    sender_prior_outgoing_count = np.zeros(n, dtype=int)
    sender_prior_new_recipient_rate = np.zeros(n, dtype=float)
    hours_since_last_to_recipient = np.full(n, np.nan, dtype=float)
    for sender, positions in sender_positions.items():
        seen_counts: Counter[str] = Counter()
        last_ts: dict[str, int] = {}
        prior_total = 0
        prior_new_count = 0
        for pos in positions:
            rec = receivers[pos]
            prior = seen_counts.get(rec, 0)
            sender_prior_outgoing_count[pos] = prior_total
            sender_prior_new_recipient_rate[pos] = (
                prior_new_count / prior_total if prior_total > 0 else 0.0
            )
            new_recipient_prior_count[pos] = prior
            if prior == 0:
                is_new_recipient[pos] = True
                prior_new_count += 1
            else:
                hours_since_last_to_recipient[pos] = (ts[pos] - last_ts[rec]) / _NS_PER_HOUR
            seen_counts[rec] += 1
            last_ts[rec] = ts[pos]
            prior_total += 1

    # ------------------------------------------------------------------
    # FIFO monetary matching for forwarding (strict chronological)
    # ------------------------------------------------------------------
    if matching is None:
        matching = match_account_flows(work, cfg.fast_forward_window_hours)
    ff_window_ns = int(cfg.fast_forward_window_hours * _NS_PER_HOUR)

    # Per-account incoming/outgoing index arrays for strict temporal windows.
    out_index: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = {}
    for acct, positions in sender_positions.items():
        pos_arr = np.asarray(positions, dtype=int)
        out_index[acct] = (ts[pos_arr], amounts[pos_arr], _prefix_sum(amounts[pos_arr]), tx_ids[pos_arr])
    in_index: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = {}
    for acct, positions in receiver_positions.items():
        pos_arr = np.asarray(positions, dtype=int)
        in_index[acct] = (ts[pos_arr], amounts[pos_arr], _prefix_sum(amounts[pos_arr]), tx_ids[pos_arr])

    recent_inflow_total = np.zeros(n, dtype=float)
    recent_inflow_gap = np.full(n, np.nan, dtype=float)
    recent_inflow_coverage = np.zeros(n, dtype=float)
    recent_inflow_share = np.zeros(n, dtype=float)
    matched_inflow_amount = np.zeros(n, dtype=float)
    matched_inflow_lot_total = np.zeros(n, dtype=float)
    matched_inflow_sender_count = np.zeros(n, dtype=int)
    sender_ff_severity = np.zeros(n, dtype=float)
    receiver_forwarded_amount = np.zeros(n, dtype=float)
    receiver_forwarded_ratio = np.zeros(n, dtype=float)
    receiver_forward_delay = np.full(n, np.nan, dtype=float)
    receiver_ff_severity = np.zeros(n, dtype=float)
    ff_direction = [""] * n
    ff_related_ids = [[] for _ in range(n)]

    for pos in range(n):
        if self_mask[pos]:
            continue
        t = int(ts[pos])
        sender = senders[pos]
        receiver = receivers[pos]
        amt = float(amounts[pos])
        tx_id = tx_ids[pos]

        # Sender-side recent inflow context (strictly earlier, excluding self).
        if sender in in_index:
            in_ts, in_vals, in_prefix, _ = in_index[sender]
            lo = int(np.searchsorted(in_ts, t - ff_window_ns, side="left"))
            hi = int(np.searchsorted(in_ts, t, side="left"))  # strict < t
            if hi > lo:
                total_in = float(in_prefix[hi] - in_prefix[lo])
                recent_inflow_total[pos] = total_in
                recent_inflow_gap[pos] = max(0.0, (t - int(in_ts[hi - 1])) / _NS_PER_MINUTE)

        # Sender-side forwarding from bounded FIFO allocations.
        matches_out = matching.outgoing_matches.get(tx_id, [])
        if matches_out:
            ff_related_ids[pos].extend(
                sorted({str(m.incoming_tx_id) for m in matches_out})
            )
            matched = float(sum(m.matched_amount for m in matches_out))
            lot_amounts: dict[str, float] = {}
            for m in matches_out:
                lot_amounts[m.incoming_tx_id] = float(m.incoming_amount)
            lot_total = float(sum(lot_amounts.values()))
            latest_in_time = max(int(m.incoming_time.value) for m in matches_out)
            gap_minutes = max(0.0, (t - latest_in_time) / _NS_PER_MINUTE)
            coverage = min(1.0, matched / amt) if amt > 0 else 0.0
            share = min(1.0, matched / lot_total) if lot_total > 0 else 0.0
            matched_inflow_amount[pos] = matched
            matched_inflow_lot_total[pos] = lot_total
            matched_inflow_sender_count[pos] = len({m.incoming_tx_id for m in matches_out})
            recent_inflow_coverage[pos] = coverage
            recent_inflow_share[pos] = share
            if (
                coverage >= cfg.fast_forward_min_ratio
                and share >= cfg.fast_forward_min_ratio
            ):
                strength = min(coverage, share)
                sender_ff_severity[pos] = strength * _speed_factor(
                    gap_minutes, cfg.fast_forward_window_hours
                )

        # Receiver-side forwarding from bounded FIFO allocations.
        matches_in = matching.incoming_matches.get(tx_id, [])
        if matches_in:
            ff_related_ids[pos].extend(
                sorted({str(m.outgoing_tx_id) for m in matches_in})
            )
            forwarded = float(sum(m.matched_amount for m in matches_in))
            receiver_forwarded_amount[pos] = min(forwarded, amt)
            if amt > 0:
                ratio = min(1.0, forwarded / amt)
                receiver_forwarded_ratio[pos] = ratio
                delay_minutes = min(float(m.delay_minutes) for m in matches_in)
                receiver_forward_delay[pos] = max(0.0, delay_minutes)
                if ratio >= cfg.fast_forward_min_ratio:
                    receiver_ff_severity[pos] = ratio * _speed_factor(
                        delay_minutes, cfg.fast_forward_window_hours
                    )

        s_ff = sender_ff_severity[pos]
        r_ff = receiver_ff_severity[pos]
        if s_ff > 0 and r_ff > 0:
            ff_direction[pos] = "both"
        elif s_ff >= r_ff and s_ff > 0:
            ff_direction[pos] = "sender_forwarded_recent_inflow"
        elif r_ff > 0:
            ff_direction[pos] = "receiver_forwarded_within_window"

    fast_forward_severity = np.maximum(sender_ff_severity, receiver_ff_severity)

    # ------------------------------------------------------------------
    # Original feature: layering amount similarity (strict temporal windows)
    # ------------------------------------------------------------------
    layer_window_ns = int(cfg.layering_window_hours * _NS_PER_HOUR)
    max_diff = float(cfg.layering_max_relative_diff)
    lay_forward_diff = np.full(n, np.nan, dtype=float)
    lay_backward_diff = np.full(n, np.nan, dtype=float)
    lay_forward_tx = [""] * n
    lay_backward_tx = [""] * n
    lay_forward_sev = np.zeros(n, dtype=float)
    lay_backward_sev = np.zeros(n, dtype=float)
    lay_direction = [""] * n

    def _layer_severity(diff: float) -> float:
        if not np.isfinite(diff) or max_diff <= 0 or diff > max_diff:
            return 0.0
        return float(1.0 - 0.3 * (diff / max_diff))

    for pos in flow_positions:
        pos = int(pos)
        t = int(ts[pos])
        amt = float(amounts[pos])
        sender = senders[pos]
        receiver = receivers[pos]
        # Forward: receiver outgoing strictly after t, within window.
        if receiver in out_index:
            out_ts, out_vals, _p, out_tx = out_index[receiver]
            lo = int(np.searchsorted(out_ts, t, side="right"))
            hi = int(np.searchsorted(out_ts, t + layer_window_ns, side="right"))
            if hi > lo:
                candidates = out_vals[lo:hi]
                denom = np.maximum(amt, candidates)
                denom = np.where(denom <= 0, 1.0, denom)
                diffs = np.abs(amt - candidates) / denom
                best_local = int(np.argmin(diffs))
                best_diff = float(diffs[best_local])
                if best_diff <= max_diff:
                    lay_forward_diff[pos] = best_diff
                    lay_forward_tx[pos] = str(out_tx[lo + best_local])
                    lay_forward_sev[pos] = _layer_severity(best_diff)
        # Backward: sender incoming strictly before t, within window.
        if sender in in_index:
            in_ts, in_vals, _p, in_tx = in_index[sender]
            lo = int(np.searchsorted(in_ts, t - layer_window_ns, side="left"))
            hi = int(np.searchsorted(in_ts, t, side="left"))
            if hi > lo:
                candidates = in_vals[lo:hi]
                denom = np.maximum(amt, candidates)
                denom = np.where(denom <= 0, 1.0, denom)
                diffs = np.abs(amt - candidates) / denom
                best_local = int(np.argmin(diffs))
                best_diff = float(diffs[best_local])
                if best_diff <= max_diff:
                    lay_backward_diff[pos] = best_diff
                    lay_backward_tx[pos] = str(in_tx[lo + best_local])
                    lay_backward_sev[pos] = _layer_severity(best_diff)

    layering_severity = np.maximum(lay_forward_sev, lay_backward_sev)
    for pos in range(n):
        fwd = lay_forward_sev[pos] > 0
        bwd = lay_backward_sev[pos] > 0
        if fwd and bwd:
            lay_direction[pos] = "both"
        elif fwd:
            lay_direction[pos] = "forward"
        elif bwd:
            lay_direction[pos] = "backward"

    # ------------------------------------------------------------------
    # Original feature: coordinated fan-in (distinct non-self senders)
    # ------------------------------------------------------------------
    fan_window_ns = int(cfg.fan_in_window_hours * _NS_PER_HOUR)
    min_senders = int(cfg.fan_in_min_distinct_senders)
    receiver_distinct_senders = np.zeros(n, dtype=int)
    receiver_window_inflow_total = np.zeros(n, dtype=float)
    coordinated_fanin_severity = np.zeros(n, dtype=float)

    for receiver, positions in receiver_positions.items():
        pos_arr = np.asarray(positions, dtype=int)
        times = ts[pos_arr]
        vals = amounts[pos_arr]
        prefix = _prefix_sum(vals)
        sender_arr = senders[pos_arr]
        for j, pos in enumerate(pos_arr):
            t = times[j]
            lo = int(np.searchsorted(times, t - fan_window_ns, side="left"))
            hi = int(np.searchsorted(times, t, side="right"))
            distinct = len(set(sender_arr[lo:hi].tolist()))
            receiver_distinct_senders[pos] = distinct
            receiver_window_inflow_total[pos] = float(prefix[hi] - prefix[lo])
            if distinct >= min_senders:
                coordinated_fanin_severity[pos] = min(
                    1.0, 0.5 + 0.25 * (distinct - min_senders)
                )

    # ------------------------------------------------------------------
    # Assign every feature via index-safe mapping
    # ------------------------------------------------------------------
    assign("sender_outgoing_count", sender_out_count)
    assign("sender_prior_history_count", sender_prior_history)
    assign("sender_historical_prior_count", sender_historical_prior_count)
    assign("sender_median_outgoing_amount", sender_median)
    assign("sender_prior_median_outgoing_amount", sender_prior_median)
    assign("sender_baseline_confidence", baseline_confidence)
    assign("amount_deviation_ratio", amount_deviation_ratio)
    assign("amount_deviation_ratio_prior", amount_deviation_ratio_prior)
    assign_str(
        "amount_baseline_method",
        [
            "leave_one_out_median_full"
            if conf >= 1.0
            else (
                "leave_one_out_median_single_history"
                if conf > 0
                else "no_other_outgoing_history"
            )
            for conf in baseline_confidence
        ],
    )
    assign("hour", hours)
    assign("minute_of_day", minute_of_day)
    assign("is_nighttime", is_night)
    assign("rapid_outgoing_count_window", rapid_count)
    assign("rapid_outgoing_amount_window", rapid_amount)
    assign("is_new_recipient", is_new_recipient)
    assign("new_recipient_prior_count", new_recipient_prior_count)
    assign("sender_prior_outgoing_count", sender_prior_outgoing_count)
    assign("sender_prior_new_recipient_rate", sender_prior_new_recipient_rate)
    assign("hours_since_last_to_recipient", hours_since_last_to_recipient)
    assign("recent_inflow_total", recent_inflow_total)
    assign("recent_inflow_latest_gap_minutes", recent_inflow_gap)
    assign("recent_inflow_coverage", recent_inflow_coverage)
    assign("recent_inflow_share", recent_inflow_share)
    assign("matched_inflow_amount", matched_inflow_amount)
    assign("matched_inflow_lot_total", matched_inflow_lot_total)
    assign("matched_inflow_sender_count", matched_inflow_sender_count)
    assign("sender_fast_forward_severity", sender_ff_severity)
    assign("receiver_forwarded_amount", receiver_forwarded_amount)
    assign("receiver_forwarded_ratio", receiver_forwarded_ratio)
    assign("receiver_forward_first_delay_minutes", receiver_forward_delay)
    assign("receiver_fast_forward_severity", receiver_ff_severity)
    assign("fast_forward_severity", fast_forward_severity)
    assign_str("fast_forward_direction", ff_direction)
    assign_str(
        "fast_forward_matched_tx_ids",
        [";".join(sorted(set(ids))) for ids in ff_related_ids],
    )
    assign("layering_forward_diff", lay_forward_diff)
    assign("layering_backward_diff", lay_backward_diff)
    assign_str("layering_forward_matched_tx", lay_forward_tx)
    assign_str("layering_backward_matched_tx", lay_backward_tx)
    assign("layering_similarity_severity", layering_severity)
    assign_str("layering_similarity_direction", lay_direction)
    assign("receiver_distinct_senders_window", receiver_distinct_senders)
    assign("receiver_window_inflow_total", receiver_window_inflow_total)
    assign("coordinated_fanin_severity", coordinated_fanin_severity)

    # Convenience flags MUST be assigned through the index-safe helper too.
    assign("is_self_transfer", self_mask)
    assign("is_fast_forward", fast_forward_severity > 0)
    assign("is_funded_forward", sender_ff_severity > 0)
    assign("is_receiver_forwarded", receiver_ff_severity > 0)
    assign("is_layering_match", layering_severity > 0)
    assign("is_coordinated_fanin", coordinated_fanin_severity > 0)
    for col in (
        "is_self_transfer", "is_fast_forward", "is_funded_forward",
        "is_receiver_forwarded", "is_layering_match", "is_coordinated_fanin",
        "is_nighttime", "is_new_recipient",
    ):
        out[col] = out[col].astype(bool)
    return out
