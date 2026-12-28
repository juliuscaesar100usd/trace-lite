"""Evidence-based anomaly indicator detection (Milestone 2A).

Each indicator produces a structured record::

    {
        "feature": "amount_deviation",
        "label": "...",
        "triggered": True,
        "trigger": "human-readable trigger condition",
        "severity": 0.85,              # 0..1 normalized strength
        "weight": 30,                  # maximum raw contribution
        "contribution": 25.5,          # filled by risk_scoring (effective)
        "evidence": {...},             # underlying computed values
        "evidence_family": "...",      # family used for diminishing returns
        "related_ids": [...],          # related transaction/account/pattern IDs
        "pattern_ids": [...],          # linked pattern IDs
        "explanation": "..."           # filled by explanations stage
    }

Indicators describe unusual, review-worthy patterns and never claim confirmed
fraud or proof of fund provenance.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

import numpy as np
import pandas as pd

from core.config import AnalysisConfig, DEFAULT_CONFIG
from core.constants import (
    ACCOUNT_EVIDENCE_FAMILY,
    ACCOUNT_WEIGHTS,
    INDICATOR_LABELS,
    RISK_LEVEL_HIGH,
    RISK_LEVEL_MEDIUM,
    TRANSACTION_WEIGHTS,
    TX_EVIDENCE_FAMILY,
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


def _s(value: Any) -> str:
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    return str(value)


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
        return 0.75
    if delay_minutes <= window_hours * 60:
        return 0.55
    return 0.4


def _build_indicator(
    feature: str,
    triggered: bool,
    severity: float,
    weight: int,
    evidence: dict[str, Any],
    trigger: str,
    evidence_family: str,
    related_ids: list[str] | None = None,
    pattern_ids: list[str] | None = None,
) -> dict[str, Any]:
    severity = float(max(0.0, min(1.0, severity))) if triggered else 0.0
    if not triggered:
        severity = 0.0
    return {
        "feature": feature,
        "label": INDICATOR_LABELS.get(feature, feature),
        "triggered": bool(triggered and severity > 0),
        "trigger": trigger,
        "severity": round(severity, 4),
        "weight": int(weight),
        "contribution": round(float(weight) * severity, 2),
        "evidence": evidence,
        "evidence_family": evidence_family,
        "related_ids": list(dict.fromkeys(str(x) for x in (related_ids or []))),
        "pattern_ids": list(dict.fromkeys(str(x) for x in (pattern_ids or []))),
    }


def _pattern_summary(pattern: dict[str, Any], max_tx: int = 12) -> dict[str, Any]:
    return {
        "pattern_id": pattern.get("pattern_id"),
        "pattern_type": pattern.get("pattern_type"),
        "strength": pattern.get("strength"),
        "accounts": list(pattern.get("accounts", []))[:15],
        "transaction_ids": list(pattern.get("transaction_ids", []))[:max_tx],
        "duration_minutes": pattern.get("duration_minutes"),
        "explanation": pattern.get("explanation", ""),
        "limitations": pattern.get("limitations", ""),
        "overlap": pattern.get("overlap", {}),
    }


def _patterns_by_tx(
    patterns: list[dict[str, Any]] | None,
) -> dict[str, list[dict[str, Any]]]:
    index: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for p in patterns or []:
        for tx_id in p.get("transaction_ids", []):
            index[str(tx_id)].append(p)
    return index


def _patterns_by_account(
    patterns: list[dict[str, Any]] | None,
) -> dict[str, list[dict[str, Any]]]:
    index: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for p in patterns or []:
        for acct in p.get("accounts", []):
            index[str(acct)].append(p)
    return index


def _account_has_role(pattern: dict[str, Any], account: str, role: str) -> bool:
    roles = pattern.get("roles", {}).get(str(account), [])
    if isinstance(roles, str):
        roles = [roles]
    return role in roles


def _tx_pattern_severity(
    pattern: dict[str, Any], tx_id: str, config: AnalysisConfig
) -> float:
    strength = float(pattern.get("strength", 0.0) or 0.0)
    ptype = pattern.get("pattern_type")
    relation = None
    for rel in pattern.get("directed_relations", []):
        if str(rel.get("transaction_id")) == str(tx_id):
            relation = rel
            break
    sender = str(relation.get("sender_account")) if relation else ""
    receiver = str(relation.get("receiver_account")) if relation else ""
    roles = pattern.get("roles", {})
    def has(acct: str, role: str) -> bool:
        r = roles.get(acct, [])
        if isinstance(r, str):
            r = [r]
        return role in r
    factor = 1.0
    if ptype == "linear":
        factor = 0.95 if (has(sender, "intermediary") or has(receiver, "intermediary")) else 0.85
    elif ptype == "circular":
        factor = 0.95
    elif ptype == "aggregation":
        factor = 1.0 if has(sender, "collection") else 0.75
    elif ptype == "split":
        factor = 1.0 if has(sender, "distribution") else 0.85
    return float(max(0.0, min(1.0, strength * factor)))


def _membership_evidence(
    patterns: list[dict[str, Any]], tx_id: str, config: AnalysisConfig
) -> tuple[float, list[dict[str, Any]], list[str], list[str]]:
    if not patterns:
        return 0.0, [], [], []
    scored = []
    for p in patterns:
        sev = _tx_pattern_severity(p, tx_id, config)
        scored.append((sev, p))
    scored.sort(key=lambda x: (-x[0], str(x[1].get("pattern_id"))))
    best_sev = scored[0][0]
    summaries = [_pattern_summary(p) for _, p in scored[:5]]
    pattern_ids = [str(p["pattern_id"]) for _, p in scored]
    related: list[str] = []
    for _, p in scored:
        related.extend(str(t) for t in p.get("transaction_ids", []) if str(t) != str(tx_id))
        for acct in p.get("accounts", []):
            # Only include small join keys; pattern IDs are the primary links.
            _ = acct
    related = sorted(set(related))[:20] + pattern_ids
    return best_sev, summaries, pattern_ids, related


# ----------------------------------------------------------------------
# Transaction-level indicators
# ----------------------------------------------------------------------
def _transaction_indicators_for_row(
    row: pd.Series,
    config: AnalysisConfig,
    tx_patterns: list[dict[str, Any]] | None = None,
    all_patterns_by_id: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    indicators: list[dict[str, Any]] = []
    tx_id = _s(row.get("transaction_id"))
    pattern_lookup = all_patterns_by_id or {}

    ratio = float(row["amount_deviation_ratio"])
    conf = float(row.get("sender_baseline_confidence", 0.0) or 0.0)
    base_dev_sev = amount_deviation_severity(ratio, config)
    dev_sev = base_dev_sev * conf
    indicators.append(
        _build_indicator(
            "amount_deviation",
            triggered=bool(dev_sev > 0 and conf > 0),
            severity=dev_sev,
            weight=TRANSACTION_WEIGHTS["amount_deviation"],
            trigger=(
                f"leave-one-out sender amount ratio >= "
                f"{config.amount_deviation_min_ratio:g}x median with non-zero "
                f"baseline confidence; severity scaled by confidence "
                f"({conf:.2f})"
            ),
            evidence_family=TX_EVIDENCE_FAMILY["amount_deviation"],
            evidence={
                "transaction_amount": _f(row["amount"], 2),
                "sender_median_outgoing_amount": _f(
                    row["sender_median_outgoing_amount"], 2
                ),
                "sender_median_baseline_method": _s(
                    row.get("amount_baseline_method", "")
                ),
                "sender_prior_median_outgoing_amount": _f(
                    row.get("sender_prior_median_outgoing_amount"), 2
                ),
                "sender_historical_prior_count": _i(
                    row.get("sender_historical_prior_count")
                ),
                "amount_deviation_ratio_prior": _f(
                    row.get("amount_deviation_ratio_prior"), 3
                ),
                "sender_outgoing_count": _i(row["sender_outgoing_count"]),
                "sender_prior_history_count": _i(
                    row.get("sender_prior_history_count")
                ),
                "baseline_confidence": _f(conf, 3),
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
            trigger=(
                f"hour inside configured nighttime window "
                f"{int(config.night_start_hour):02d}:00–"
                f"{min(24, int(config.night_end_hour)):02d}:00 (context only)"
            ),
            evidence_family=TX_EVIDENCE_FAMILY["nighttime_activity"],
            evidence={
                "hour": _i(row["hour"]),
                "minute_of_day": _f(row.get("minute_of_day"), 1),
                "night_start_hour": int(config.night_start_hour),
                "night_end_hour": int(config.night_end_hour),
                "self_transfer": _b(row.get("is_self_transfer")),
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
            trigger=(
                f"sender outgoing transfers in trailing "
                f"{int(config.rapid_window_minutes)}-minute window >= "
                f"{rapid_threshold} (self-transfers excluded)"
            ),
            evidence_family=TX_EVIDENCE_FAMILY["rapid_outgoing"],
            evidence={
                "sender_outgoing_count_window": rapid_count,
                "sender_outgoing_amount_window": _f(
                    row["rapid_outgoing_amount_window"], 2
                ),
                "window_minutes": int(config.rapid_window_minutes),
                "threshold_count": rapid_threshold,
                "same_timestamp_included": True,
            },
        )
    )

    is_new = _b(row["is_new_recipient"])
    prior_out = _i(row["sender_prior_outgoing_count"])
    new_sev = float(min(1.0, 0.5 + 0.15 * prior_out)) if is_new else 0.0
    indicators.append(
        _build_indicator(
            "new_recipient",
            triggered=is_new,
            severity=new_sev,
            weight=TRANSACTION_WEIGHTS["new_recipient"],
            trigger=(
                "first chronologically observed transfer from sender to this "
                "recipient (deterministic tie-break by transaction_id); context only"
            ),
            evidence_family=TX_EVIDENCE_FAMILY["new_recipient"],
            evidence={
                "receiver_account": _s(row["receiver_account"]),
                "prior_transfers_to_recipient": _i(
                    row["new_recipient_prior_count"]
                ),
                "sender_prior_outgoing_transactions": prior_out,
                "sender_prior_new_recipient_rate": _f(
                    row.get("sender_prior_new_recipient_rate"), 3
                ),
                "hours_since_last_transfer_to_recipient": _f(
                    row.get("hours_since_last_to_recipient"), 2
                ),
            },
        )
    )

    ff_sev = float(row["fast_forward_severity"])
    ff_ids = [
        x for x in _s(row.get("fast_forward_matched_tx_ids", "")).split(";") if x
    ]
    indicators.append(
        _build_indicator(
            "fast_forwarding",
            triggered=ff_sev > 0,
            severity=ff_sev,
            weight=TRANSACTION_WEIGHTS["fast_forwarding"],
            trigger=(
                f"chronological FIFO-matched inflow forwarded within "
                f"{config.fast_forward_window_hours:g}h with coverage and share "
                f">= {config.fast_forward_min_ratio * 100:.0f}% (strictly earlier "
                f"inflow; self-transfers excluded)"
            ),
            evidence_family=TX_EVIDENCE_FAMILY["fast_forwarding"],
            related_ids=ff_ids,
            evidence={
                "direction": _s(row.get("fast_forward_direction", "")),
                "sender_recent_inflow_total": _f(row["recent_inflow_total"], 2),
                "sender_recent_inflow_coverage": _f(
                    row["recent_inflow_coverage"], 4
                ),
                "sender_recent_inflow_share": _f(row["recent_inflow_share"], 4),
                "matched_inflow_amount": _f(row.get("matched_inflow_amount"), 2),
                "matched_inflow_lot_total": _f(
                    row.get("matched_inflow_lot_total"), 2
                ),
                "sender_latest_inflow_gap_minutes": _f(
                    row["recent_inflow_latest_gap_minutes"], 2
                ),
                "sender_severity": _f(row["sender_fast_forward_severity"], 4),
                "receiver_forwarded_amount": _f(
                    row["receiver_forwarded_amount"], 2
                ),
                "receiver_forwarded_ratio": _f(
                    row["receiver_forwarded_ratio"], 4
                ),
                "receiver_first_forward_delay_minutes": _f(
                    row["receiver_forward_first_delay_minutes"], 2
                ),
                "receiver_severity": _f(
                    row["receiver_fast_forward_severity"], 4
                ),
                "matched_transaction_ids": ff_ids,
                "window_hours": _f(config.fast_forward_window_hours, 2),
                "min_ratio_threshold": _f(config.fast_forward_min_ratio, 2),
                "allocation_policy": (
                    "chronological FIFO bounded by amount and window; strictly "
                    "earlier inflow required; simultaneous timestamps not used"
                ),
            },
        )
    )

    layer_sev = float(row["layering_similarity_severity"])
    layer_ids = [
        x
        for x in [
            _s(row.get("layering_forward_matched_tx", "")),
            _s(row.get("layering_backward_matched_tx", "")),
        ]
        if x
    ]
    indicators.append(
        _build_indicator(
            "layering_similarity",
            triggered=layer_sev > 0,
            severity=layer_sev,
            weight=TRANSACTION_WEIGHTS["layering_similarity"],
            trigger=(
                f"adjacent chronological hop amount relative difference <= "
                f"{config.layering_max_relative_diff * 100:.0f}% within "
                f"{config.layering_window_hours:g}h (strictly later/earlier hop)"
            ),
            evidence_family=TX_EVIDENCE_FAMILY["layering_similarity"],
            related_ids=layer_ids,
            evidence={
                "direction": _s(row.get("layering_similarity_direction", "")),
                "forward_relative_difference": _f(
                    row["layering_forward_diff"], 4
                ),
                "backward_relative_difference": _f(
                    row["layering_backward_diff"], 4
                ),
                "forward_matched_transaction_id": _s(
                    row.get("layering_forward_matched_tx", "")
                ),
                "backward_matched_transaction_id": _s(
                    row.get("layering_backward_matched_tx", "")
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
            trigger=(
                f"distinct non-self senders to receiver in trailing "
                f"{config.fan_in_window_hours:g}h window >= "
                f"{int(config.fan_in_min_distinct_senders)}"
            ),
            evidence_family=TX_EVIDENCE_FAMILY["coordinated_fanin"],
            evidence={
                "receiver_account": _s(row["receiver_account"]),
                "distinct_senders_in_window": _i(
                    row["receiver_distinct_senders_window"]
                ),
                "window_inflow_total": _f(
                    row["receiver_window_inflow_total"], 2
                ),
                "window_hours": _f(config.fan_in_window_hours, 2),
                "threshold_distinct_senders": int(
                    config.fan_in_min_distinct_senders
                ),
            },
        )
    )

    # --- Behavioral patterns (Stage 2) ---------------------------------
    rep_pid = _s(row.get("repeated_transfer_pattern_id", ""))
    rep_sev = float(row.get("repeated_transfer_severity", 0.0) or 0.0)
    rep_pat = pattern_lookup.get(rep_pid)
    rep_related = (
        [str(t) for t in rep_pat.get("transaction_ids", []) if str(t) != tx_id]
        if rep_pat
        else []
    )
    indicators.append(
        _build_indicator(
            "repeated_near_identical",
            triggered=bool(rep_pid and rep_sev > 0),
            severity=rep_sev,
            weight=TRANSACTION_WEIGHTS["repeated_near_identical"],
            trigger=(
                f"same sender→receiver pair >= "
                f"{int(config.repeated_transfer_min_count)} transfers within "
                f"{config.repeated_transfer_window_hours:g}h with relative "
                f"amount range <= "
                f"{config.repeated_transfer_max_relative_range * 100:.1f}%"
            ),
            evidence_family=TX_EVIDENCE_FAMILY["repeated_near_identical"],
            pattern_ids=[rep_pid] if rep_pid else [],
            related_ids=([rep_pid] + rep_related) if rep_pid else [],
            evidence={
                "pattern_id": rep_pid,
                "transfer_count": _i(row.get("repeated_transfer_count")),
                "threshold_count": int(config.repeated_transfer_min_count),
                "total_amount": _f(row.get("repeated_transfer_total_amount"), 2),
                "relative_amount_range": _f(
                    row.get("repeated_transfer_relative_range"), 6
                ),
                "max_allowed_relative_range": float(
                    config.repeated_transfer_max_relative_range
                ),
                "near_round_amounts": _b(row.get("repeated_transfer_is_round")),
                "window_hours": float(config.repeated_transfer_window_hours),
                "limitations": "Can reflect legitimate instalments or scheduled payments.",
            },
        )
    )

    struct_sev = float(row.get("structuring_round_severity", 0.0) or 0.0)
    indicators.append(
        _build_indicator(
            "structuring_round_amounts",
            triggered=bool(struct_sev > 0),
            severity=struct_sev,
            weight=TRANSACTION_WEIGHTS["structuring_round_amounts"],
            trigger=(
                f"repeated same-pair transfer group also has >=80% of amounts "
                f"within {config.repeated_transfer_round_tolerance * 100:.1f}% of "
                f"multiples of {config.repeated_transfer_round_step:,.0f} KZT"
            ),
            evidence_family=TX_EVIDENCE_FAMILY["structuring_round_amounts"],
            pattern_ids=[rep_pid] if rep_pid else [],
            related_ids=([rep_pid] + rep_related) if rep_pid else [],
            evidence={
                "pattern_id": rep_pid,
                "transfer_count": _i(row.get("repeated_transfer_count")),
                "total_amount": _f(row.get("repeated_transfer_total_amount"), 2),
                "round_step": float(config.repeated_transfer_round_step),
                "round_tolerance": float(config.repeated_transfer_round_tolerance),
                "near_round_amounts": _b(row.get("repeated_transfer_is_round")),
                "limitations": "Round amounts are common in legitimate payments.",
            },
        )
    )

    cam_pid = _s(row.get("coordinated_amount_pattern_id", ""))
    cam_sev = float(row.get("coordinated_amount_severity", 0.0) or 0.0)
    cam_pat = pattern_lookup.get(cam_pid)
    cam_related = (
        [str(t) for t in cam_pat.get("transaction_ids", []) if str(t) != tx_id]
        if cam_pat
        else []
    )
    indicators.append(
        _build_indicator(
            "coordinated_amount_similarity",
            triggered=bool(cam_pid and cam_sev > 0),
            severity=cam_sev,
            weight=TRANSACTION_WEIGHTS["coordinated_amount_similarity"],
            trigger=(
                f"receiver gets transfers from >= "
                f"{int(config.coordinated_amount_min_senders)} distinct senders "
                f"(>= {int(config.coordinated_amount_min_count)} transfers) with "
                f"relative amount difference <= "
                f"{config.coordinated_amount_max_relative_diff * 100:.1f}% within "
                f"{config.coordinated_amount_window_hours:g}h"
            ),
            evidence_family=TX_EVIDENCE_FAMILY["coordinated_amount_similarity"],
            pattern_ids=[cam_pid] if cam_pid else [],
            related_ids=([cam_pid] + cam_related) if cam_pid else [],
            evidence={
                "pattern_id": cam_pid,
                "distinct_senders": _i(
                    row.get("coordinated_amount_sender_count")
                ),
                "threshold_distinct_senders": int(
                    config.coordinated_amount_min_senders
                ),
                "transfer_count": _i(
                    row.get("coordinated_amount_transfer_count")
                ),
                "total_amount": _f(row.get("coordinated_amount_total"), 2),
                "relative_amount_range": _f(
                    row.get("coordinated_amount_relative_range"), 6
                ),
                "window_hours": float(config.coordinated_amount_window_hours),
                "limitations": "Can reflect merchant collections, shared bills or payroll.",
            },
        )
    )

    tob_pid = _s(row.get("takeover_burst_pattern_id", ""))
    tob_sev = float(row.get("takeover_burst_severity", 0.0) or 0.0)
    tob_pat = pattern_lookup.get(tob_pid)
    tob_related = (
        [str(t) for t in tob_pat.get("transaction_ids", []) if str(t) != tx_id]
        if tob_pat
        else []
    )
    indicators.append(
        _build_indicator(
            "account_takeover_burst",
            triggered=bool(tob_pid and tob_sev > 0),
            severity=tob_sev,
            weight=TRANSACTION_WEIGHTS["account_takeover_burst"],
            trigger=(
                f"sender burst >= {int(config.takeover_burst_min_transactions)} "
                f"outgoing transfers within "
                f"{int(config.takeover_burst_window_minutes)} min (<= "
                f"{config.takeover_burst_max_duration_minutes:g} min), nighttime "
                f"fraction >= {config.takeover_burst_min_night_fraction:.2f}, new-"
                f"recipient fraction >= "
                f"{config.takeover_burst_min_new_recipient_fraction:.2f}"
            ),
            evidence_family=TX_EVIDENCE_FAMILY["account_takeover_burst"],
            pattern_ids=[tob_pid] if tob_pid else [],
            related_ids=([tob_pid] + tob_related) if tob_pid else [],
            evidence={
                "pattern_id": tob_pid,
                "transfer_count": _i(row.get("takeover_burst_count")),
                "total_amount": _f(
                    row.get("takeover_burst_total_amount"), 2
                ),
                "duration_minutes": _f(
                    row.get("takeover_burst_duration_minutes"), 2
                ),
                "night_fraction": _f(
                    row.get("takeover_burst_night_fraction"), 4
                ),
                "new_recipient_fraction": _f(
                    row.get("takeover_burst_new_recipient_fraction"), 4
                ),
                "anomaly_ratio_vs_median": _f(
                    row.get("takeover_burst_anomaly_ratio"), 3
                ),
                "anomaly_ratio_threshold": float(
                    config.takeover_burst_anomaly_ratio_threshold
                ),
                "limitations": (
                    "Retrospective burst pattern; legitimate travel/emergency "
                    "activity can look similar; not proof of account takeover."
                ),
            },
        )
    )

    # --- Temporal network pattern membership (Stage 3) -----------------
    temporal_with_tx = [
        p
        for p in (tx_patterns or [])
        if p.get("pattern_type") in {"linear", "circular", "aggregation", "split"}
    ]
    for ptype, feature in (
        ("linear", "linear_flow"),
        ("circular", "circular_flow"),
        ("aggregation", "aggregation_flow"),
        ("split", "split_flow"),
    ):
        relevant = [p for p in temporal_with_tx if p.get("pattern_type") == ptype]
        sev, summaries, pids, related = _membership_evidence(
            relevant, tx_id, config
        )
        trigger_map = {
            "linear": (
                "transaction is part of a validated linear flow: strict "
                "chronological hops within window, amount ratio bounds, and "
                "candidate intermediaries"
            ),
            "circular": (
                "transaction is part of a timed, amount-consistent directed cycle "
                "returning to origin (length "
                f"{config.cycle_min_length}–{config.cycle_max_length}, hop <= "
                f"{config.cycle_max_hop_hours:g}h, total <= "
                f"{config.cycle_max_duration_hours:g}h)"
            ),
            "aggregation": (
                "transaction is part of an aggregation pattern: FIFO-matched "
                "recent inflows from >= "
                f"{config.aggregation_min_senders} distinct senders fund an "
                "outgoing transfer (>= "
                f"{config.aggregation_min_forwarded_ratio * 100:.0f}% matched "
                "coverage)"
            ),
            "split": (
                "transaction is part of a split-flow pattern: a matched inflow "
                "funds >= "
                f"{config.split_min_recipients} outgoing recipients "
                f"(>= {config.split_min_forwarded_ratio * 100:.0f}% forwarded)"
            ),
        }
        indicators.append(
            _build_indicator(
                feature,
                triggered=sev > 0,
                severity=sev,
                weight=TRANSACTION_WEIGHTS[feature],
                trigger=trigger_map[ptype],
                evidence_family=TX_EVIDENCE_FAMILY[feature],
                pattern_ids=pids,
                related_ids=related,
                evidence={
                    "pattern_type": ptype,
                    "pattern_ids": pids,
                    "pattern_count": len(relevant),
                    "best_pattern_strength_severity": _f(sev, 4),
                    "patterns": summaries,
                    "layer": "temporal_network_pattern",
                },
            )
        )

    return indicators


def detect_transaction_anomalies(
    transactions_df: pd.DataFrame,
    config: AnalysisConfig | None = None,
    patterns: list[dict[str, Any]] | None = None,
) -> pd.DataFrame:
    """Attach structured anomaly indicators to every transaction."""

    cfg = config or DEFAULT_CONFIG
    out = transactions_df.copy()
    tx_pattern_index = _patterns_by_tx(patterns)
    all_by_id = {str(p["pattern_id"]): p for p in (patterns or [])}
    indicator_lists: list[list[dict[str, Any]]] = []
    for _, row in out.iterrows():
        tx_id = str(row.get("transaction_id"))
        indicator_lists.append(
            _transaction_indicators_for_row(
                row, cfg, tx_pattern_index.get(tx_id, []), all_by_id
            )
        )
    out["indicators"] = indicator_lists
    out["triggered_features"] = [
        [ind["feature"] for ind in inds if ind["triggered"]] for inds in indicator_lists
    ]
    out["triggered_count"] = out["triggered_features"].map(len)
    out["pattern_ids"] = [
        sorted(
            {
                str(pid)
                for ind in inds
                for pid in ind.get("pattern_ids", [])
            }
        )
        for inds in indicator_lists
    ]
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
    related_direct_high: dict[str, int] = defaultdict(int)
    for row in transactions_df.itertuples(index=False):
        sender = str(row.sender_account)
        receiver = str(row.receiver_account)
        accounts = {sender, receiver}
        score = int(getattr(row, "risk_score", 0) or 0)
        level = getattr(row, "risk_level", None)
        for acct in accounts:
            related_scores[acct].append(score)
            if level == RISK_LEVEL_HIGH:
                related_high[acct] += 1
                # Direct involvement as sender is stronger exposure context than
                # merely receiving from a risky transaction.
                if acct == sender:
                    related_direct_high[acct] += 1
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
            "direct_sender_high_risk_count": related_direct_high.get(acct, 0),
            "max_related_risk": max(scores) if scores else 0,
            "top3_mean_risk": float(np.mean(top3)) if top3 else 0.0,
        }
    return stats


def _account_pattern_evidence(
    patterns: list[dict[str, Any]], account: str, ptype: str, role: str | None = None
) -> tuple[float, list[dict[str, Any]], list[str]]:
    matched = []
    for p in patterns:
        if p.get("pattern_type") != ptype:
            continue
        if account not in [str(a) for a in p.get("accounts", [])]:
            continue
        if role is not None and not _account_has_role(p, account, role):
            continue
        matched.append(p)
    if not matched:
        return 0.0, [], []
    matched.sort(key=lambda p: (-float(p.get("strength", 0.0)), str(p.get("pattern_id"))))
    best = float(matched[0].get("strength", 0.0))
    summaries = [_pattern_summary(p) for p in matched[:5]]
    pids = [str(p["pattern_id"]) for p in matched]
    return best, summaries, pids


def _account_indicators_for_row(
    row: pd.Series,
    config: AnalysisConfig,
    tx_stats: dict[str, Any],
    max_betweenness: float,
    account_patterns: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    indicators: list[dict[str, Any]] = []
    account = _s(row["account"])
    patterns = account_patterns or []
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
            trigger=(
                f"FIFO-matched forwarded volume ratio >= "
                f"{config.intermediary_min_forwarded_ratio:.0%}, pass-through >= "
                f"50%, at least one matched forwarded inflow; severity combines "
                f"forwarding share, delay speed and layering/fan-in support"
            ),
            evidence_family=ACCOUNT_EVIDENCE_FAMILY["intermediary_behavior"],
            evidence={
                "incoming_count": incoming,
                "outgoing_count": outgoing,
                "total_received": _f(row["total_received"], 2),
                "total_sent": _f(row["total_sent"], 2),
                "forwarded_incoming_count": fwd_count,
                "forwarded_matched_amount": _f(
                    row["forwarded_matched_amount"], 2
                ),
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
                "self_transfer_count_excluded": _i(
                    row.get("self_transfer_count")
                ),
            },
        )
    )

    # 2. Exposure to risky related transactions — contextual only, capped so
    # neighbour risk cannot by itself drive an account to Medium/High.
    max_tx = int(tx_stats.get("max_related_risk", 0) or 0)
    top3_mean = float(tx_stats.get("top3_mean_risk", 0.0) or 0.0)
    high_count = int(tx_stats.get("high_risk_count", 0) or 0)
    med_count = int(tx_stats.get("medium_risk_count", 0) or 0)
    raw_exposure_sev = min(
        1.0, 0.6 * (max_tx / 100.0) + 0.4 * (top3_mean / 100.0)
    )
    exposure_sev = min(0.5, raw_exposure_sev)
    exposure_triggered = bool(max_tx >= 40 or high_count >= 1)
    indicators.append(
        _build_indicator(
            "transaction_risk_exposure",
            triggered=exposure_triggered,
            severity=exposure_sev if exposure_triggered else 0.0,
            weight=ACCOUNT_WEIGHTS["transaction_risk_exposure"],
            trigger=(
                "context only: related transaction score >= 40 or any High; "
                "severity capped at 0.5 and weight 8 so neighbouring "
                "transaction risk cannot independently raise the account level"
            ),
            evidence_family=ACCOUNT_EVIDENCE_FAMILY["transaction_risk_exposure"],
            evidence={
                "related_transaction_count": int(
                    tx_stats.get("related_tx_count", 0) or 0
                ),
                "high_risk_transaction_count": high_count,
                "medium_risk_transaction_count": med_count,
                "direct_sender_high_risk_count": int(
                    tx_stats.get("direct_sender_high_risk_count", 0) or 0
                ),
                "max_related_transaction_risk": max_tx,
                "top3_mean_transaction_risk": _f(top3_mean, 2),
                "uncapped_exposure_severity": _f(raw_exposure_sev, 4),
                "severity_cap": 0.5,
                "context_only": True,
                "interpretation": (
                    "Retrospective cluster exposure context; not direct evidence "
                    "that this account controls or benefited from flagged flows."
                ),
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
            trigger=(
                f"at least one outgoing transfer >= "
                f"{config.amount_deviation_min_ratio:g}x leave-one-out sender "
                f"median with baseline confidence, among >= 2 outgoing transfers"
            ),
            evidence_family=ACCOUNT_EVIDENCE_FAMILY["amount_deviation_history"],
            evidence={
                "high_deviation_outgoing_count": high_dev,
                "outgoing_count": outgoing,
                "high_deviation_fraction": _f(dev_fraction, 4),
                "max_amount_deviation_ratio": _f(max_ratio, 3),
                "threshold_ratio": _f(config.amount_deviation_min_ratio, 2),
            },
        )
    )

    # 4. Rapid outgoing burst activity (threshold-anchored severity)
    max_out_1h = _i(row["max_outgoing_1h"])
    rapid_threshold = int(config.rapid_min_transactions)
    if max_out_1h >= rapid_threshold:
        burst_sev = min(
            1.0, 0.25 * (max_out_1h - rapid_threshold + 1)
        )
    else:
        burst_sev = 0.0
    indicators.append(
        _build_indicator(
            "rapid_activity_burst",
            triggered=burst_sev > 0,
            severity=burst_sev,
            weight=ACCOUNT_WEIGHTS["rapid_activity_burst"],
            trigger=(
                f"max outgoing transfers in trailing window >= "
                f"{rapid_threshold} (severity anchored to configured threshold, "
                f"not a fixed constant)"
            ),
            evidence_family=ACCOUNT_EVIDENCE_FAMILY["rapid_activity_burst"],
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
            trigger=(
                f"distinct non-self senders in a trailing "
                f"{config.fan_in_window_hours:g}h window >= {fanin_threshold}"
            ),
            evidence_family=ACCOUNT_EVIDENCE_FAMILY["counterparty_funneling"],
            evidence={
                "fan_in_window_max_distinct_senders": fan_in_max,
                "fan_out_window_max_distinct_receivers": _i(
                    row["fan_out_24h_max"]
                ),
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
    unique_in = _i(
        row.get("unique_in_neighbors", row["unique_incoming_counterparties"])
    )
    unique_out = _i(
        row.get("unique_out_neighbors", row["unique_outgoing_counterparties"])
    )
    network_sev = (
        min(1.0, float(np.log10(1.0 + betweenness * 500.0)))
        if betweenness > 0
        else 0.0
    )
    network_triggered = bool(
        unique_in >= 1 and unique_out >= 1 and betweenness > 0
    )
    indicators.append(
        _build_indicator(
            "network_intermediary_position",
            triggered=network_triggered,
            severity=network_sev if network_triggered else 0.0,
            weight=ACCOUNT_WEIGHTS["network_intermediary_position"],
            trigger=(
                "account has both incoming and outgoing neighbours and positive "
                "normalized betweenness centrality in the simple directed graph"
            ),
            evidence_family=ACCOUNT_EVIDENCE_FAMILY["network_intermediary_position"],
            evidence={
                "betweenness_centrality": _f(betweenness, 6),
                "pagerank": _f(pagerank, 6),
                "pagerank_method": "pure_python_weighted_power_iteration",
                "unique_incoming_neighbors": unique_in,
                "unique_outgoing_neighbors": unique_out,
                "degree_centrality": _f(row.get("degree_centrality"), 6),
                "dataset_max_betweenness": _f(max_betweenness, 6),
            },
        )
    )

    # 7. New account context (supporting context only, max 3 points)
    is_new = _b(row["is_new_account"])
    indicators.append(
        _build_indicator(
            "new_account_context",
            triggered=is_new,
            severity=1.0 if is_new else 0.0,
            weight=ACCOUNT_WEIGHTS["new_account_context"],
            trigger=(
                f"minimum observed sender account age < "
                f"{int(config.new_account_age_days)} days (supporting context "
                f"only)"
            ),
            evidence_family=ACCOUNT_EVIDENCE_FAMILY["new_account_context"],
            evidence={
                "sender_age_days_min": _f(row.get("sender_age_days_min"), 1),
                "new_account_threshold_days": int(config.new_account_age_days),
                "is_new_account": is_new,
            },
        )
    )

    # 8. Repeated near-identical transfer activity
    rep_clusters = _i(row.get("repeated_transfer_cluster_count"))
    rep_max_sev = float(row.get("repeated_transfer_max_severity", 0.0) or 0.0)
    rep_sev = min(1.0, rep_max_sev + 0.05 * max(0, rep_clusters - 1))
    rep_pats = [
        p for p in patterns
        if p.get("pattern_type") == "repeated_transfer"
        and account in [str(a) for a in p.get("accounts", [])]
    ]
    rep_pids = sorted(str(p["pattern_id"]) for p in rep_pats)
    indicators.append(
        _build_indicator(
            "repeated_transfer_activity",
            triggered=bool(rep_clusters >= 1 and rep_sev > 0),
            severity=rep_sev if rep_clusters >= 1 else 0.0,
            weight=ACCOUNT_WEIGHTS["repeated_transfer_activity"],
            trigger=(
                f"account participates in >= 1 repeated same-pair transfer group "
                f"(>= {int(config.repeated_transfer_min_count)} near-identical "
                f"transfers within {config.repeated_transfer_window_hours:g}h)"
            ),
            evidence_family=ACCOUNT_EVIDENCE_FAMILY["repeated_transfer_activity"],
            pattern_ids=rep_pids,
            related_ids=rep_pids,
            evidence={
                "cluster_count": rep_clusters,
                "outgoing_cluster_count": _i(
                    row.get("repeated_transfer_outgoing_cluster_count")
                ),
                "incoming_cluster_count": _i(
                    row.get("repeated_transfer_incoming_cluster_count")
                ),
                "max_group_size": _i(row.get("repeated_transfer_max_group_size")),
                "max_severity": _f(rep_max_sev, 4),
                "outgoing_total_amount": _f(
                    row.get("repeated_transfer_total_amount"), 2
                ),
                "patterns": [_pattern_summary(p) for p in rep_pats[:5]],
                "limitations": "Recurring legitimate payments/instalments can match.",
            },
        )
    )

    # 8b. Repeated round-amount structuring activity
    round_clusters = _i(row.get("repeated_transfer_round_cluster_count"))
    round_max_sev = float(
        row.get("repeated_transfer_round_max_severity", 0.0) or 0.0
    )
    round_sev = min(1.0, round_max_sev + 0.05 * max(0, round_clusters - 1))
    round_pats = [
        p for p in patterns
        if p.get("pattern_type") == "repeated_transfer"
        and account in [str(a) for a in p.get("accounts", [])]
    ]
    round_pids = sorted(str(p["pattern_id"]) for p in round_pats)
    indicators.append(
        _build_indicator(
            "structuring_round_activity",
            triggered=bool(round_clusters >= 1 and round_sev > 0),
            severity=round_sev if round_clusters >= 1 else 0.0,
            weight=ACCOUNT_WEIGHTS["structuring_round_activity"],
            trigger=(
                f"account participates in >= 1 repeated same-pair transfer group "
                f"whose amounts are clustered near multiples of "
                f"{config.repeated_transfer_round_step:,.0f} KZT within "
                f"{config.repeated_transfer_round_tolerance * 100:.1f}%"
            ),
            evidence_family=ACCOUNT_EVIDENCE_FAMILY["structuring_round_activity"],
            pattern_ids=round_pids,
            related_ids=round_pids,
            evidence={
                "round_cluster_count": round_clusters,
                "max_severity": _f(round_max_sev, 4),
                "round_step": float(config.repeated_transfer_round_step),
                "round_tolerance": float(config.repeated_transfer_round_tolerance),
                "patterns": [_pattern_summary(p) for p in round_pats[:5]],
                "limitations": "Round amounts are common in legitimate payments.",
            },
        )
    )

    # 9. Coordinated amount collection
    cam_senders = _i(row.get("coordinated_amount_max_senders"))
    cam_count = _i(row.get("coordinated_amount_pattern_count"))
    cam_max_sev = float(
        row.get("coordinated_amount_max_severity", 0.0) or 0.0
    )
    cam_pat_sev, cam_summaries, cam_pids = _account_pattern_evidence(
        patterns, account, "coordinated_amount", "collection"
    )
    cam_sev = max(cam_max_sev, cam_pat_sev)
    cam_triggered = bool(
        cam_count >= 1
        and cam_senders >= int(config.coordinated_amount_min_senders)
    )
    indicators.append(
        _build_indicator(
            "coordinated_amount_collection",
            triggered=cam_triggered,
            severity=cam_sev if cam_triggered else 0.0,
            weight=ACCOUNT_WEIGHTS["coordinated_amount_collection"],
            trigger=(
                f"receiver collects near-identical amounts from >= "
                f"{int(config.coordinated_amount_min_senders)} distinct senders "
                f"within {config.coordinated_amount_window_hours:g}h"
            ),
            evidence_family=ACCOUNT_EVIDENCE_FAMILY["coordinated_amount_collection"],
            pattern_ids=cam_pids,
            related_ids=cam_pids,
            evidence={
                "pattern_count": cam_count,
                "max_distinct_senders": cam_senders,
                "max_transfer_count": _i(
                    row.get("coordinated_amount_max_transfer_count")
                ),
                "total_amount": _f(
                    row.get("coordinated_amount_total_amount"), 2
                ),
                "max_severity": _f(cam_max_sev, 4),
                "patterns": cam_summaries,
                "limitations": (
                    "Merchant/subscription collections or shared bills can match."
                ),
            },
        )
    )

    # 10. Account-takeover-like burst
    tob_count = _i(row.get("takeover_burst_count"))
    tob_sev_col = float(row.get("takeover_burst_max_severity", 0.0) or 0.0)
    tob_pat_sev, tob_summaries, tob_pids = _account_pattern_evidence(
        patterns, account, "takeover_burst", "source"
    )
    tob_sev = max(tob_sev_col, tob_pat_sev)
    indicators.append(
        _build_indicator(
            "account_takeover_burst",
            triggered=bool(tob_count >= 1 and tob_sev > 0),
            severity=tob_sev if tob_count >= 1 else 0.0,
            weight=ACCOUNT_WEIGHTS["account_takeover_burst"],
            trigger=(
                f"sender burst >= {int(config.takeover_burst_min_transactions)} "
                f"outgoing transfers in <= "
                f"{config.takeover_burst_max_duration_minutes:g} min with "
                f"nighttime >= {config.takeover_burst_min_night_fraction:.2f} "
                f"and new-recipient fraction >= "
                f"{config.takeover_burst_min_new_recipient_fraction:.2f}"
            ),
            evidence_family=ACCOUNT_EVIDENCE_FAMILY["account_takeover_burst"],
            pattern_ids=tob_pids,
            related_ids=tob_pids,
            evidence={
                "burst_count": tob_count,
                "max_transactions_in_burst": _i(
                    row.get("takeover_burst_max_tx_count")
                ),
                "max_burst_amount": _f(
                    row.get("takeover_burst_max_total_amount"), 2
                ),
                "max_night_fraction": _f(
                    row.get("takeover_burst_max_night_fraction"), 4
                ),
                "max_new_recipient_fraction": _f(
                    row.get("takeover_burst_max_new_recipient_fraction"), 4
                ),
                "max_anomaly_ratio": _f(
                    row.get("takeover_burst_max_anomaly_ratio"), 3
                ),
                "max_severity": _f(tob_sev_col, 4),
                "patterns": tob_summaries,
                "limitations": (
                    "Retrospective pattern; not proof of account takeover."
                ),
            },
        )
    )

    # 11. Aggregation hub behavior
    agg_sev, agg_summaries, agg_pids = _account_pattern_evidence(
        patterns, account, "aggregation", "collection"
    )
    agg_ev = (
        agg_summaries[0].get("explanation", "") if agg_summaries else ""
    )
    indicators.append(
        _build_indicator(
            "aggregation_hub_behavior",
            triggered=agg_sev > 0,
            severity=agg_sev,
            weight=ACCOUNT_WEIGHTS["aggregation_hub_behavior"],
            trigger=(
                f"account is collection hub of an aggregation pattern: recent "
                f"FIFO-matched inflows from >= "
                f"{config.aggregation_min_senders} distinct senders fund "
                f"outgoing transfer(s)"
            ),
            evidence_family=ACCOUNT_EVIDENCE_FAMILY["aggregation_hub_behavior"],
            pattern_ids=agg_pids,
            related_ids=agg_pids,
            evidence={
                "pattern_count": len(agg_pids),
                "best_strength": _f(agg_sev, 4),
                "patterns": agg_summaries,
                "summary": agg_ev,
                "limitations": "Collection/consolidation can be legitimate treasury activity.",
            },
        )
    )

    # 12. Split-flow distribution behavior
    spl_sev, spl_summaries, spl_pids = _account_pattern_evidence(
        patterns, account, "split", "distribution"
    )
    indicators.append(
        _build_indicator(
            "split_flow_behavior",
            triggered=spl_sev > 0,
            severity=spl_sev,
            weight=ACCOUNT_WEIGHTS["split_flow_behavior"],
            trigger=(
                f"account is distribution hub of a split-flow pattern: a matched "
                f"inflow funds >= {config.split_min_recipients} outgoing "
                f"recipients (>= {config.split_min_forwarded_ratio * 100:.0f}% "
                f"forwarded)"
            ),
            evidence_family=ACCOUNT_EVIDENCE_FAMILY["split_flow_behavior"],
            pattern_ids=spl_pids,
            related_ids=spl_pids,
            evidence={
                "pattern_count": len(spl_pids),
                "best_strength": _f(spl_sev, 4),
                "patterns": spl_summaries,
                "limitations": "Payroll/treasury disbursements can share this shape.",
            },
        )
    )

    # 13. Circular-flow participation
    cir_sev, cir_summaries, cir_pids = _account_pattern_evidence(
        patterns, account, "circular", "circular"
    )
    indicators.append(
        _build_indicator(
            "circular_flow_participation",
            triggered=cir_sev > 0,
            severity=cir_sev,
            weight=ACCOUNT_WEIGHTS["circular_flow_participation"],
            trigger=(
                "account participates in a timed, amount-consistent directed "
                "cycle returning to origin"
            ),
            evidence_family=ACCOUNT_EVIDENCE_FAMILY["circular_flow_participation"],
            pattern_ids=cir_pids,
            related_ids=cir_pids,
            evidence={
                "pattern_count": len(cir_pids),
                "best_strength": _f(cir_sev, 4),
                "patterns": cir_summaries,
                "limitations": (
                    "Refunds/netting/settlement can form round-trip flows; not "
                    "proof of layering."
                ),
            },
        )
    )

    # 14. Linear-flow intermediary participation
    lin_sev, lin_summaries, lin_pids = _account_pattern_evidence(
        patterns, account, "linear", "intermediary"
    )
    indicators.append(
        _build_indicator(
            "linear_flow_participation",
            triggered=lin_sev > 0,
            severity=lin_sev,
            weight=ACCOUNT_WEIGHTS["linear_flow_participation"],
            trigger=(
                "account is an internal intermediary of a validated linear "
                "temporal flow pattern"
            ),
            evidence_family=ACCOUNT_EVIDENCE_FAMILY["linear_flow_participation"],
            pattern_ids=lin_pids,
            related_ids=lin_pids,
            evidence={
                "pattern_count": len(lin_pids),
                "best_strength": _f(lin_sev, 4),
                "patterns": lin_summaries,
                "limitations": (
                    "Linear flow is timing/amount consistency evidence, not proof "
                    "of fund provenance."
                ),
            },
        )
    )

    return indicators


def detect_account_anomalies(
    accounts_df: pd.DataFrame,
    transactions_df: pd.DataFrame,
    config: AnalysisConfig | None = None,
    patterns: list[dict[str, Any]] | None = None,
) -> pd.DataFrame:
    """Attach structured account-level indicators to every account."""

    cfg = config or DEFAULT_CONFIG
    out = accounts_df.copy()
    tx_stats = _related_transaction_stats(transactions_df)
    if "betweenness_centrality" in out.columns:
        max_betweenness = float(
            out["betweenness_centrality"].fillna(0).max()
        )
    else:
        max_betweenness = 0.0
    acct_pattern_index = _patterns_by_account(patterns)

    all_indicators: list[list[dict[str, Any]]] = []
    for _, row in out.iterrows():
        account = str(row["account"])
        all_indicators.append(
            _account_indicators_for_row(
                row,
                cfg,
                tx_stats.get(account, {}),
                max_betweenness,
                acct_pattern_index.get(account, []),
            )
        )
    out["indicators"] = all_indicators
    out["triggered_features"] = [
        [ind["feature"] for ind in inds if ind["triggered"]]
        for inds in all_indicators
    ]
    out["triggered_count"] = out["triggered_features"].map(len)
    out["pattern_ids"] = [
        sorted(
            {
                str(pid)
                for ind in inds
                for pid in ind.get("pattern_ids", [])
            }
        )
        for inds in all_indicators
    ]
    return out
