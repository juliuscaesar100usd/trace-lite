"""Transaction-level feature engineering (deterministic, chronological).

Feature definitions
-------------------
amount_deviation_ratio
    ``amount / sender_median_outgoing_amount`` where the median is the
    sender's robust outgoing baseline over the dataset. For senders with only
    one outgoing transaction the ratio is set to ``1.0`` (no baseline exists,
    so no deviation is claimed).

is_nighttime
    True when the transaction hour falls inside the configured nighttime
    window ``[night_start_hour, night_end_hour)``. Supporting indicator only.

rapid_outgoing_count_window / rapid_outgoing_amount_window
    Number and total amount of the sender's outgoing transactions whose
    timestamp lies in the closed interval ``[t - window, t]``.

is_new_recipient
    Computed chronologically per sender sorted by ``(timestamp,
    transaction_id)``. A recipient is new if the sender had no *earlier*
    outgoing transfer to it. Future transfers are never examined.

fast_forward_severity
    Combines two complementary views:
    * sender side: an outgoing transfer is largely covered by the sender's
      incoming transfers in the preceding window (coverage >= 50%);
    * receiver side: the receiver forwards at least 50% of the incoming
      amount within the following window.
    Speed factor rewards faster forwarding. Both views use max(), never sum,
    so the same event is not double-counted.

layering_similarity_severity (ORIGINAL FEATURE)
    Looks at adjacent hops within the temporal window and checks whether the
    transferred amount is preserved with a relative difference of at most
    ``layering_max_relative_diff`` (default 10%). Near-identical amounts
    passed onward are a distinct signal from "how much was forwarded":
    a pass-through can split or skim heavily; layering specifically detects
    amount preservation across hops.

coordinated_fanin_severity (ORIGINAL FEATURE)
    For each incoming transfer to a receiver, counts the distinct senders
    that transferred to that receiver within the preceding window ending at
    the transaction time. Three or more distinct senders in the window is a
    coordinated collection/fan-in pattern, distinct from ordinary sender-side
    burst activity.
"""

from __future__ import annotations

from collections import Counter, defaultdict

import numpy as np
import pandas as pd

from core.config import AnalysisConfig, DEFAULT_CONFIG

_NS_PER_MINUTE = 60_000_000_000
_NS_PER_HOUR = 60 * _NS_PER_MINUTE


