"""Evidence-based anomaly indicator detection for transactions and accounts.

Each indicator produces a structured record::

    {
        "feature": "amount_deviation",
        "label": "Amount deviation from sender baseline",
        "triggered": True,
        "severity": 0.85,          # 0..1 normalized strength
        "weight": 30,              # maximum contribution to the risk score
        "contribution": 25.5,      # weight * severity
        "evidence": {...}          # underlying computed values
    }

No indicator claims fraud; indicators describe unusual, review-worthy
transaction patterns.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

import numpy as np
import pandas as pd

from core.config import AnalysisConfig, DEFAULT_CONFIG
from core.constants import (
    ACCOUNT_WEIGHTS,
    INDICATOR_LABELS,
    RISK_LEVEL_HIGH,
    RISK_LEVEL_MEDIUM,
    TRANSACTION_WEIGHTS,
)


def _f(value: Any, digits: int = 4) -> float | None:
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
        return round(float(value), digits)
    except (TypeError, ValueError):
        return None


def _i(value: Any) -> int:
    try:
        if pd.isna(value):
            return 0
        return int(value)
    except (TypeError, ValueError):
        return 0


def _b(value: Any) -> bool:
    try:
        if pd.isna(value):
            return False
    except (TypeError, ValueError):
        pass
    return bool(value)


def amount_deviation_severity(ratio: float, config: AnalysisConfig) -> float:
    threshold = float(config.amount_deviation_min_ratio)
    if not np.isfinite(ratio) or ratio < threshold:
        return 0.0
    return float(min(1.0, 0.30 + (ratio - threshold) / 8.0))


def _speed_factor(delay_minutes: float | None, window_hours: float) -> float:
    if delay_minutes is None or not np.isfinite(delay_minutes):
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


def _build_indicator(
    feature: str,
    triggered: bool,
    severity: float,
    weight: int,
    evidence: dict[str, Any],
) -> dict[str, Any]:
    severity = float(max(0.0, min(1.0, severity))) if triggered else 0.0
    return {
        "feature": feature,
        "label": INDICATOR_LABELS.get(feature, feature),
        "triggered": bool(triggered and severity > 0),
        "severity": round(severity, 4),
        "weight": int(weight),
        "contribution": round(float(weight) * severity, 2),
        "evidence": evidence,
    }


# ----------------------------------------------------------------------
# Transaction-level indicators
# ----------------------------------------------------------------------
def _transaction_indicators_for_row(
    row: pd.Series, config: AnalysisConfig
) -> list[dict[str, Any]]:
    indicators: list[dict[str, Any]] = []

    ratio = float(row["amount_deviation_ratio"])
    dev_sev = amount_deviation_severity(ratio, config)
    indicators.append(
        _build_indicator(
            "amount_deviation",
            triggered=dev_sev > 0,
            severity=dev_sev,
            weight=TRANSACTION_WEIGHTS["amount_deviation"],
            evidence={
                "transaction_amount": _f(row["amount"], 2),
                "sender_median_outgoing_amount": _f(
                    row["sender_median_outgoing_amount"], 2
                ),
                "sender_outgoing_count": _i(row["sender_outgoing_count"]),
                "deviation_ratio": _f(ratio, 3),
                "threshold_ratio": _f(config.amount_deviation_min_ratio, 2),
            },
        )
    )

    is_night = _b(row["is_nighttime"])
    indicators.append(
        _build_indicator(
            "nighttime_activity",
            triggered=is_night,
            severity=1.0 if is_night else 0.0,
            weight=TRANSACTION_WEIGHTS["nighttime_activity"],
            evidence={
                "hour": _i(row["hour"]),
                "minute_of_day": _f(row.get("minute_of_day"), 1),
                "night_start_hour": int(config.night_start_hour),
                "night_end_hour": int(config.night_end_hour),
            },
        )
    )

    rapid_count = _i(row["rapid_outgoing_count_window"])
    rapid_threshold = int(config.rapid_min_transactions)
    if rapid_count >= rapid_threshold:
        rapid_sev = min(1.0, 0.45 + 0.2 * (rapid_count - rapid_threshold))
    else:
        rapid_sev = 0.0
    indicators.append(
        _build_indicator(
            "rapid_outgoing",
            triggered=rapid_sev > 0,
            severity=rapid_sev,
            weight=TRANSACTION_WEIGHTS["rapid_outgoing"],
            evidence={
                "sender_outgoing_count_window": rapid_count,
                "sender_outgoing_amount_window": _f(
                    row["rapid_outgoing_amount_window"], 2
                ),
                "window_minutes": int(config.rapid_window_minutes),
                "threshold_count": rapid_threshold,
            },
        )
    )

    is_new = _b(row["is_new_recipient"])
    prior_out = _i(row["sender_prior_outgoing_count"])
    if is_new:
        # A first observed outgoing transfer is weak evidence (recipient is
        # trivially new); an established sender sending to a new recipient is
        # substantially more informative.
        new_sev = float(min(1.0, 0.5 + 0.15 * prior_out))
    else:
        new_sev = 0.0
    indicators.append(
        _build_indicator(
            "new_recipient",
            triggered=is_new,
            severity=new_sev,
            weight=TRANSACTION_WEIGHTS["new_recipient"],
            evidence={
                "receiver_account": str(row["receiver_account"]),
                "prior_transfers_to_recipient": _i(row["new_recipient_prior_count"]),
                "sender_prior_outgoing_transactions": prior_out,
                "hours_since_last_transfer_to_recipient": _f(
                    row.get("hours_since_last_to_recipient"), 2
                ),
            },
        )
    )

    ff_sev = float(row["fast_forward_severity"])
    indicators.append(
        _build_indicator(
            "fast_forwarding",
            triggered=ff_sev > 0,
            severity=ff_sev,
            weight=TRANSACTION_WEIGHTS["fast_forwarding"],
            evidence={
                "direction": str(row.get("fast_forward_direction", "") or ""),
                "sender_recent_inflow_total": _f(row["recent_inflow_total"], 2),
                "sender_recent_inflow_coverage": _f(row["recent_inflow_coverage"], 4),
                "sender_latest_inflow_gap_minutes": _f(
                    row["recent_inflow_latest_gap_minutes"], 2
                ),
                "sender_severity": _f(row["sender_fast_forward_severity"], 4),
                "receiver_forwarded_amount": _f(row["receiver_forwarded_amount"], 2),
                "receiver_forwarded_ratio": _f(row["receiver_forwarded_ratio"], 4),
                "receiver_first_forward_delay_minutes": _f(
                    row["receiver_forward_first_delay_minutes"], 2
                ),
                "receiver_severity": _f(row["receiver_fast_forward_severity"], 4),
                "window_hours": _f(config.fast_forward_window_hours, 2),
                "min_ratio_threshold": _f(config.fast_forward_min_ratio, 2),
            },
        )
    )

    layer_sev = float(row["layering_similarity_severity"])
    indicators.append(
        _build_indicator(
            "layering_similarity",
            triggered=layer_sev > 0,
            severity=layer_sev,
            weight=TRANSACTION_WEIGHTS["layering_similarity"],
            evidence={
                "direction": str(row.get("layering_similarity_direction", "") or ""),
                "forward_relative_difference": _f(row["layering_forward_diff"], 4),
                "backward_relative_difference": _f(row["layering_backward_diff"], 4),
                "forward_matched_transaction_id": str(
                    row.get("layering_forward_matched_tx", "") or ""
                ),
                "backward_matched_transaction_id": str(
                    row.get("layering_backward_matched_tx", "") or ""
                ),
                "max_allowed_relative_difference": _f(
                    config.layering_max_relative_diff, 4
                ),
                "window_hours": _f(config.layering_window_hours, 2),
            },
        )
    )

    fanin_sev = float(row["coordinated_fanin_severity"])
    indicators.append(
        _build_indicator(
            "coordinated_fanin",
            triggered=fanin_sev > 0,
            severity=fanin_sev,
            weight=TRANSACTION_WEIGHTS["coordinated_fanin"],
            evidence={
                "receiver_account": str(row["receiver_account"]),
                "distinct_senders_in_window": _i(
                    row["receiver_distinct_senders_window"]
                ),
                "window_inflow_total": _f(row["receiver_window_inflow_total"], 2),
                "window_hours": _f(config.fan_in_window_hours, 2),
                "threshold_distinct_senders": int(config.fan_in_min_distinct_senders),
            },
        )
    )
    return indicators


def detect_transaction_anomalies(
    transactions_df: pd.DataFrame, config: AnalysisConfig | None = None
) -> pd.DataFrame:
    """Attach structured anomaly indicators to every transaction."""

    cfg = config or DEFAULT_CONFIG
    out = transactions_df.copy()
    indicator_lists: list[list[dict[str, Any]]] = []
    for _, row in out.iterrows():
        indicator_lists.append(_transaction_indicators_for_row(row, cfg))
    out["indicators"] = indicator_lists
    out["triggered_features"] = [
        [ind["feature"] for ind in inds if ind["triggered"]] for inds in indicator_lists
    ]
    out["triggered_count"] = out["triggered_features"].map(len)
    return out


# ----------------------------------------------------------------------
# Account-level indicators
# ----------------------------------------------------------------------
def _related_transaction_stats(
    transactions_df: pd.DataFrame,
) -> dict[str, dict[str, Any]]:
    related_scores: dict[str, list[int]] = defaultdict(list)
    related_high: dict[str, int] = defaultdict(int)
    related_medium: dict[str, int] = defaultdict(int)
    for row in transactions_df.itertuples(index=False):
        accounts = {str(row.sender_account), str(row.receiver_account)}
        score = int(getattr(row, "risk_score", 0) or 0)
        level = getattr(row, "risk_level", None)
        for acct in accounts:
            related_scores[acct].append(score)
            if level == RISK_LEVEL_HIGH:
                related_high[acct] += 1
            elif level == RISK_LEVEL_MEDIUM:
                related_medium[acct] += 1

    stats: dict[str, dict[str, Any]] = {}
    for acct, scores in related_scores.items():
        sorted_scores = sorted(scores, reverse=True)
        top3 = sorted_scores[:3]
        stats[acct] = {
            "related_tx_count": len(scores),
            "high_risk_count": related_high.get(acct, 0),
            "medium_risk_count": related_medium.get(acct, 0),
            "max_related_risk": max(scores) if scores else 0,
            "top3_mean_risk": float(np.mean(top3)) if top3 else 0.0,
        }
    return stats


def _account_indicators_for_row(
    row: pd.Series,
    config: AnalysisConfig,
    tx_stats: dict[str, Any],
    max_betweenness: float,
) -> list[dict[str, Any]]:
    indicators: list[dict[str, Any]] = []
    incoming = _i(row["incoming_count"])
    outgoing = _i(row["outgoing_count"])

    # 1. Possible intermediary behavior (forwarding + speed + layering/fanin)
    fwd_ratio = float(row["forwarded_volume_ratio"])
    fwd_count = _i(row["forwarded_incoming_count"])
    min_delay = _f(row.get("min_forward_delay_minutes"), 2)
    avg_delay = _f(row.get("avg_forward_delay_minutes"), 2)
    pass_through = float(row["pass_through_ratio"])
    layering_count = _i(row["layering_event_count"])
    fan_in_max = _i(row["fan_in_24h_max"])
    speed = _speed_factor(min_delay, config.fast_forward_window_hours)
    forward_component = fwd_ratio * speed
    layering_component = min(1.0, layering_count / 2.0)
    fanin_component = min(1.0, max(0.0, (fan_in_max - 1) / 3.0))
    intermediary_sev = min(
        1.0,
        0.75 * forward_component
        + 0.20 * layering_component
        + 0.05 * fanin_component,
    )
    intermediary_triggered = bool(
        incoming >= 1
        and outgoing >= 1
        and fwd_count >= 1
        and fwd_ratio >= config.intermediary_min_forwarded_ratio
        and pass_through >= 0.5
        and intermediary_sev > 0
    )
    indicators.append(
        _build_indicator(
            "intermediary_behavior",
            triggered=intermediary_triggered,
            severity=intermediary_sev if intermediary_triggered else 0.0,
            weight=ACCOUNT_WEIGHTS["intermediary_behavior"],
            evidence={
                "incoming_count": incoming,
                "outgoing_count": outgoing,
                "total_received": _f(row["total_received"], 2),
                "total_sent": _f(row["total_sent"], 2),
                "forwarded_incoming_count": fwd_count,
                "forwarded_matched_amount": _f(row["forwarded_matched_amount"], 2),
                "forwarded_volume_ratio": _f(fwd_ratio, 4),
                "pass_through_ratio": _f(pass_through, 4),
                "min_forward_delay_minutes": min_delay,
                "avg_forward_delay_minutes": avg_delay,
                "layering_event_count": layering_count,
                "fan_in_24h_max": fan_in_max,
                "speed_factor": _f(speed, 3),
                "min_forwarded_ratio_threshold": _f(
                    config.intermediary_min_forwarded_ratio, 2
                ),
            },
        )
    )

    # 2. Exposure to risky related transactions (aggregated, not max-copied)
    max_tx = int(tx_stats.get("max_related_risk", 0) or 0)
    top3_mean = float(tx_stats.get("top3_mean_risk", 0.0) or 0.0)
    high_count = int(tx_stats.get("high_risk_count", 0) or 0)
    med_count = int(tx_stats.get("medium_risk_count", 0) or 0)
    exposure_sev = min(1.0, 0.6 * (max_tx / 100.0) + 0.4 * (top3_mean / 100.0))
    exposure_triggered = bool(max_tx >= 40 or high_count >= 1)
    indicators.append(
        _build_indicator(
            "transaction_risk_exposure",
            triggered=exposure_triggered,
            severity=exposure_sev if exposure_triggered else 0.0,
            weight=ACCOUNT_WEIGHTS["transaction_risk_exposure"],
            evidence={
                "related_transaction_count": int(tx_stats.get("related_tx_count", 0) or 0),
                "high_risk_transaction_count": high_count,
                "medium_risk_transaction_count": med_count,
                "max_related_transaction_risk": max_tx,
                "top3_mean_transaction_risk": _f(top3_mean, 2),
            },
        )
    )

    # 3. History of amount outliers among outgoing transfers
    high_dev = _i(row["high_deviation_outgoing_count"])
    dev_fraction = float(row["amount_deviation_outgoing_fraction"])
    max_ratio = _f(row.get("max_amount_deviation_ratio"), 3) or 0.0
    dev_sev = amount_deviation_severity(max_ratio, config)
    amt_hist_sev = min(1.0, 0.5 * dev_fraction + 0.5 * dev_sev)
    amt_hist_triggered = bool(high_dev >= 1 and outgoing >= 2 and amt_hist_sev > 0)
    indicators.append(
        _build_indicator(
            "amount_deviation_history",
            triggered=amt_hist_triggered,
            severity=amt_hist_sev if amt_hist_triggered else 0.0,
            weight=ACCOUNT_WEIGHTS["amount_deviation_history"],
            evidence={
                "high_deviation_outgoing_count": high_dev,
                "outgoing_count": outgoing,
                "high_deviation_fraction": _f(dev_fraction, 4),
                "max_amount_deviation_ratio": _f(max_ratio, 3),
                "threshold_ratio": _f(config.amount_deviation_min_ratio, 2),
            },
        )
    )

    # 4. Rapid outgoing burst activity
    max_out_1h = _i(row["max_outgoing_1h"])
    rapid_threshold = int(config.rapid_min_transactions)
    if max_out_1h >= rapid_threshold:
        burst_sev = min(1.0, 0.25 * (max_out_1h - 2))
    else:
        burst_sev = 0.0
    indicators.append(
        _build_indicator(
            "rapid_activity_burst",
            triggered=burst_sev > 0,
            severity=burst_sev,
            weight=ACCOUNT_WEIGHTS["rapid_activity_burst"],
            evidence={
                "max_outgoing_in_window": max_out_1h,
                "window_minutes": int(config.rapid_window_minutes),
                "threshold_count": rapid_threshold,
                "rapid_outgoing_event_count": _i(row["rapid_outgoing_count"]),
                "rapid_transfer_event_count": _i(row["rapid_transfer_count"]),
            },
        )
    )

    # 5. Counterparty funneling / coordinated fan-in
    fanin_threshold = int(config.fan_in_min_distinct_senders)
    if fan_in_max >= fanin_threshold:
        fanin_sev = min(1.0, 0.5 + 0.25 * (fan_in_max - fanin_threshold))
    else:
        fanin_sev = 0.0
    indicators.append(
        _build_indicator(
            "counterparty_funneling",
            triggered=fanin_sev > 0,
            severity=fanin_sev,
            weight=ACCOUNT_WEIGHTS["counterparty_funneling"],
            evidence={
                "fan_in_window_max_distinct_senders": fan_in_max,
                "fan_out_window_max_distinct_receivers": _i(row["fan_out_24h_max"]),
                "window_hours": _f(config.fan_in_window_hours, 2),
                "threshold_distinct_senders": fanin_threshold,
                "fan_in_event_count": _i(row["fan_in_events"]),
                "unique_incoming_counterparties": _i(
                    row["unique_incoming_counterparties"]
                ),
                "unique_outgoing_counterparties": _i(
                    row["unique_outgoing_counterparties"]
                ),
            },
        )
    )

    # 6. Network intermediary position (connector between accounts)
    betweenness = float(row.get("betweenness_centrality", 0.0) or 0.0)
    pagerank = float(row.get("pagerank", 0.0) or 0.0)
    unique_in = _i(row.get("unique_in_neighbors", row["unique_incoming_counterparties"]))
    unique_out = _i(row.get("unique_out_neighbors", row["unique_outgoing_counterparties"]))
    # Absolute log-scaled connector strength: ~0.001 -> 0.18, ~0.004 -> 0.49,
    # >=0.02 -> saturated at 1.0. This avoids one extreme hub in the dataset
    # suppressing every other connector's score.
    network_sev = (
        min(1.0, float(np.log10(1.0 + betweenness * 500.0)))
        if betweenness > 0
        else 0.0
    )
    network_triggered = bool(unique_in >= 1 and unique_out >= 1 and betweenness > 0)
    indicators.append(
        _build_indicator(
            "network_intermediary_position",
            triggered=network_triggered,
            severity=network_sev if network_triggered else 0.0,
            weight=ACCOUNT_WEIGHTS["network_intermediary_position"],
            evidence={
                "betweenness_centrality": _f(betweenness, 6),
                "pagerank": _f(pagerank, 6),
                "unique_incoming_neighbors": unique_in,
                "unique_outgoing_neighbors": unique_out,
                "dataset_max_betweenness": _f(max_betweenness, 6),
            },
        )
    )

    # 7. New account context (supporting context only, max 4 points)
    is_new = _b(row["is_new_account"])
    indicators.append(
        _build_indicator(
            "new_account_context",
            triggered=is_new,
            severity=1.0 if is_new else 0.0,
            weight=ACCOUNT_WEIGHTS["new_account_context"],
            evidence={
                "sender_age_days_min": _f(row.get("sender_age_days_min"), 1),
                "new_account_threshold_days": int(config.new_account_age_days),
                "is_new_account": is_new,
            },
        )
    )
    return indicators


def detect_account_anomalies(
    accounts_df: pd.DataFrame,
    transactions_df: pd.DataFrame,
    config: AnalysisConfig | None = None,
) -> pd.DataFrame:
    """Attach structured account-level indicators to every account."""

    cfg = config or DEFAULT_CONFIG
    out = accounts_df.copy()
    tx_stats = _related_transaction_stats(transactions_df)
    if "betweenness_centrality" in out.columns:
        max_betweenness = float(out["betweenness_centrality"].fillna(0).max())
    else:
        max_betweenness = 0.0

    all_indicators: list[list[dict[str, Any]]] = []
    for _, row in out.iterrows():
        account = str(row["account"])
        all_indicators.append(
            _account_indicators_for_row(
                row, cfg, tx_stats.get(account, {}), max_betweenness
            )
        )
    out["indicators"] = all_indicators
    out["triggered_features"] = [
        [ind["feature"] for ind in inds if ind["triggered"]] for inds in all_indicators
    ]
    out["triggered_count"] = out["triggered_features"].map(len)
    return out
