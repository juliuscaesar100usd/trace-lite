"""Deterministic, evidence-backed explanations for transactions and accounts.

Explanations are generated from computed indicator evidence only; they never
invent facts, never claim confirmed fraud and never use accusatory language.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

from core.config import AnalysisConfig, DEFAULT_CONFIG
from core.constants import MAX_REASON_COUNT


def format_kzt(value: Any) -> str:
    try:
        return f"{float(value):,.0f} KZT"
    except (TypeError, ValueError):
        return "n/a KZT"


def _fmt_minutes(value: Any) -> str:
    try:
        minutes = float(value)
    except (TypeError, ValueError):
        return "an unknown time"
    if minutes < 60:
        return f"{minutes:.0f} minutes"
    if minutes < 1440:
        return f"{minutes / 60.0:.1f} hours"
    return f"{minutes / 1440.0:.1f} days"


def _fmt_pct(value: Any, digits: int = 0) -> str:
    try:
        return f"{float(value) * 100.0:.{digits}f}%"
    except (TypeError, ValueError):
        return "n/a%"


def _transaction_reason(
    feature: str,
    ind: dict[str, Any],
    row: pd.Series,
    amount_by_tx: dict[str, float],
    config: AnalysisConfig,
) -> str:
    ev = ind.get("evidence", {})
    if feature == "amount_deviation":
        ratio = ev.get("deviation_ratio") or 0.0
        return (
            f"Transfer amount ({format_kzt(ev.get('transaction_amount'))}) is "
            f"approximately {float(ratio):.1f} times the sender's median outgoing "
            f"amount ({format_kzt(ev.get('sender_median_outgoing_amount'))}; "
            f"threshold {float(ev.get('threshold_ratio') or config.amount_deviation_min_ratio):.1f}x)."
        )
    if feature == "nighttime_activity":
        hour = int(ev.get("hour") or 0)
        minute = int(float(ev.get("minute_of_day") or 0) % 60)
        start = int(ev.get("night_start_hour", config.night_start_hour))
        end = int(ev.get("night_end_hour", config.night_end_hour))
        return (
            f"Transaction occurred at {hour:02d}:{minute:02d}, inside the configured "
            f"nighttime window ({start:02d}:00-{end:02d}:00); this is a supporting "
            f"indicator only and requires review alongside other evidence."
        )
    if feature == "rapid_outgoing":
        return (
            f"Sender made {int(ev.get('sender_outgoing_count_window') or 0)} outgoing "
            f"transfers totaling {format_kzt(ev.get('sender_outgoing_amount_window'))} "
            f"within a {int(ev.get('window_minutes') or config.rapid_window_minutes)}-minute "
            f"window around this transaction (threshold: "
            f"{int(ev.get('threshold_count') or config.rapid_min_transactions)} transfers)."
        )
    if feature == "new_recipient":
        receiver = ev.get("receiver_account", "unknown")
        prior_out = int(ev.get("sender_prior_outgoing_transactions") or 0)
        if prior_out == 0:
            return (
                f"Recipient {receiver} is new to this sender; this is the sender's "
                f"first observed outgoing transfer in the dataset."
            )
        return (
            f"Recipient {receiver} is new to this sender: no prior outgoing transfer "
            f"to this account among the sender's {prior_out} earlier outgoing "
            f"transaction(s)."
        )
    if feature == "fast_forwarding":
        direction = str(ev.get("direction") or "")
        window = float(ev.get("window_hours") or config.fast_forward_window_hours)
        parts = []
        if direction in {"sender_forwarded_recent_inflow", "both"}:
            gap = ev.get("sender_latest_inflow_gap_minutes")
            total_in = ev.get("sender_recent_inflow_total")
            coverage = ev.get("sender_recent_inflow_coverage")
            parts.append(
                f"possible rapid forwarding after receipt: the sender received "
                f"{format_kzt(total_in)} in recent inflows and this transfer "
                f"({format_kzt(ev.get('transaction_amount', row.get('amount')))}) "
                f"followed {_fmt_minutes(gap)} later (recent inflow coverage "
                f"{_fmt_pct(coverage)}; window {window:g}h)"
            )
        if direction in {"receiver_forwarded_within_window", "both"}:
            forwarded = ev.get("receiver_forwarded_amount")
            ratio = ev.get("receiver_forwarded_ratio")
            delay = ev.get("receiver_first_forward_delay_minutes")
            parts.append(
                f"possible rapid pass-through: the receiver forwarded "
                f"{format_kzt(forwarded)} ({_fmt_pct(ratio)} of this transfer) "
                f"within {_fmt_minutes(delay)} (window {window:g}h)"
            )
        if not parts:
            parts.append(
                "possible rapid forwarding of funds shortly after receipt within "
                f"a {window:g}-hour window"
            )
        return "Possible intermediary behavior — " + "; ".join(parts) + "."
    if feature == "layering_similarity":
        direction = str(ev.get("direction") or "")
        matched_id = (
            ev.get("forward_matched_transaction_id")
            if direction in {"forward", "both"}
            else ev.get("backward_matched_transaction_id")
        )
        diff = (
            ev.get("forward_relative_difference")
            if direction in {"forward", "both"}
            else ev.get("backward_relative_difference")
        )
        matched_amount = amount_by_tx.get(str(matched_id))
        matched_text = (
            f"matched transfer {matched_id}"
            if matched_amount is None
            else f"matched transfer {matched_id} ({format_kzt(matched_amount)})"
        )
        return (
            f"Near-identical amount layering: this transfer's amount "
            f"({format_kzt(row.get('amount'))}) differs by only "
            f"{_fmt_pct(diff, 1)} from {matched_text} on the adjacent hop within "
            f"the configured {float(ev.get('window_hours') or config.layering_window_hours):g}-hour "
            f"window (threshold {_fmt_pct(ev.get('max_allowed_relative_difference'), 0)})."
        )
    if feature == "coordinated_fanin":
        return (
            f"Coordinated fan-in: receiver {ev.get('receiver_account', 'unknown')} "
            f"received transfers from {int(ev.get('distinct_senders_in_window') or 0)} "
            f"distinct senders totaling {format_kzt(ev.get('window_inflow_total'))} "
            f"within {float(ev.get('window_hours') or config.fan_in_window_hours):g} "
            f"hours up to this transaction (threshold: "
            f"{int(ev.get('threshold_distinct_senders') or config.fan_in_min_distinct_senders)} senders)."
        )
    return f"Anomaly indicator '{feature}' was triggered and requires further review."


def _account_reason(feature: str, ind: dict[str, Any], row: pd.Series, config: AnalysisConfig) -> str:
    ev = ind.get("evidence", {})
    if feature == "intermediary_behavior":
        ratio = ev.get("forwarded_volume_ratio")
        matched = ev.get("forwarded_matched_amount")
        avg_delay = ev.get("avg_forward_delay_minutes")
        min_delay = ev.get("min_forward_delay_minutes")
        layering = int(ev.get("layering_event_count") or 0)
        fanin = int(ev.get("fan_in_24h_max") or 0)
        delay_text = (
            f"within {_fmt_minutes(min_delay)} (fastest hop)"
            if min_delay is not None
            else "within the configured forwarding window"
        )
        return (
            f"Possible intermediary behavior requiring review: account received "
            f"{format_kzt(ev.get('total_received'))} across "
            f"{int(ev.get('incoming_count') or 0)} incoming transfers and forwarded "
            f"about {_fmt_pct(ratio)} of it ({format_kzt(matched)}) {delay_text}; "
            f"{layering} related transfer(s) showed near-identical layering amounts"
            + (f" and up to {fanin} distinct senders appeared in a 24-hour inflow window" if fanin >= 3 else "")
            + "."
        )
    if feature == "transaction_risk_exposure":
        return (
            f"Account is associated with "
            f"{int(ev.get('high_risk_transaction_count') or 0)} high-risk and "
            f"{int(ev.get('medium_risk_transaction_count') or 0)} medium-risk "
            f"transaction(s) out of {int(ev.get('related_transaction_count') or 0)} "
            f"related transactions (highest transaction score "
            f"{int(ev.get('max_related_transaction_risk') or 0)}; mean of top three "
            f"{float(ev.get('top3_mean_transaction_risk') or 0):.1f})."
        )
    if feature == "amount_deviation_history":
        return (
            f"{int(ev.get('high_deviation_outgoing_count') or 0)} of "
            f"{int(ev.get('outgoing_count') or 0)} outgoing transfers "
            f"({_fmt_pct(ev.get('high_deviation_fraction'))}) were at least "
            f"{float(ev.get('threshold_ratio') or config.amount_deviation_min_ratio):.1f}x "
            f"the account's typical outgoing amount (maximum "
            f"{float(ev.get('max_amount_deviation_ratio') or 0):.1f}x)."
        )
    if feature == "rapid_activity_burst":
        return (
            f"Account made up to {int(ev.get('max_outgoing_in_window') or 0)} outgoing "
            f"transfers within a {int(ev.get('window_minutes') or config.rapid_window_minutes)}-minute "
            f"window (threshold: {int(ev.get('threshold_count') or config.rapid_min_transactions)})."
        )
    if feature == "counterparty_funneling":
        return (
            f"Account received transfers from up to "
            f"{int(ev.get('fan_in_window_max_distinct_senders') or 0)} distinct senders "
            f"within a {float(ev.get('window_hours') or config.fan_in_window_hours):g}-hour "
            f"window (threshold: {int(ev.get('threshold_distinct_senders') or config.fan_in_min_distinct_senders)} senders), "
            f"indicating a concentrated collection pattern."
        )
    if feature == "network_intermediary_position":
        return (
            f"Account occupies a connector position in the transaction graph "
            f"(betweenness centrality {float(ev.get('betweenness_centrality') or 0):.4f}, "
            f"PageRank {float(ev.get('pagerank') or 0):.4f}) with both incoming and "
            f"outgoing relationships."
        )
    if feature == "new_account_context":
        age = ev.get("sender_age_days_min")
        age_text = f"{float(age):.0f} days old" if age is not None else "newly opened"
        return (
            f"Account is newly opened ({age_text}; threshold "
            f"{int(ev.get('new_account_threshold_days') or config.new_account_age_days)} days). "
            f"Account age is supporting context only and is not treated as evidence "
            f"of fraud by itself."
        )
    return f"Account indicator '{feature}' was triggered and requires further review."


def _baseline_transaction_reason(row: pd.Series, config: AnalysisConfig) -> str:
    amount = format_kzt(row.get("amount"))
    out_count = int(row.get("sender_outgoing_count", 1) or 1)
    if out_count >= 2:
        median = format_kzt(row.get("sender_median_outgoing_amount"))
        return (
            f"No unusual indicator was triggered: the transfer of {amount} is "
            f"consistent with the sender's typical outgoing amount (median {median}) "
            f"and no rapid forwarding, burst activity, layering match, or coordinated "
            f"fan-in pattern was observed."
        )
    return (
        f"No unusual indicator was triggered: this transfer of {amount} shows no "
        f"rapid forwarding, burst activity, layering match, or coordinated fan-in "
        f"pattern (the sender has only one outgoing transaction, so no amount "
        f"baseline is available)."
    )


def _baseline_account_reason(row: pd.Series) -> str:
    return (
        f"No account-level anomaly indicators were triggered. Observed activity: "
        f"{int(row.get('incoming_count', 0) or 0)} incoming and "
        f"{int(row.get('outgoing_count', 0) or 0)} outgoing transactions across "
        f"{int(row.get('unique_counterparties', 0) or 0)} counterparties, with "
        f"{format_kzt(row.get('total_received', 0))} received and "
        f"{format_kzt(row.get('total_sent', 0))} sent."
    )


def _feature_order(ind: dict[str, Any], order_map: dict[str, int]) -> tuple:
    return (
        -float(ind.get("contribution", 0.0) or 0.0),
        -float(ind.get("severity", 0.0) or 0.0),
        order_map.get(str(ind.get("feature")), 999),
    )


def generate_transaction_explanations(
    transactions_df: pd.DataFrame, config: AnalysisConfig | None = None
) -> pd.DataFrame:
    """Attach 1-3 evidence-based reasons and a combined explanation per transaction."""

    cfg = config or DEFAULT_CONFIG
    out = transactions_df.copy()
    amount_by_tx = {
        str(tid): float(amt)
        for tid, amt in zip(out["transaction_id"], out["amount"])
    }
    order_map = {
        name: idx
        for idx, name in enumerate(
            [
                "amount_deviation",
                "fast_forwarding",
                "layering_similarity",
                "rapid_outgoing",
                "new_recipient",
                "coordinated_fanin",
                "nighttime_activity",
            ]
        )
    }

    all_reasons: list[list[str]] = []
    explanations: list[str] = []
    new_indicators: list[list[dict[str, Any]]] = []

    for _, row in out.iterrows():
        indicators = row["indicators"]
        copied = []
        triggered_sorted = []
        for ind in indicators:
            ind_copy = dict(ind)
            ev_copy = dict(ind.get("evidence", {}))
            if ind_copy.get("triggered"):
                reason = _transaction_reason(
                    str(ind_copy["feature"]), ind_copy, row, amount_by_tx, cfg
                )
                ind_copy["evidence"] = ev_copy
                ind_copy["explanation"] = reason
                triggered_sorted.append(ind_copy)
            else:
                ind_copy["explanation"] = "Not triggered."
                triggered_sorted.append(ind_copy)
        triggered_sorted.sort(key=lambda x: _feature_order(x, order_map))
        top = [ind for ind in triggered_sorted if ind.get("triggered")][:MAX_REASON_COUNT]
        reasons = [str(ind["explanation"]) for ind in top]
        if not reasons:
            reasons = [_baseline_transaction_reason(row, cfg)]
        # Keep non-triggered items after triggered items in the stored list.
        copied = [ind for ind in triggered_sorted if ind.get("triggered")] + [
            ind for ind in triggered_sorted if not ind.get("triggered")
        ]
        new_indicators.append(copied)
        all_reasons.append(reasons)
        explanations.append(" ".join(reasons))

    out["indicators"] = new_indicators
    out["reasons"] = all_reasons
    out["explanation"] = explanations
    return out


def generate_account_explanations(
    accounts_df: pd.DataFrame, config: AnalysisConfig | None = None
) -> pd.DataFrame:
    """Attach 1-3 evidence-based reasons and a combined explanation per account."""

    cfg = config or DEFAULT_CONFIG
    out = accounts_df.copy()
    account_order = {
        "intermediary_behavior": 0,
        "transaction_risk_exposure": 1,
        "network_intermediary_position": 2,
        "amount_deviation_history": 3,
        "rapid_activity_burst": 4,
        "counterparty_funneling": 5,
        "new_account_context": 6,
    }

    all_reasons: list[list[str]] = []
    explanations: list[str] = []
    new_indicators: list[list[dict[str, Any]]] = []

    for _, row in out.iterrows():
        indicators = row["indicators"]
        processed = []
        for ind in indicators:
            ind_copy = dict(ind)
            if ind_copy.get("triggered"):
                reason = _account_reason(str(ind_copy["feature"]), ind_copy, row, cfg)
                ind_copy["explanation"] = reason
            else:
                ind_copy["explanation"] = "Not triggered."
            processed.append(ind_copy)
        processed.sort(key=lambda x: _feature_order(x, account_order))
        triggered = [ind for ind in processed if ind.get("triggered")]
        top = triggered[:MAX_REASON_COUNT]
        reasons = [str(ind["explanation"]) for ind in top]
        if not reasons:
            reasons = [_baseline_account_reason(row)]
        new_indicators.append(triggered + [ind for ind in processed if not ind.get("triggered")])
        all_reasons.append(reasons)
        explanations.append(" ".join(reasons))

    out["indicators"] = new_indicators
    out["reasons"] = all_reasons
    out["explanation"] = explanations
    return out