def _speed_factor(delay_minutes: float, window_hours: float) -> float:
    """Convert forwarding delay into a 0..1 speed factor."""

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
    df: pd.DataFrame, config: AnalysisConfig | None = None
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
    hours = pd.to_datetime(sorted_df["timestamp"]).dt.hour.to_numpy()
    minutes = (
        pd.to_datetime(sorted_df["timestamp"]).dt.minute.to_numpy().astype(float)
        + pd.to_datetime(sorted_df["timestamp"]).dt.second.to_numpy().astype(float) / 60.0
    )
    minute_of_day = hours.astype(float) * 60.0 + minutes

    out = work.copy()

    def assign(column: str, values: np.ndarray) -> None:
        series = pd.Series(values, index=order)
        out[column] = series.reindex(out.index).to_numpy()

    def assign_str(column: str, values: list) -> None:
        series = pd.Series(values, index=order, dtype="object")
        out[column] = series.reindex(out.index).to_numpy()

    # ------------------------------------------------------------------
    # Basic baselines
    # ------------------------------------------------------------------
    sender_positions: dict[str, list[int]] = defaultdict(list)
    receiver_positions: dict[str, list[int]] = defaultdict(list)
    for pos in range(n):
        sender_positions[senders[pos]].append(pos)
        receiver_positions[receivers[pos]].append(pos)

    sender_out_count = np.zeros(n, dtype=int)
    sender_median = np.zeros(n, dtype=float)
    for sender, positions in sender_positions.items():
        pos_arr = np.asarray(positions, dtype=int)
        vals = amounts[pos_arr]
        med = float(np.median(vals))
        sender_out_count[pos_arr] = len(pos_arr)
        sender_median[pos_arr] = med
    amount_deviation_ratio = np.ones(n, dtype=float)
    valid_base = (sender_out_count >= 2) & (sender_median > 0)
    amount_deviation_ratio[valid_base] = amounts[valid_base] / sender_median[valid_base]

    start_h = int(cfg.night_start_hour) % 24
    end_h = int(cfg.night_end_hour) % 24
    if start_h <= end_h:
        is_night = (hours >= start_h) & (hours < end_h)
    else:
        is_night = (hours >= start_h) | (hours < end_h)

    # ------------------------------------------------------------------
    # Rapid outgoing activity (sender rolling trailing window)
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
    # Chronological new-recipient feature
    # ------------------------------------------------------------------
    is_new_recipient = np.zeros(n, dtype=bool)
    new_recipient_prior_count = np.zeros(n, dtype=int)
    sender_prior_outgoing_count = np.zeros(n, dtype=int)
    hours_since_last_to_recipient = np.full(n, np.nan, dtype=float)
    for sender, positions in sender_positions.items():
        seen_counts: Counter[str] = Counter()
        last_ts: dict[str, int] = {}
        for prior_idx, pos in enumerate(positions):
            rec = receivers[pos]
            prior = seen_counts.get(rec, 0)
            sender_prior_outgoing_count[pos] = prior_idx
            new_recipient_prior_count[pos] = prior
            if prior == 0:
                is_new_recipient[pos] = True
            else:
                hours_since_last_to_recipient[pos] = (
                    ts[pos] - last_ts[rec]
                ) / _NS_PER_HOUR
            seen_counts[rec] += 1
            last_ts[rec] = ts[pos]

    # ------------------------------------------------------------------
    # Index structures for windows
    # ------------------------------------------------------------------
    out_index: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = {}
    for acct, positions in sender_positions.items():
        pos_arr = np.asarray(positions, dtype=int)
        out_index[acct] = (
            ts[pos_arr],
            amounts[pos_arr],
            _prefix_sum(amounts[pos_arr]),
            tx_ids[pos_arr],
        )
    in_index: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = {}
    for acct, positions in receiver_positions.items():
        pos_arr = np.asarray(positions, dtype=int)
        in_index[acct] = (
            ts[pos_arr],
            amounts[pos_arr],
            _prefix_sum(amounts[pos_arr]),
            tx_ids[pos_arr],
        )

    ff_window_ns = int(cfg.fast_forward_window_hours * _NS_PER_HOUR)
    recent_inflow_total = np.zeros(n, dtype=float)
    recent_inflow_gap = np.full(n, np.nan, dtype=float)
    recent_inflow_coverage = np.zeros(n, dtype=float)
    sender_ff_severity = np.zeros(n, dtype=float)
    receiver_forwarded_amount = np.zeros(n, dtype=float)
    receiver_forwarded_ratio = np.zeros(n, dtype=float)
    receiver_forward_delay = np.full(n, np.nan, dtype=float)
    receiver_ff_severity = np.zeros(n, dtype=float)
    ff_direction = [""] * n

    for pos in range(n):
        t = ts[pos]
        sender = senders[pos]
        receiver = receivers[pos]
        amt = amounts[pos]

        # Sender side: recent inflows preceding this outgoing transfer.
        if sender in in_index:
            in_ts, in_vals, in_prefix, _ = in_index[sender]
            lo = int(np.searchsorted(in_ts, t - ff_window_ns, side="left"))
            hi = int(np.searchsorted(in_ts, t, side="right"))
            total_in = float(in_prefix[hi] - in_prefix[lo])
            recent_inflow_total[pos] = total_in
            if hi > lo:
                latest_in = int(in_ts[hi - 1])
                gap_minutes = max(0.0, (t - latest_in) / _NS_PER_MINUTE)
                recent_inflow_gap[pos] = gap_minutes
                if amt > 0 and total_in > 0:
                    coverage = min(1.0, total_in / amt)
                    forward_share = min(1.0, amt / total_in)
                    recent_inflow_coverage[pos] = coverage
                    # The outgoing transfer must both be largely covered by
                    # recent inflows AND represent a substantial portion of
                    # those inflows (>= min_ratio); otherwise a small payment
                    # shortly after a large receipt would be mislabelled as
                    # forwarding.
                    if (
                        coverage >= cfg.fast_forward_min_ratio
                        and forward_share >= cfg.fast_forward_min_ratio
                    ):
                        strength = min(coverage, forward_share)
                        sender_ff_severity[pos] = strength * _speed_factor(
                            gap_minutes, cfg.fast_forward_window_hours
                        )

        # Receiver side: outgoing transfers following this incoming transfer.
        if receiver in out_index:
            out_ts, out_vals, out_prefix, _ = out_index[receiver]
            lo = int(np.searchsorted(out_ts, t, side="left"))
            hi = int(np.searchsorted(out_ts, t + ff_window_ns, side="right"))
            forwarded = float(out_prefix[hi] - out_prefix[lo])
            receiver_forwarded_amount[pos] = forwarded
            if forwarded > 0 and amt > 0:
                ratio = min(1.0, forwarded / amt)
                receiver_forwarded_ratio[pos] = ratio
                delay_minutes = max(0.0, (int(out_ts[lo]) - t) / _NS_PER_MINUTE)
                receiver_forward_delay[pos] = delay_minutes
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
    # Original feature: layering amount similarity across adjacent hops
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
        # 0% difference -> 1.0; at the 10% threshold -> 0.7.
        return float(1.0 - 0.3 * (diff / max_diff))

    for pos in range(n):
        t = ts[pos]
        amt = amounts[pos]
        sender = senders[pos]
        receiver = receivers[pos]

        # Forward: receiver's outgoing transfer in the following window.
        if receiver in out_index:
            out_ts, out_vals, _p, out_tx = out_index[receiver]
            lo = int(np.searchsorted(out_ts, t, side="left"))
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

        # Backward: sender's incoming transfer in the preceding window.
        if sender in in_index:
            in_ts, in_vals, _p, in_tx = in_index[sender]
            lo = int(np.searchsorted(in_ts, t - layer_window_ns, side="left"))
            hi = int(np.searchsorted(in_ts, t, side="right"))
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
    # Original feature: coordinated fan-in on the receiver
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
    # Assign all features back to original row order
    # ------------------------------------------------------------------
    assign("sender_outgoing_count", sender_out_count)
    assign("sender_median_outgoing_amount", sender_median)
    assign("amount_deviation_ratio", amount_deviation_ratio)
    assign("hour", hours)
    assign("minute_of_day", minute_of_day)
    assign("is_nighttime", is_night)
    assign("rapid_outgoing_count_window", rapid_count)
    assign("rapid_outgoing_amount_window", rapid_amount)
    assign("is_new_recipient", is_new_recipient)
    assign("new_recipient_prior_count", new_recipient_prior_count)
    assign("sender_prior_outgoing_count", sender_prior_outgoing_count)
    assign("hours_since_last_to_recipient", hours_since_last_to_recipient)
    assign("recent_inflow_total", recent_inflow_total)
    assign("recent_inflow_latest_gap_minutes", recent_inflow_gap)
    assign("recent_inflow_coverage", recent_inflow_coverage)
    assign("sender_fast_forward_severity", sender_ff_severity)
    assign("receiver_forwarded_amount", receiver_forwarded_amount)
    assign("receiver_forwarded_ratio", receiver_forwarded_ratio)
    assign("receiver_forward_first_delay_minutes", receiver_forward_delay)
    assign("receiver_fast_forward_severity", receiver_ff_severity)
    assign("fast_forward_severity", fast_forward_severity)
    assign_str("fast_forward_direction", ff_direction)
    assign("layering_forward_diff", lay_forward_diff)
    assign("layering_backward_diff", lay_backward_diff)
    assign_str("layering_forward_matched_tx", lay_forward_tx)
    assign_str("layering_backward_matched_tx", lay_backward_tx)
    assign("layering_similarity_severity", layering_severity)
    assign_str("layering_similarity_direction", lay_direction)
    assign("receiver_distinct_senders_window", receiver_distinct_senders)
    assign("receiver_window_inflow_total", receiver_window_inflow_total)
    assign("coordinated_fanin_severity", coordinated_fanin_severity)

    # Convenience flags mirroring requirement wording.
    out["is_fast_forward"] = fast_forward_severity > 0
    out["is_funded_forward"] = sender_ff_severity > 0
    out["is_receiver_forwarded"] = receiver_ff_severity > 0
    out["is_layering_match"] = layering_severity > 0
    out["is_coordinated_fanin"] = coordinated_fanin_severity > 0
    return out
