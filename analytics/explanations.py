"""Deterministic, evidence-backed explanations for transactions and accounts.

Milestone 2A keeps 1–3 concise reasons per entity, grounded exclusively in the
computed evidence records (feature, trigger, severity, evidence, effective
contribution, evidence family, related IDs, pattern IDs). Wording distinguishes
direct sender/receiver evidence from retrospective cluster exposure and never
claims confirmed fraud, guilt or proven fund tracing.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

from core.config import AnalysisConfig, DEFAULT_CONFIG
from core.constants import MAX_REASON_COUNT, PATTERN_TYPE_LABELS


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


def _pattern_reason_from_evidence(
    ev: dict[str, Any], fallback_label: str
) -> str:
    patterns = ev.get("patterns") or []
    pids = ev.get("pattern_ids") or []
    if patterns:
        p = patterns[0]
        ptype = PATTERN_TYPE_LABELS.get(
            str(p.get("pattern_type")), str(p.get("pattern_type"))
        )
        base = str(p.get("explanation") or "").strip()
        if not base:
            base = "Pattern membership supported by timing/amount evidence."
        overlap = p.get("overlap", {}) or {}
        overlap_ids = overlap.get("pattern_ids", []) if isinstance(overlap, dict) else []
        overlap_text = (
            f" Overlaps with {', '.join(overlap_ids[:4])}." if overlap_ids else ""
        )
        limitation = str(p.get("limitations") or "").strip()
        limit_text = f" Limitation: {limitation}" if limitation else ""
        prefix = (
            f"{ptype} {p.get('pattern_id')} (strength "
            f"{float(p.get('strength', 0.0) or 0.0):.2f}): "
            if p.get("pattern_id")
            else f"{ptype}: "
        )
        return prefix + base + overlap_text + limit_text
    if pids:
        return (
            f"{fallback_label}: linked pattern ID(s) {', '.join(map(str, pids))} "
            f"provide timing/amount evidence requiring review (not proof of illicit intent)."
        )
    return f"{fallback_label} was supported by computed timing/amount evidence."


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
        conf = ev.get("baseline_confidence")
        conf_text = (
            f" (baseline confidence {float(conf) * 100:.0f}%; leave-one-out median)"
            if conf is not None
            else " (leave-one-out median)"
        )
        prior_text = ""
        if ev.get("sender_prior_median_outgoing_amount") is not None:
            prior_text = (
                f" Historical prior-only median: "
                f"{format_kzt(ev.get('sender_prior_median_outgoing_amount'))}."
            )
        return (
            f"Transfer amount ({format_kzt(ev.get('transaction_amount'))}) is "
            f"approximately {float(ratio):.1f} times the sender's leave-one-out median "
            f"outgoing amount ({format_kzt(ev.get('sender_median_outgoing_amount'))}; "
            f"threshold {float(ev.get('threshold_ratio') or config.amount_deviation_min_ratio):.1f}x){conf_text}.{prior_text}"
        )
    if feature == "nighttime_activity":
        hour = int(ev.get("hour") or 0)
        minute = int(float(ev.get("minute_of_day") or 0) % 60)
        start = int(ev.get("night_start_hour", config.night_start_hour))
        end = int(ev.get("night_end_hour", config.night_end_hour))
        return (
            f"Transaction occurred at {hour:02d}:{minute:02d}, inside the configured "
            f"nighttime window ({start:02d}:00-{min(end, 24):02d}:00); this is a "
            f"supporting context indicator only and requires review alongside other evidence."
        )
    if feature == "rapid_outgoing":
        return (
            f"Sender made {int(ev.get('sender_outgoing_count_window') or 0)} outgoing "
            f"transfers totaling {format_kzt(ev.get('sender_outgoing_amount_window'))} "
            f"within a {int(ev.get('window_minutes') or config.rapid_window_minutes)}-minute "
            f"trailing window around this transaction (threshold: "
            f"{int(ev.get('threshold_count') or config.rapid_min_transactions)} transfers; "
            f"self-transfers excluded)."
        )
    if feature == "new_recipient":
        receiver = ev.get("receiver_account", "unknown")
        prior_out = int(ev.get("sender_prior_outgoing_transactions") or 0)
        if prior_out == 0:
            return (
                f"Recipient {receiver} is new to this sender; this is the sender's "
                f"first observed outgoing transfer in the dataset (context only)."
            )
        return (
            f"Recipient {receiver} is new to this sender: no prior outgoing transfer "
            f"to this account among the sender's {prior_out} earlier outgoing "
            f"transaction(s) (context only)."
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
                f"on the sender side, recent strictly-earlier inflows totaled "
                f"{format_kzt(total_in)} and this transfer "
                f"({format_kzt(ev.get('transaction_amount', row.get('amount')))}) "
                f"occurred {_fmt_minutes(gap)} later (coverage {_fmt_pct(coverage)}; "
                f"window {window:g}h)"
            )
        if direction in {"receiver_forwarded_within_window", "both"}:
            forwarded = ev.get("receiver_forwarded_amount")
            ratio = ev.get("receiver_forwarded_ratio")
            delay = ev.get("receiver_first_forward_delay_minutes")
            parts.append(
                f"on the receiver side, bounded FIFO matching allocates "
                f"{format_kzt(forwarded)} ({_fmt_pct(ratio)} of this transfer) to "
                f"outgoing transfers within {_fmt_minutes(delay)} (window {window:g}h)"
            )
        if not parts:
            parts.append(
                "timing and FIFO amount allocation are compatible with possible "
                f"rapid pass-through within a {window:g}-hour window"
            )
        matched_ids = ev.get("matched_transaction_ids") or []
        id_text = (
            f" Matched transaction ID(s): {', '.join(map(str, matched_ids[:8]))}."
            if matched_ids
            else ""
        )
        return (
            "Possible rapid pass-through (timing/amount allocation evidence, not proof "
            "of fund provenance): " + "; ".join(parts) + "." + id_text
        )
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
            f"Near-identical amount layering evidence: this transfer's amount "
            f"({format_kzt(row.get('amount'))}) differs by only "
            f"{_fmt_pct(diff, 1)} from {matched_text} on the adjacent chronological hop "
            f"within the configured {float(ev.get('window_hours') or config.layering_window_hours):g}-hour "
            f"window (threshold {_fmt_pct(ev.get('max_allowed_relative_difference'), 0)}); "
            f"amount similarity is not proof of fund tracing."
        )
    if feature == "coordinated_fanin":
        return (
            f"Coordinated fan-in: receiver {ev.get('receiver_account', 'unknown')} "
            f"received transfers from {int(ev.get('distinct_senders_in_window') or 0)} "
            f"distinct non-self senders totaling {format_kzt(ev.get('window_inflow_total'))} "
            f"within {float(ev.get('window_hours') or config.fan_in_window_hours):g} "
            f"hours up to this transaction (threshold: "
            f"{int(ev.get('threshold_distinct_senders') or config.fan_in_min_distinct_senders)} senders)."
        )
    if feature == "repeated_near_identical":
        pid = ev.get("pattern_id", "")
        return (
            f"Repeated near-identical transfers: sender made "
            f"{int(ev.get('transfer_count') or 0)} transfers to the same recipient within "
            f"{float(ev.get('window_hours') or 0):g}h totaling "
            f"{format_kzt(ev.get('total_amount'))} (relative amount range "
            f"{_fmt_pct(ev.get('relative_amount_range'), 1)}"
            + (f"; pattern {pid}" if pid else "")
            + "). Recurring instalments or scheduled payments can look similar; human review required."
        )
    if feature == "structuring_round_amounts":
        pid = ev.get("pattern_id", "")
        return (
            f"Round-amount structuring evidence: the repeated transfer group "
            f"({int(ev.get('transfer_count') or 0)} transfers, "
            f"{format_kzt(ev.get('total_amount'))}) has amounts clustered near multiples "
            f"of {format_kzt(ev.get('round_step'))} within "
            f"{_fmt_pct(ev.get('round_tolerance'), 1)} tolerance"
            + (f" (pattern {pid})" if pid else "")
            + "; round amounts alone are common in legitimate payments."
        )
    if feature == "coordinated_amount_similarity":
        pid = ev.get("pattern_id", "")
        return (
            f"Coordinated multi-sender amount similarity: {int(ev.get('distinct_senders') or 0)} "
            f"distinct senders sent {int(ev.get('transfer_count') or 0)} near-identical "
            f"transfers totaling {format_kzt(ev.get('total_amount'))} within "
            f"{float(ev.get('window_hours') or 0):g}h (relative amount range "
            f"{_fmt_pct(ev.get('relative_amount_range'), 1)}"
            + (f"; pattern {pid}" if pid else "")
            + "). Merchant collections, shared bills or payroll can look similar; not proof of smurfing."
        )
    if feature == "account_takeover_burst":
        pid = ev.get("pattern_id", "")
        ratio = ev.get("anomaly_ratio_vs_median")
        ratio_text = (
            f"; burst mean was {float(ratio):.2f}x the sender's median other outgoing amount"
            if ratio is not None
            else ""
        )
        return (
            f"Account-takeover-like burst evidence: sender made {int(ev.get('transfer_count') or 0)} "
            f"outgoing transfers totaling {format_kzt(ev.get('total_amount'))} within "
            f"{_fmt_minutes(ev.get('duration_minutes'))}; "
            f"{_fmt_pct(ev.get('night_fraction'), 0)} occurred at night and "
            f"{_fmt_pct(ev.get('new_recipient_fraction'), 0)} went to new recipients"
            f"{ratio_text}" + (f" (pattern {pid})" if pid else "")
            + ". Travel, emergencies or family support can resemble this pattern; not proof of account takeover."
        )
    if feature in {"linear_flow", "circular_flow", "aggregation_flow", "split_flow"}:
        return _pattern_reason_from_evidence(ev, ind.get("label", feature))
    trigger = ind.get("trigger", "")
    return (
        f"Indicator '{ind.get('label', feature)}' was triggered "
        + (f"({trigger})" if trigger else "")
        + "; requires review alongside other evidence."
    )


def _account_reason(
    feature: str,
    ind: dict[str, Any],
    row: pd.Series,
    config: AnalysisConfig,
) -> str:
    ev = ind.get("evidence", {})
    if feature == "intermediary_behavior":
        ratio = ev.get("forwarded_volume_ratio")
        matched = ev.get("forwarded_matched_amount")
        min_delay = ev.get("min_forward_delay_minutes")
        layering = int(ev.get("layering_event_count") or 0)
        fanin = int(ev.get("fan_in_24h_max") or 0)
        delay_text = (
            f"within {_fmt_minutes(min_delay)} (fastest matched hop)"
            if min_delay is not None
            else "within the configured forwarding window"
        )
        return (
            f"Possible intermediary behavior requiring review (FIFO timing/amount "
            f"allocation evidence, not proof of fund provenance): account received "
            f"{format_kzt(ev.get('total_received'))} across "
            f"{int(ev.get('incoming_count') or 0)} incoming transfers and FIFO matching "
            f"attributes about {_fmt_pct(ratio)} ({format_kzt(matched)}) to outgoing "
            f"transfers {delay_text}; {layering} related transfer(s) showed near-identical "
            f"layering amounts"
            + (f" and up to {fanin} distinct senders appeared in a 24-hour inflow window" if fanin >= 3 else "")
            + "."
        )
    if feature == "transaction_risk_exposure":
        return (
            f"Retrospective cluster exposure context only (not direct evidence of account "
            f"control): account is associated with "
            f"{int(ev.get('high_risk_transaction_count') or 0)} high-risk and "
            f"{int(ev.get('medium_risk_transaction_count') or 0)} medium-risk "
            f"transaction(s) out of {int(ev.get('related_transaction_count') or 0)} "
            f"related transactions (highest transaction score "
            f"{int(ev.get('max_related_transaction_risk') or 0)}; mean of top three "
            f"{float(ev.get('top3_mean_transaction_risk') or 0):.1f}; contribution capped)."
        )
    if feature == "amount_deviation_history":
        return (
            f"{int(ev.get('high_deviation_outgoing_count') or 0)} of "
            f"{int(ev.get('outgoing_count') or 0)} outgoing transfers "
            f"({_fmt_pct(ev.get('high_deviation_fraction'))}) were at least "
            f"{float(ev.get('threshold_ratio') or config.amount_deviation_min_ratio):.1f}x "
            f"the sender's leave-one-out typical outgoing amount (maximum "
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
            f"consistent with a concentrated collection pattern."
        )
    if feature == "network_intermediary_position":
        return (
            f"Account occupies a connector position in the simple directed transaction "
            f"graph (betweenness centrality {float(ev.get('betweenness_centrality') or 0):.4f}, "
            f"weighted PageRank {float(ev.get('pagerank') or 0):.4f} via pure-Python power "
            f"iteration) with both incoming and outgoing relationships."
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
    if feature == "repeated_transfer_activity":
        return (
            f"Repeated near-identical transfer activity: account participates in "
            f"{int(ev.get('cluster_count') or 0)} repeated same-pair transfer group(s) "
            f"(max group size {int(ev.get('max_group_size') or 0)}; outgoing clusters "
            f"{int(ev.get('outgoing_cluster_count') or 0)}, incoming clusters "
            f"{int(ev.get('incoming_cluster_count') or 0)}); "
            + _pattern_reason_from_evidence(ev, "Repeated transfer pattern")
        )
    if feature == "structuring_round_activity":
        return (
            f"Repeated round-amount structuring activity: account participates in "
            f"{int(ev.get('round_cluster_count') or 0)} repeated same-pair transfer "
            f"group(s) with amounts near multiples of {format_kzt(ev.get('round_step'))} "
            f"within {_fmt_pct(ev.get('round_tolerance'), 1)} tolerance; "
            + _pattern_reason_from_evidence(ev, "Structuring pattern")
        )
    if feature == "coordinated_amount_collection":
        return (
            f"Coordinated amount collection: receiver collected near-identical amounts "
            f"from up to {int(ev.get('max_distinct_senders') or 0)} distinct senders "
            f"(total {format_kzt(ev.get('total_amount'))}); "
            + _pattern_reason_from_evidence(ev, "Coordinated amount pattern")
        )
    if feature == "account_takeover_burst":
        return (
            f"Account-takeover-like burst pattern: up to "
            f"{int(ev.get('max_transactions_in_burst') or 0)} outgoing transfers totaling "
            f"{format_kzt(ev.get('max_burst_amount'))} with "
            f"{_fmt_pct(ev.get('max_night_fraction'))} nighttime activity and "
            f"{_fmt_pct(ev.get('max_new_recipient_fraction'))} to new recipients; "
            + _pattern_reason_from_evidence(ev, "Takeover burst pattern")
        )
    if feature == "aggregation_hub_behavior":
        return (
            f"Aggregation hub behavior: account acts as a collection hub matching recent "
            f"inflows from multiple senders to outgoing transfers; "
            + _pattern_reason_from_evidence(ev, "Aggregation pattern")
        )
    if feature == "split_flow_behavior":
        return (
            f"Split-flow distribution behavior: account distributes a matched inflow to "
            f"multiple recipients; "
            + _pattern_reason_from_evidence(ev, "Split-flow pattern")
        )
    if feature == "circular_flow_participation":
        return (
            f"Circular-flow participation: "
            + _pattern_reason_from_evidence(ev, "Circular flow pattern")
        )
    if feature == "linear_flow_participation":
        return (
            f"Linear-flow intermediary participation: "
            + _pattern_reason_from_evidence(ev, "Linear flow pattern")
        )
    return (
        f"Account indicator '{ind.get('label', feature)}' was triggered and requires further review."
    )


def _baseline_transaction_reason(row: pd.Series, config: AnalysisConfig) -> str:
    amount = format_kzt(row.get("amount"))
    out_count = int(row.get("sender_outgoing_count", 1) or 1)
    if out_count >= 2:
        median = format_kzt(row.get("sender_median_outgoing_amount"))
        return (
            f"No unusual indicator was triggered: the transfer of {amount} is "
            f"consistent with the sender's leave-one-out typical outgoing amount "
            f"(median {median}) and no rapid forwarding, burst activity, layering "
            f"match, structured repetition, circular/split/aggregation flow or "
            f"coordinated fan-in pattern was observed."
        )
    return (
        f"No unusual indicator was triggered: this transfer of {amount} shows no "
        f"rapid forwarding, burst activity, layering match, structured repetition, "
        f"network pattern or coordinated fan-in pattern (the sender has only one "
        f"outgoing transaction, so no amount baseline is available)."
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
    transactions_df: pd.DataFrame,
    config: AnalysisConfig | None = None,
    patterns: list[dict[str, Any]] | None = None,
) -> pd.DataFrame:
    """Attach 1–3 evidence-based reasons and combined explanation per transaction."""

    cfg = config or DEFAULT_CONFIG
    _ = patterns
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
                "circular_flow",
                "aggregation_flow",
                "split_flow",
                "linear_flow",
                "repeated_near_identical",
                "structuring_round_amounts",
                "coordinated_amount_similarity",
                "account_takeover_burst",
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
    additional: list[list[str]] = []

    for _, row in out.iterrows():
        indicators = list(row["indicators"])
        processed: list[dict[str, Any]] = []
        for ind in indicators:
            ind_copy = dict(ind)
            if ind_copy.get("triggered"):
                reason = _transaction_reason(
                    str(ind_copy["feature"]), ind_copy, row, amount_by_tx, cfg
                )
                ind_copy["explanation"] = reason
            else:
                ind_copy["explanation"] = "Not triggered."
            processed.append(ind_copy)
        processed.sort(key=lambda x: _feature_order(x, order_map))
        triggered = [ind for ind in processed if ind.get("triggered")]
        top = triggered[:MAX_REASON_COUNT]
        omitted = triggered[MAX_REASON_COUNT:]
        reasons = [str(ind["explanation"]) for ind in top]
        if not reasons:
            reasons = [_baseline_transaction_reason(row, cfg)]
        new_indicators.append(triggered + [ind for ind in processed if not ind.get("triggered")])
        all_reasons.append(reasons)
        explanations.append(" ".join(reasons))
        additional.append(
            [f"{ind.get('feature')}: {ind.get('label', '')}" for ind in omitted]
        )

    out["indicators"] = new_indicators
    out["reasons"] = all_reasons
    out["explanation"] = explanations
    out["additional_triggered_features"] = additional
    return out


def generate_account_explanations(
    accounts_df: pd.DataFrame, config: AnalysisConfig | None = None
) -> pd.DataFrame:
    """Attach 1–3 evidence-based reasons and combined explanation per account."""

    cfg = config or DEFAULT_CONFIG
    out = accounts_df.copy()
    account_order = {
        "intermediary_behavior": 0,
        "circular_flow_participation": 1,
        "aggregation_hub_behavior": 2,
        "split_flow_behavior": 3,
        "linear_flow_participation": 4,
        "account_takeover_burst": 5,
        "coordinated_amount_collection": 6,
        "repeated_transfer_activity": 7,
        "structuring_round_activity": 8,
        "transaction_risk_exposure": 9,
        "network_intermediary_position": 9,
        "amount_deviation_history": 10,
        "rapid_activity_burst": 11,
        "counterparty_funneling": 12,
        "new_account_context": 13,
    }

    all_reasons: list[list[str]] = []
    explanations: list[str] = []
    new_indicators: list[list[dict[str, Any]]] = []
    additional: list[list[str]] = []

    for _, row in out.iterrows():
        indicators = list(row["indicators"])
        processed: list[dict[str, Any]] = []
        for ind in indicators:
            ind_copy = dict(ind)
            if ind_copy.get("triggered"):
                reason = _account_reason(
                    str(ind_copy["feature"]), ind_copy, row, cfg
                )
                ind_copy["explanation"] = reason
            else:
                ind_copy["explanation"] = "Not triggered."
            processed.append(ind_copy)
        processed.sort(key=lambda x: _feature_order(x, account_order))
        triggered = [ind for ind in processed if ind.get("triggered")]
        top = triggered[:MAX_REASON_COUNT]
        omitted = triggered[MAX_REASON_COUNT:]
        reasons = [str(ind["explanation"]) for ind in top]
        if not reasons:
            reasons = [_baseline_account_reason(row)]
        new_indicators.append(triggered + [ind for ind in processed if not ind.get("triggered")])
        all_reasons.append(reasons)
        explanations.append(" ".join(reasons))
        additional.append(
            [f"{ind.get('feature')}: {ind.get('label', '')}" for ind in omitted]
        )

    out["indicators"] = new_indicators
    out["reasons"] = all_reasons
    out["explanation"] = explanations
    out["additional_triggered_features"] = additional
    return out
