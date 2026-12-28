"""Canonical read-only investigation evidence service (Milestone 2B Stage 2).

Consumes an existing ``AnalysisResult`` and constructs deterministic, bounded,
JSON-serializable evidence packets for transactions, accounts, patterns, chains
and communities. It never calculates replacement risk scores or mutates the
canonical result.

Every packet includes canonical score/level, roles, structured indicator
contributions, deterministic explanations, bounded related transaction/account/
pattern evidence, chronological events, limitations, plausible alternative
explanations and provenance references (e.g. "Transaction T000755",
"Account ACC0188", "Pattern PAT-CIR-002", "Chain CHAIN-001").
"""

from __future__ import annotations

import hashlib
import json
import math
from collections import defaultdict
from typing import Any

import numpy as np
import pandas as pd

from analytics.risk_scoring import classify_risk_level
from core.exceptions import TraceLiteError
from core.constants import (
    ACCOUNT_ROLES,
    PATTERN_TYPE_LABELS,
    PATTERN_TYPES,
)

# Bounds (kept small for safe UI/LLM evidence minimization)
MAX_RELATED_TRANSACTIONS = 25
MAX_RELATED_ACCOUNTS = 20
MAX_RELATED_PATTERNS = 15
MAX_RELATED_CHAINS = 10
MAX_INDICATOR_LIST = 30
MAX_STRING_LENGTH = 700
MAX_LIST_ITEMS = 12

GLOBAL_LIMITATIONS = [
    "Canonical risk scores and detected patterns are retrospective analytical indicators, not proof of fraud, guilt, fund provenance or account control.",
    "Organizer ground-truth fraud labels are withheld from participants; no precision, recall or accuracy metric is claimed.",
    "FIFO monetary matching allocates recent inflows to outflows as a bounded auditable hypothesis; matched flows do not establish definitive fund provenance.",
    "Pattern engines use configurable temporal and amount heuristics; legitimate activity can resemble patterns and human analyst review is required.",
]

PATTERN_ALTERNATIVES: dict[str, list[str]] = {
    "linear": [
        "Legitimate multi-party settlement, supplier payment chains or cash-management transfers can preserve amounts closely across hops.",
        "Intermediary accounts may be authorized payment processors or shared business accounts.",
    ],
    "circular": [
        "Refunds, returns, netting, settlement corrections or two-way business arrangements can create round-trip flows.",
        "Internal transfers between related wallets/accounts can return funds to the origin.",
    ],
    "aggregation": [
        "Treasury consolidation, merchant settlement, shared bill collection or business revenue pooling can aggregate inflows before an outgoing payment.",
    ],
    "split": [
        "Payroll batches, supplier disbursements, treasury allocation or family support can split an incoming amount across recipients.",
    ],
    "repeated_transfer": [
        "Instalment payments, rent, subscriptions, recurring supplier invoices or scheduled savings transfers can repeat near-identical amounts.",
    ],
    "coordinated_amount": [
        "Merchant collections, shared bills, subscription fees, payroll deductions or group payments can involve similar amounts from multiple senders.",
    ],
    "takeover_burst": [
        "Travel, emergencies, family support, account recovery/authorized access or batch payments can produce rapid nighttime transfers to new recipients.",
    ],
}

FEATURE_ALTERNATIVES: dict[str, list[str]] = {
    "amount_deviation": [
        "A one-off large purchase, contract settlement, property payment or salary/bonus can exceed a sender's typical amount.",
    ],
    "fast_forwarding": [
        "The account may be paying onward funds just received for legitimate settlement, supplier payment, payroll or refund processing.",
    ],
    "layering_similarity": [
        "Similar consecutive amounts can arise from pass-through billing, refunds, fees or intentional fee retention rather than illicit layering.",
    ],
    "new_recipient": [
        "First-time payments to a new counterparty are routine (new supplier, family member, service provider).",
    ],
    "nighttime_activity": [
        "Timezone differences, automated batch processing, shift work or emergency payments can occur at night.",
    ],
    "rapid_outgoing": [
        "Batch payroll, bill payments, scheduled transfers or business disbursement can produce rapid outgoing activity.",
    ],
    "repeated_near_identical": [
        "Instalments, subscriptions or scheduled transfers can repeat similar amounts to the same recipient.",
    ],
    "structuring_round_amounts": [
        "Round amounts are common in ordinary payments and business pricing; currency denomination and pricing conventions can produce multiples of round values.",
    ],
    "coordinated_amount_similarity": [
        "Merchant collections, shared bills, subscription fees or group contributions can involve similar amounts from multiple senders.",
    ],
    "account_takeover_burst": [
        "Travel, emergencies, family support or authorized use by another trusted person can resemble a nighttime burst.",
    ],
    "coordinated_fanin": [
        "A merchant, landlord, event organizer or shared bill collector legitimately receives transfers from multiple senders.",
    ],
    "intermediary_behavior": [
        "Payment processors, treasurers, brokers or shared business accounts legitimately forward received funds.",
    ],
    "transaction_risk_exposure": [
        "Association with a flagged transaction does not imply the account controls it; it may be an ordinary counterparty or recipient.",
    ],
}


class EvidenceNotFoundError(TraceLiteError):
    """Raised when an investigation evidence entity cannot be found."""


def _clean(value: Any, depth: int = 0) -> Any:
    if depth > 7:
        return str(value)[:MAX_STRING_LENGTH]
    if isinstance(value, dict):
        out = {}
        for idx, (k, v) in enumerate(value.items()):
            if idx >= 40:
                out["__truncated_keys__"] = len(value) - 40
                break
            out[str(k)] = _clean(v, depth + 1)
        return out
    if isinstance(value, (list, tuple)):
        items = [_clean(v, depth + 1) for v in list(value)[:MAX_LIST_ITEMS]]
        if len(value) > MAX_LIST_ITEMS:
            items.append({"__truncated_items__": len(value) - MAX_LIST_ITEMS})
        return items
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        f = float(value)
        if not math.isfinite(f):
            return None
        return f
    if isinstance(value, (np.bool_,)):
        return bool(value)
    if isinstance(value, pd.Timestamp):
        return value.isoformat(sep=" ")
    if value is None or isinstance(value, (str, int, bool)):
        if isinstance(value, str) and len(value) > MAX_STRING_LENGTH:
            return value[: MAX_STRING_LENGTH - 3] + "..."
        return value
    try:
        if pd.isna(value):
            return None
    except Exception:
        pass
    text = str(value)
    return text if len(text) <= MAX_STRING_LENGTH else text[: MAX_STRING_LENGTH - 3] + "..."


def _iso(ts: Any) -> str:
    return pd.Timestamp(ts).isoformat(sep=" ")


def _round(value: Any, digits: int = 2) -> float | None:
    try:
        if value is None or pd.isna(value):
            return None
        x = float(value)
        if not math.isfinite(x):
            return None
        return round(x, digits)
    except (TypeError, ValueError):
        return None


def dataset_fingerprint(result) -> str:
    """Stable content+configuration fingerprint for dataset/state isolation."""

    tx = result.transactions.sort_values("transaction_id", kind="mergesort")
    parts: list[str] = []
    for row in tx.itertuples(index=False):
        ts = pd.Timestamp(getattr(row, "timestamp")).isoformat() if hasattr(row, "timestamp") else ""
        parts.append(
            "|".join(
                [
                    str(getattr(row, "transaction_id")),
                    ts,
                    str(getattr(row, "sender_account")),
                    str(getattr(row, "receiver_account")),
                    f"{float(getattr(row, 'amount')):.6f}",
                    str(getattr(row, "channel", "")),
                    str(getattr(row, "city", "")),
                    f"{getattr(row, 'sender_account_age_days', '')}",
                    str(getattr(row, "risk_score", "")),
                    str(getattr(row, "risk_level", "")),
                ]
            )
        )
    config = result.config.to_dict() if getattr(result, "config", None) else {}
    h = hashlib.sha256()
    h.update("\n".join(parts).encode("utf-8"))
    h.update(b"\n--config--\n")
    h.update(json.dumps(config, sort_keys=True, default=str).encode("utf-8"))
    return h.hexdigest()


def _dataset_meta(result) -> dict[str, Any]:
    from services.publication_policy import ORGANIZER_SHA256

    source_sha = getattr(result, "source_sha256", None)
    verified = bool(source_sha == ORGANIZER_SHA256)
    return {
        "fingerprint": dataset_fingerprint(result),
        "source_name": str(getattr(result, "source_name", "")),
        "source_sha256": source_sha,
        "is_verified_organizer_dataset": verified,
        "transaction_count": int(len(result.transactions)),
        "account_count": int(len(result.accounts)),
        "pattern_count": int(len(result.patterns)),
        "chain_count": int(len(result.chains)),
        "community_count": int(len(getattr(result, "communities", []) or [])),
        "scoring_method": str(result.config.scoring_method),
        "family_decay": float(result.config.family_decay),
        "risk_band_contract": {
            "Low": "0-39",
            "Medium": "40-69",
            "High": "70-100",
        },
        "provenance_note": (
            "Verified organizer synthetic/anonymous dataset (organizer ground-truth fraud labels are withheld from participants)."
            if verified
            else "Provided dataset analysed locally; organizer ground-truth fraud labels are withheld from participants and no independent ground-truth labels are assumed."
        ),
    }


def _indicator_summary(ind: dict[str, Any], max_evidence: bool = True) -> dict[str, Any]:
    evidence = ind.get("evidence", {}) if max_evidence else {}
    return {
        "feature": str(ind.get("feature", "")),
        "label": str(ind.get("label", ind.get("feature", ""))),
        "triggered": bool(ind.get("triggered")),
        "trigger": str(ind.get("trigger", "")),
        "severity": _round(ind.get("severity"), 4),
        "weight": int(ind.get("weight", 0) or 0),
        "weight_used": int(ind.get("weight_used", ind.get("weight", 0)) or 0),
        "raw_weighted_contribution": _round(
            ind.get("raw_weighted_contribution", ind.get("contribution", 0.0)), 4
        ),
        "effective_contribution": _round(
            ind.get("effective_contribution", ind.get("contribution", 0.0)), 4
        ),
        "contribution": _round(ind.get("contribution", 0.0), 2),
        "evidence_family": str(ind.get("evidence_family", "")),
        "family_rank": ind.get("family_rank", 0),
        "family_decay_factor": _round(ind.get("family_decay_factor", 1.0), 4),
        "pattern_ids": [str(x) for x in ind.get("pattern_ids", [])],
        "related_ids": [str(x) for x in ind.get("related_ids", [])],
        "explanation": str(ind.get("explanation", "")),
        "evidence": _clean(evidence),
    }


def _sorted_indicators(indicators: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ordered = sorted(
        indicators,
        key=lambda ind: (
            0 if ind.get("triggered") else 1,
            -float(
                ind.get("effective_contribution", ind.get("contribution", 0.0)) or 0.0
            ),
            -float(ind.get("severity", 0.0) or 0.0),
            str(ind.get("feature", "")),
        ),
    )
    return [_indicator_summary(ind) for ind in ordered[:MAX_INDICATOR_LIST]]


def _tx_detail(
    row: Any,
    account: str | None = None,
    pattern: dict[str, Any] | None = None,
) -> dict[str, Any]:
    sender = str(row.sender_account)
    receiver = str(row.receiver_account)
    if account is not None:
        if sender == account and receiver == account:
            direction = "self"
        elif sender == account:
            direction = "outgoing"
        elif receiver == account:
            direction = "incoming"
        else:
            direction = "related"
    else:
        direction = "outgoing"
    role_text = ""
    if pattern is not None:
        roles = pattern.get("roles", {})
        sender_roles = roles.get(sender, [])
        receiver_roles = roles.get(receiver, [])
        if isinstance(sender_roles, str):
            sender_roles = [sender_roles]
        if isinstance(receiver_roles, str):
            receiver_roles = [receiver_roles]
        role_text = (
            f"sender: {'/'.join(sender_roles) or 'unassigned'}; "
            f"receiver: {'/'.join(receiver_roles) or 'unassigned'}"
        )
    return {
        "transaction_id": str(row.transaction_id),
        "timestamp": _iso(row.timestamp),
        "sender_account": sender,
        "receiver_account": receiver,
        "direction": direction,
        "amount": _round(row.amount, 2),
        "channel": str(getattr(row, "channel", "")),
        "city": str(getattr(row, "city", "")),
        "sender_account_age_days": _round(
            getattr(row, "sender_account_age_days", None), 2
        ),
        "risk_score": int(getattr(row, "risk_score", 0) or 0),
        "risk_level": str(getattr(row, "risk_level", "") or ""),
        "triggered_features": list(getattr(row, "triggered_features", []) or []),
        "pattern_ids": list(getattr(row, "pattern_ids", []) or []),
        "pattern_role": role_text,
        "explanation": str(getattr(row, "explanation", "") or ""),
        "reasons": list(getattr(row, "reasons", []) or []),
    }


def _account_detail(row: Any, roles_override: list[str] | None = None) -> dict[str, Any]:
    roles = (
        list(roles_override)
        if roles_override is not None
        else list(getattr(row, "account_roles", []) or [])
    )
    return {
        "account": str(row.account),
        "risk_score": int(getattr(row, "risk_score", 0) or 0),
        "risk_level": str(getattr(row, "risk_level", "") or ""),
        "primary_role": str(getattr(row, "primary_role", "") or ""),
        "account_roles": roles,
        "role_evidence": str(getattr(row, "role_evidence", "") or ""),
        "incoming_count": int(getattr(row, "incoming_count", 0) or 0),
        "outgoing_count": int(getattr(row, "outgoing_count", 0) or 0),
        "total_received": _round(getattr(row, "total_received", 0.0), 2),
        "total_sent": _round(getattr(row, "total_sent", 0.0), 2),
        "unique_counterparties": int(getattr(row, "unique_counterparties", 0) or 0),
        "forwarded_volume_ratio": _round(
            getattr(row, "forwarded_volume_ratio", 0.0), 4
        ),
        "pass_through_ratio": _round(getattr(row, "pass_through_ratio", 0.0), 4),
        "min_forward_delay_minutes": _round(
            getattr(row, "min_forward_delay_minutes", None), 2
        ),
        "layering_event_count": int(getattr(row, "layering_event_count", 0) or 0),
        "fan_in_24h_max": int(getattr(row, "fan_in_24h_max", 0) or 0),
        "potential_intermediary": bool(
            getattr(row, "potential_intermediary", False)
        ),
        "is_new_account": bool(getattr(row, "is_new_account", False)),
        "sender_age_days_min": _round(
            getattr(row, "sender_age_days_min", None), 1
        ),
        "betweenness_centrality": _round(
            getattr(row, "betweenness_centrality", 0.0), 6
        ),
        "pagerank": _round(getattr(row, "pagerank", 0.0), 6),
        "pattern_ids": list(getattr(row, "pattern_ids", []) or []),
        "triggered_features": list(getattr(row, "triggered_features", []) or []),
        "reasons": list(getattr(row, "reasons", []) or []),
        "explanation": str(getattr(row, "explanation", "") or ""),
    }


def _pattern_summary(
    pattern: dict[str, Any], include_relations: bool = True
) -> dict[str, Any]:
    summary = {
        "pattern_id": str(pattern.get("pattern_id", "")),
        "pattern_type": str(pattern.get("pattern_type", "")),
        "pattern_label": str(
            pattern.get("pattern_label")
            or PATTERN_TYPE_LABELS.get(str(pattern.get("pattern_type", "")), "")
        ),
        "strength": _round(pattern.get("strength", 0.0), 4),
        "pattern_risk_score": pattern.get("pattern_risk_score"),
        "rank": pattern.get("rank"),
        "accounts": [str(a) for a in pattern.get("accounts", [])],
        "transaction_ids": [str(t) for t in pattern.get("transaction_ids", [])],
        "roles": _clean(pattern.get("roles", {})),
        "start_time": str(pattern.get("start_time", "")),
        "end_time": str(pattern.get("end_time", "")),
        "duration_minutes": _round(pattern.get("duration_minutes", 0.0), 2),
        "consistency": _clean(pattern.get("consistency", {})),
        "explanation": str(pattern.get("explanation", "")),
        "limitations": str(pattern.get("limitations", "")),
        "overlap": _clean(pattern.get("overlap", {})),
        "supporting_evidence": _clean(pattern.get("supporting_evidence", {})),
        "max_transaction_risk": pattern.get("max_transaction_risk"),
        "mean_transaction_risk": pattern.get("mean_transaction_risk"),
        "max_account_risk": pattern.get("max_account_risk"),
    }
    if include_relations:
        summary["directed_relations"] = [
            _clean(r) for r in pattern.get("directed_relations", [])[:MAX_LIST_ITEMS]
        ]
    return summary


def _chain_summary(chain: dict[str, Any]) -> dict[str, Any]:
    return {
        "chain_id": str(chain.get("chain_id", "")),
        "pattern_id": str(chain.get("pattern_id", "")),
        "pattern_type": str(chain.get("pattern_type", "linear")),
        "chain_risk_score": chain.get("chain_risk_score"),
        "account_sequence": [str(a) for a in chain.get("account_sequence", [])],
        "intermediary_accounts": [
            str(a) for a in chain.get("intermediary_accounts", [])
        ],
        "transaction_ids": [str(t) for t in chain.get("transaction_ids", [])],
        "start_time": str(chain.get("start_time", "")),
        "end_time": str(chain.get("end_time", "")),
        "duration_minutes": _round(chain.get("duration_minutes", 0.0), 2),
        "initial_amount": _round(chain.get("initial_amount", 0.0), 2),
        "final_amount": _round(chain.get("final_amount", 0.0), 2),
        "retention_ratio": chain.get("retention_ratio"),
        "max_transaction_risk": chain.get("max_transaction_risk"),
        "max_account_risk": chain.get("max_account_risk"),
        "strength": chain.get("strength"),
        "roles": _clean(chain.get("roles", {})),
        "overlap": _clean(chain.get("overlap", {})),
        "limitations": str(chain.get("limitations", "")),
        "explanation": str(chain.get("explanation", "")),
        "reasons": list(chain.get("reasons", []) or [])[:4],
    }


def _build_chronological_events(
    tx_rows: list[Any],
    pattern: dict[str, Any] | None = None,
    account: str | None = None,
) -> list[dict[str, Any]]:
    ordered = sorted(
        tx_rows,
        key=lambda r: (pd.Timestamp(r.timestamp), str(r.transaction_id)),
    )
    events: list[dict[str, Any]] = []
    prev_ts: pd.Timestamp | None = None
    for idx, row in enumerate(ordered, start=1):
        ts = pd.Timestamp(row.timestamp)
        delta = _round((ts - prev_ts).total_seconds() / 60.0, 2) if prev_ts is not None else None
        detail = _tx_detail(row, account=account, pattern=pattern)
        detail["sequence"] = idx
        detail["minutes_since_previous_event"] = delta
        events.append(detail)
        prev_ts = ts
    return events


def _collect_limitations(
    indicator_lists: list[list[dict[str, Any]]],
    patterns: list[dict[str, Any]],
    extra: list[str] | None = None,
) -> list[str]:
    items: list[str] = []
    for pat in patterns:
        lim = str(pat.get("limitations", "") or "").strip()
        if lim:
            items.append(lim)
    for inds in indicator_lists:
        for ind in inds:
            ev = ind.get("evidence", {})
            if isinstance(ev, dict):
                lim = ev.get("limitations")
                if isinstance(lim, str) and lim.strip():
                    items.append(lim.strip())
    for item in GLOBAL_LIMITATIONS:
        items.append(item)
    for item in extra or []:
        if item:
            items.append(item)
    return list(dict.fromkeys(items))


def _collect_alternatives(
    features: list[str], pattern_types: list[str]
) -> list[str]:
    items: list[str] = []
    for ptype in pattern_types:
        for alt in PATTERN_ALTERNATIVES.get(ptype, []):
            items.append(alt)
    for feat in features:
        for alt in FEATURE_ALTERNATIVES.get(feat, []):
            items.append(alt)
    items.append(
        "Ordinary legitimate activity can coincidentally match timing/amount/network heuristics; patterns and scores are not proof of wrongdoing."
    )
    return list(dict.fromkeys(items))


def _provenance_refs(
    *,
    entity_type: str,
    entity_id: str,
    tx_ids: list[str] | None = None,
    account_ids: list[str] | None = None,
    pattern_ids: list[str] | None = None,
    chain_ids: list[str] | None = None,
    community_ids: list[str] | None = None,
) -> list[str]:
    refs: list[str] = []
    if entity_type == "transaction":
        refs.append(f"Transaction {entity_id}")
    elif entity_type == "account":
        refs.append(f"Account {entity_id}")
    elif entity_type == "pattern":
        refs.append(f"Pattern {entity_id}")
    elif entity_type == "chain":
        refs.append(f"Chain {entity_id}")
    elif entity_type == "community":
        refs.append(f"Community {entity_id}")
    for tid in tx_ids or []:
        refs.append(f"Transaction {tid}")
    for aid in account_ids or []:
        refs.append(f"Account {aid}")
    for pid in pattern_ids or []:
        refs.append(f"Pattern {pid}")
    for cid in chain_ids or []:
        refs.append(f"Chain {cid}")
    for comm in community_ids or []:
        refs.append(f"Community {comm}")
    return list(dict.fromkeys(refs))[:120]


def _suggested_questions(entity_type: str, label: str) -> list[str]:
    return [
        f"Why was this {entity_type} flagged?",
        "What evidence contributes most to the risk score?",
        "What happened chronologically?",
        "How is this connected to detected patterns or counterparties?",
        "What legitimate explanations could account for this behavior?",
        "What information is missing before a human analyst can decide?",
        "Which transactions deserve further investigation?",
    ]


def _empty_packet_shell(
    result,
    entity_type: str,
    entity_id: str,
    *,
    risk_score: int | None,
    risk_level: str | None,
    patterns: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "packet_version": "2b-1",
        "entity_type": entity_type,
        "entity_id": str(entity_id),
        "dataset": _dataset_meta(result),
        "risk_score": int(risk_score) if risk_score is not None else None,
        "risk_level": risk_level
        if risk_level is not None
        else (classify_risk_level(risk_score) if risk_score is not None else None),
        "canonical_score_is_authoritative": True,
        "account_roles": [],
        "triggered_indicators": [],
        "all_indicator_contributions": [],
        "explanations": {"reasons": [], "explanation": ""},
        "transaction_details": None,
        "account_details": None,
        "pattern_details": None,
        "related_transactions": [],
        "related_accounts": [],
        "related_patterns": [],
        "related_chains": [],
        "related_communities": [],
        "chronological_events": [],
        "evidence_limitations": [],
        "plausible_alternative_explanations": [],
        "provenance_references": [],
        "suggested_questions": _suggested_questions(entity_type, entity_id),
        "suggested_human_review_actions": [
            "Verify the cited transactions and counterparties against source systems and authorized records.",
            "Review the evidence contributions, pattern overlap and stated limitations before drawing conclusions.",
            "Seek independent corroboration (customer contact, KYC/documents, authorization records) before any action.",
        ],
        "uncertainty_note": (
            "Evidence is retrospective and bounded; missing context may change interpretation. "
            "Human analyst judgment is required."
        ),
    }


def _transactions_by_id(result) -> dict[str, Any]:
    return {
        str(r.transaction_id): r
        for r in result.transactions.itertuples(index=False)
    }


def _accounts_by_id(result) -> dict[str, Any]:
    return {str(r.account): r for r in result.accounts.itertuples(index=False)}


def _patterns_by_id(result) -> dict[str, dict[str, Any]]:
    return {str(p["pattern_id"]): p for p in result.patterns}


def _chains_by_id(result) -> dict[str, dict[str, Any]]:
    return {str(c["chain_id"]): c for c in result.chains}


def _select_tx_rows_bounded(
    tx_by_id: dict[str, Any],
    tx_ids: list[str],
    limit: int = MAX_RELATED_TRANSACTIONS,
) -> tuple[list[Any], int, bool]:
    unique = list(dict.fromkeys(str(t) for t in tx_ids if str(t) in tx_by_id))
    total = len(unique)
    if total <= limit:
        return [tx_by_id[t] for t in unique], total, False
    ranked = sorted(
        unique,
        key=lambda t: (
            -int(getattr(tx_by_id[t], "risk_score", 0) or 0),
            str(t),
        ),
    )[:limit]
    return [tx_by_id[t] for t in ranked], total, True


def get_transaction_evidence(result, transaction_id: str) -> dict[str, Any]:
    tx_id = str(transaction_id).strip()
    tx_by_id = _transactions_by_id(result)
    if tx_id not in tx_by_id:
        raise EvidenceNotFoundError(f"Transaction {tx_id!r} is not in the current dataset.")
    row = tx_by_id[tx_id]
    acct_by_id = _accounts_by_id(result)
    pat_by_id = _patterns_by_id(result)
    chain_by_id = _chains_by_id(result)

    row_pattern_ids = [str(p) for p in getattr(row, "pattern_ids", []) or [] if str(p) in pat_by_id]
    linked_patterns = [pat_by_id[pid] for pid in row_pattern_ids]
    linked_chains = [
        c
        for c in result.chains
        if tx_id in [str(t) for t in c.get("transaction_ids", [])]
    ][:MAX_RELATED_CHAINS]

    co_tx_ids: list[str] = [tx_id]
    pattern_account_ids: list[str] = [str(row.sender_account), str(row.receiver_account)]
    for p in linked_patterns:
        co_tx_ids.extend(str(t) for t in p.get("transaction_ids", []))
        pattern_account_ids.extend(str(a) for a in p.get("accounts", []))
    selected_rows, total_related, truncated = _select_tx_rows_bounded(
        tx_by_id, co_tx_ids
    )
    # Ensure subject row included in bounded selection.
    if row not in selected_rows:
        selected_rows = [row] + selected_rows[:-1]
    selected_rows = sorted(
        selected_rows, key=lambda r: (pd.Timestamp(r.timestamp), str(r.transaction_id))
    )

    related_pattern_list = linked_patterns[:MAX_RELATED_PATTERNS]
    # For co-pattern transactions, find role-bearing pattern if one is linked.
    primary_pattern = linked_patterns[0] if linked_patterns else None
    related_tx_details = [
        _tx_detail(
            r,
            pattern=(
                primary_pattern
                if primary_pattern is not None
                and tx_id in [str(t) for t in primary_pattern.get("transaction_ids", [])]
                else None
            ),
        )
        for r in selected_rows
    ]
    related_accounts: list[dict[str, Any]] = []
    for acct in dict.fromkeys(pattern_account_ids):
        if acct in acct_by_id:
            related_accounts.append(_account_detail(acct_by_id[acct]))
        if len(related_accounts) >= MAX_RELATED_ACCOUNTS:
            break

    indicators = list(getattr(row, "indicators", []) or [])
    indicator_summaries = _sorted_indicators(indicators)
    triggered = [i for i in indicator_summaries if i["triggered"]]
    pattern_types = [str(p["pattern_type"]) for p in related_pattern_list]
    triggered_features = [str(i["feature"]) for i in triggered]
    alternatives = _collect_alternatives(triggered_features, pattern_types)
    limitations = _collect_limitations([indicators], related_pattern_list)
    chain_ids = [str(c["chain_id"]) for c in linked_chains]
    pattern_ids = [str(p["pattern_id"]) for p in related_pattern_list]
    provenance = _provenance_refs(
        entity_type="transaction",
        entity_id=tx_id,
        tx_ids=[str(r.transaction_id) for r in selected_rows],
        account_ids=[str(a["account"]) for a in related_accounts],
        pattern_ids=pattern_ids,
        chain_ids=chain_ids,
    )
    packet = _empty_packet_shell(
        result,
        "transaction",
        tx_id,
        risk_score=int(getattr(row, "risk_score", 0) or 0),
        risk_level=str(getattr(row, "risk_level", "") or ""),
        patterns=related_pattern_list,
    )
    packet.update(
        {
            "account_roles": [
                {
                    "account": str(a["account"]),
                    "primary_role": a["primary_role"],
                    "account_roles": a["account_roles"],
                    "risk_score": a["risk_score"],
                    "risk_level": a["risk_level"],
                }
                for a in related_accounts[:4]
            ],
            "triggered_indicators": triggered,
            "all_indicator_contributions": indicator_summaries,
            "explanations": {
                "reasons": list(getattr(row, "reasons", []) or []),
                "explanation": str(getattr(row, "explanation", "") or ""),
                "additional_triggered_features": list(
                    getattr(row, "additional_triggered_features", []) or []
                ),
            },
            "transaction_details": _tx_detail(row, pattern=primary_pattern),
            "related_transactions": related_tx_details,
            "related_transactions_total": int(total_related),
            "related_transactions_truncated": bool(truncated or len(selected_rows) < len(set(co_tx_ids))),
            "timestamps": [_iso(r.timestamp) for r in selected_rows],
            "amounts": {
                str(r.transaction_id): _round(r.amount, 2) for r in selected_rows
            },
            "directed_relationships": [
                {
                    "transaction_id": str(r.transaction_id),
                    "sender_account": str(r.sender_account),
                    "receiver_account": str(r.receiver_account),
                    "amount": _round(r.amount, 2),
                    "timestamp": _iso(r.timestamp),
                    "risk_score": int(getattr(r, "risk_score", 0) or 0),
                    "risk_level": str(getattr(r, "risk_level", "") or ""),
                }
                for r in selected_rows
            ],
            "related_accounts": related_accounts,
            "related_patterns": [
                _pattern_summary(p) for p in related_pattern_list
            ],
            "related_chains": [_chain_summary(c) for c in linked_chains],
            "chronological_events": _build_chronological_events(
                selected_rows, pattern=primary_pattern
            ),
            "evidence_limitations": limitations,
            "plausible_alternative_explanations": alternatives,
            "provenance_references": provenance,
        }
    )
    return packet


def get_account_evidence(result, account: str) -> dict[str, Any]:
    account_id = str(account).strip()
    acct_by_id = _accounts_by_id(result)
    if account_id not in acct_by_id:
        raise EvidenceNotFoundError(f"Account {account_id!r} is not in the current dataset.")
    row = acct_by_id[account_id]
    tx_by_id = _transactions_by_id(result)
    pat_by_id = _patterns_by_id(result)

    row_pattern_ids = [
        str(p) for p in getattr(row, "pattern_ids", []) or [] if str(p) in pat_by_id
    ]
    linked_patterns = [pat_by_id[pid] for pid in row_pattern_ids]
    linked_chains = [
        c
        for c in result.chains
        if account_id in [str(a) for a in c.get("account_sequence", [])]
    ][:MAX_RELATED_CHAINS]

    related_ids = [
        str(r.transaction_id)
        for r in result.transactions.itertuples(index=False)
        if str(r.sender_account) == account_id or str(r.receiver_account) == account_id
    ]
    selected_rows, total_related, truncated = _select_tx_rows_bounded(
        tx_by_id, related_ids, limit=MAX_RELATED_TRANSACTIONS
    )
    selected_rows = sorted(
        selected_rows, key=lambda r: (pd.Timestamp(r.timestamp), str(r.transaction_id))
    )

    # Counterparty aggregation from all related transactions (bounded output).
    counterparties: dict[str, dict[str, Any]] = {}
    for tid in related_ids:
        r = tx_by_id.get(tid)
        if r is None:
            continue
        sender = str(r.sender_account)
        receiver = str(r.receiver_account)
        other = receiver if sender == account_id else sender
        if other == account_id:
            continue
        cp = counterparties.setdefault(
            other,
            {
                "account": other,
                "edge_count": 0,
                "incoming_volume": 0.0,
                "outgoing_volume": 0.0,
                "max_transaction_risk": 0,
                "risk_score": None,
                "risk_level": None,
                "primary_role": None,
                "account_roles": [],
            },
        )
        cp["edge_count"] += 1
        amt = float(r.amount)
        if sender == account_id:
            cp["outgoing_volume"] += amt
        else:
            cp["incoming_volume"] += amt
        cp["max_transaction_risk"] = max(
            cp["max_transaction_risk"], int(getattr(r, "risk_score", 0) or 0)
        )
    for other, cp in counterparties.items():
        if other in acct_by_id:
            arow = acct_by_id[other]
            cp["risk_score"] = int(getattr(arow, "risk_score", 0) or 0)
            cp["risk_level"] = str(getattr(arow, "risk_level", "") or "")
            cp["primary_role"] = str(getattr(arow, "primary_role", "") or "")
            cp["account_roles"] = list(getattr(arow, "account_roles", []) or [])
        cp["incoming_volume"] = _round(cp["incoming_volume"], 2)
        cp["outgoing_volume"] = _round(cp["outgoing_volume"], 2)
    counterparty_list = sorted(
        counterparties.values(),
        key=lambda c: (
            -(c["incoming_volume"] + c["outgoing_volume"]),
            -(c["risk_score"] or 0),
            str(c["account"]),
        ),
    )[:MAX_RELATED_ACCOUNTS]

    related_account_ids = [account_id] + [
        str(c["account"]) for c in counterparty_list
    ]
    for p in linked_patterns:
        related_account_ids.extend(str(a) for a in p.get("accounts", []))
    related_accounts: list[dict[str, Any]] = []
    for aid in dict.fromkeys(related_account_ids):
        if aid in acct_by_id and aid != account_id:
            related_accounts.append(_account_detail(acct_by_id[aid]))
        if len(related_accounts) >= MAX_RELATED_ACCOUNTS:
            break

    indicators = list(getattr(row, "indicators", []) or [])
    indicator_summaries = _sorted_indicators(indicators)
    triggered = [i for i in indicator_summaries if i["triggered"]]
    pattern_types = [str(p["pattern_type"]) for p in linked_patterns]
    triggered_features = [str(i["feature"]) for i in triggered]
    alternatives = _collect_alternatives(triggered_features, pattern_types)
    limitations = _collect_limitations([indicators], linked_patterns)
    pattern_ids = [str(p["pattern_id"]) for p in linked_patterns]
    provenance = _provenance_refs(
        entity_type="account",
        entity_id=account_id,
        tx_ids=[str(r.transaction_id) for r in selected_rows],
        account_ids=[account_id] + [str(a["account"]) for a in related_accounts],
        pattern_ids=pattern_ids,
        chain_ids=[str(c["chain_id"]) for c in linked_chains],
    )
    packet = _empty_packet_shell(
        result,
        "account",
        account_id,
        risk_score=int(getattr(row, "risk_score", 0) or 0),
        risk_level=str(getattr(row, "risk_level", "") or ""),
        patterns=linked_patterns,
    )
    packet.update(
        {
            "account_roles": list(getattr(row, "account_roles", []) or []),
            "primary_role": str(getattr(row, "primary_role", "") or ""),
            "triggered_indicators": triggered,
            "all_indicator_contributions": indicator_summaries,
            "explanations": {
                "reasons": list(getattr(row, "reasons", []) or []),
                "explanation": str(getattr(row, "explanation", "") or ""),
                "additional_triggered_features": list(
                    getattr(row, "additional_triggered_features", []) or []
                ),
            },
            "account_details": _account_detail(row),
            "related_transactions": [
                _tx_detail(r, account=account_id)
                for r in selected_rows
            ],
            "related_transactions_total": int(total_related),
            "related_transactions_truncated": bool(truncated or len(selected_rows) < len(related_ids)),
            "timestamps": [_iso(r.timestamp) for r in selected_rows],
            "amounts": {
                str(r.transaction_id): _round(r.amount, 2) for r in selected_rows
            },
            "directed_relationships": [
                {
                    "transaction_id": str(r.transaction_id),
                    "sender_account": str(r.sender_account),
                    "receiver_account": str(r.receiver_account),
                    "amount": _round(r.amount, 2),
                    "timestamp": _iso(r.timestamp),
                    "risk_score": int(getattr(r, "risk_score", 0) or 0),
                    "risk_level": str(getattr(r, "risk_level", "") or ""),
                }
                for r in selected_rows
            ],
            "related_accounts": related_accounts,
            "associated_counterparties": counterparty_list,
            "related_patterns": [_pattern_summary(p) for p in linked_patterns],
            "related_chains": [_chain_summary(c) for c in linked_chains],
            "chronological_events": _build_chronological_events(
                selected_rows, account=account_id
            ),
            "evidence_limitations": limitations,
            "plausible_alternative_explanations": alternatives,
            "provenance_references": provenance,
        }
    )
    return packet


def _pattern_type_indicator_feature(pattern_type: str) -> str:
    return {
        "linear": "linear_flow",
        "circular": "circular_flow",
        "aggregation": "aggregation_flow",
        "split": "split_flow",
    }.get(str(pattern_type), "")


def _packet_from_pattern_like(
    result,
    subject: dict[str, Any],
    *,
    entity_type: str,
    entity_id: str,
    risk_score: int | None,
    include_chain_fields: bool = False,
) -> dict[str, Any]:
    tx_by_id = _transactions_by_id(result)
    acct_by_id = _accounts_by_id(result)
    pat_by_id = _patterns_by_id(result)
    pattern = subject if entity_type == "pattern" else pat_by_id.get(str(subject.get("pattern_id", "")))
    pattern_type = str(subject.get("pattern_type", "linear"))
    tx_ids_full = [str(t) for t in subject.get("transaction_ids", [])]
    selected_rows, total_tx, truncated = _select_tx_rows_bounded(
        tx_by_id, tx_ids_full, limit=MAX_RELATED_TRANSACTIONS
    )
    selected_rows = sorted(
        selected_rows, key=lambda r: (pd.Timestamp(r.timestamp), str(r.transaction_id))
    )
    account_ids = [
        str(a)
        for a in (
            subject.get("accounts")
            or subject.get("account_sequence")
            or []
        )
    ]
    pattern_roles = subject.get("roles", {}) or {}
    member_accounts: list[dict[str, Any]] = []
    for aid in account_ids[:MAX_RELATED_ACCOUNTS]:
        if aid in acct_by_id:
            roles_override = pattern_roles.get(aid)
            if isinstance(roles_override, str):
                roles_override = [roles_override]
            member_accounts.append(
                _account_detail(acct_by_id[aid], roles_override=roles_override)
            )

    # Existing evidence contributions linked to this pattern/type from member tx.
    pattern_contribs: list[dict[str, Any]] = []
    feature_name = _pattern_type_indicator_feature(pattern_type)
    for r in selected_rows:
        for ind in getattr(r, "indicators", []) or []:
            linked = str(subject.get("pattern_id", "")) in [
                str(x) for x in ind.get("pattern_ids", [])
            ]
            type_match = bool(feature_name and ind.get("feature") == feature_name)
            if linked or type_match:
                summary = _indicator_summary(ind)
                summary["transaction_id"] = str(r.transaction_id)
                pattern_contribs.append(summary)
    pattern_contribs.sort(
        key=lambda i: (
            -float(i.get("effective_contribution") or 0.0),
            str(i.get("transaction_id", "")),
            str(i.get("feature", "")),
        )
    )

    overlap = subject.get("overlap", {}) or {}
    overlap_ids = [str(x) for x in overlap.get("pattern_ids", [])]
    related_patterns = [pat_by_id[pid] for pid in overlap_ids if pid in pat_by_id]
    if pattern is not None:
        related_patterns = [pattern] + [
            p for p in related_patterns if p.get("pattern_id") != pattern.get("pattern_id")
        ]
    related_chains: list[dict[str, Any]] = []
    if entity_type == "chain":
        related_chains = [subject]
    else:
        related_chains = [
            c
            for c in result.chains
            if str(c.get("pattern_id")) == str(subject.get("pattern_id"))
            or str(c.get("chain_id")) == entity_id
        ][:MAX_RELATED_CHAINS]

    alternatives = _collect_alternatives(
        [str(i["feature"]) for i in pattern_contribs if i.get("triggered")],
        [pattern_type],
    )
    limitations = _collect_limitations(
        [],
        [p for p in ([subject] + related_patterns) if isinstance(p, dict)],
        extra=[
            "Pattern visualizations and timelines show recorded sequence and evidence; chronological order is not proof of causality or fund provenance.",
            "Overlapping patterns share transactions and must not be counted as independent confirmed fraud incidents.",
        ],
    )
    chain_ids = [str(c["chain_id"]) for c in related_chains]
    pids = [str(p["pattern_id"]) for p in related_patterns if p.get("pattern_id")]
    provenance = _provenance_refs(
        entity_type=entity_type,
        entity_id=entity_id,
        tx_ids=[str(r.transaction_id) for r in selected_rows],
        account_ids=[str(a["account"]) for a in member_accounts],
        pattern_ids=pids,
        chain_ids=chain_ids,
    )
    packet = _empty_packet_shell(
        result,
        entity_type,
        entity_id,
        risk_score=risk_score,
        risk_level=classify_risk_level(risk_score) if risk_score is not None else None,
        patterns=related_patterns,
    )
    packet.update(
        {
            "account_roles": [
                {
                    "account": a["account"],
                    "primary_role": a["primary_role"],
                    "pattern_roles": a["account_roles"],
                    "risk_score": a["risk_score"],
                    "risk_level": a["risk_level"],
                }
                for a in member_accounts
            ],
            "triggered_indicators": [c for c in pattern_contribs if c.get("triggered")],
            "all_indicator_contributions": pattern_contribs,
            "explanations": {
                "reasons": [str(subject.get("explanation", ""))]
                if subject.get("explanation")
                else [],
                "explanation": str(subject.get("explanation", "")),
            },
            "pattern_details": (
                _pattern_summary(subject)
                if entity_type == "pattern"
                else None
            ),
            "chain_details": (
                _chain_summary(subject)
                if entity_type == "chain"
                else None
            ),
            "pattern_risk_score": subject.get("pattern_risk_score"),
            "strength": subject.get("strength"),
            "pattern_type": pattern_type,
            "pattern_label": PATTERN_TYPE_LABELS.get(pattern_type, pattern_type),
            "roles": _clean(pattern_roles),
            "overlap": _clean(overlap),
            "consistency": _clean(subject.get("consistency", {})),
            "supporting_evidence": _clean(subject.get("supporting_evidence", {})),
            "related_transactions": [
                _tx_detail(r, pattern=subject)
                for r in selected_rows
            ],
            "related_transactions_total": int(total_tx),
            "related_transactions_truncated": bool(truncated or len(selected_rows) < len(tx_ids_full)),
            "timestamps": [_iso(r.timestamp) for r in selected_rows],
            "amounts": {
                str(r.transaction_id): _round(r.amount, 2) for r in selected_rows
            },
            "directed_relationships": [
                _clean(rel)
                for rel in (
                    subject.get("directed_relations")
                    or (pattern.get("directed_relations", []) if pattern is not None else [])
                )
                if str(rel.get("transaction_id")) in {
                    str(r.transaction_id) for r in selected_rows
                }
            ],
            "related_accounts": member_accounts,
            "related_patterns": [
                _pattern_summary(p)
                for p in related_patterns[:MAX_RELATED_PATTERNS]
            ],
            "related_chains": [_chain_summary(c) for c in related_chains],
            "chronological_events": _build_chronological_events(
                selected_rows, pattern=subject
            ),
            "evidence_limitations": limitations,
            "plausible_alternative_explanations": alternatives,
            "provenance_references": provenance,
        }
    )
    return packet


def get_pattern_evidence(result, pattern_id: str) -> dict[str, Any]:
    pid = str(pattern_id).strip()
    pat_by_id = _patterns_by_id(result)
    if pid not in pat_by_id:
        raise EvidenceNotFoundError(f"Pattern {pid!r} is not in the current dataset.")
    pattern = pat_by_id[pid]
    score = pattern.get("pattern_risk_score")
    return _packet_from_pattern_like(
        result,
        pattern,
        entity_type="pattern",
        entity_id=pid,
        risk_score=int(score) if score is not None else None,
    )


def get_chain_evidence(result, chain_id: str) -> dict[str, Any]:
    cid = str(chain_id).strip()
    chain_by_id = _chains_by_id(result)
    if cid not in chain_by_id:
        raise EvidenceNotFoundError(f"Chain {cid!r} is not in the current dataset.")
    chain = chain_by_id[cid]
    score = chain.get("chain_risk_score")
    packet = _packet_from_pattern_like(
        result,
        chain,
        entity_type="chain",
        entity_id=cid,
        risk_score=int(score) if score is not None else None,
    )
    packet["chain_details"] = _chain_summary(chain)
    if packet.get("related_patterns"):
        packet["pattern_details"] = packet["related_patterns"][0]
    return packet


def get_community_evidence(result, community_id: str) -> dict[str, Any]:
    comm_id = str(community_id).strip()
    communities = list(getattr(result, "communities", []) or [])
    comm_by_id = {str(c.get("community_id")): c for c in communities}
    if comm_id not in comm_by_id:
        raise EvidenceNotFoundError(
            f"Community {comm_id!r} is not available in the current dataset."
        )
    community = comm_by_id[comm_id]
    tx_by_id = _transactions_by_id(result)
    acct_by_id = _accounts_by_id(result)
    pat_by_id = _patterns_by_id(result)
    member_ids = [str(a) for a in community.get("member_accounts", [])]
    tx_ids_full = [str(t) for t in community.get("transaction_ids", [])]
    selected_rows, total_tx, truncated = _select_tx_rows_bounded(
        tx_by_id, tx_ids_full, limit=MAX_RELATED_TRANSACTIONS
    )
    selected_rows = sorted(
        selected_rows, key=lambda r: (pd.Timestamp(r.timestamp), str(r.transaction_id))
    )
    member_accounts = [
        _account_detail(acct_by_id[a]) for a in member_ids if a in acct_by_id
    ][:MAX_RELATED_ACCOUNTS]
    related_patterns = [
        pat_by_id[str(pid)]
        for pid in community.get("related_pattern_ids", [])
        if str(pid) in pat_by_id
    ][:MAX_RELATED_PATTERNS]
    indicators_lists = [
        list(getattr(acct_by_id[a], "indicators", []) or [])
        for a in member_ids[:10]
        if a in acct_by_id
    ]
    limitations = _collect_limitations(
        indicators_lists,
        related_patterns,
        extra=[
            "Community detection is an optional structural grouping aid; community membership does not imply fraud, guilt or elevated risk.",
            "Communities are deterministic graph groupings based on transaction structure and do not change canonical scores.",
        ],
    )
    packet = _empty_packet_shell(
        result,
        "community",
        comm_id,
        risk_score=None,
        risk_level=None,
        patterns=related_patterns,
    )
    packet.update(
        {
            "community_details": _clean(community),
            "related_transactions": [
                _tx_detail(r) for r in selected_rows
            ],
            "related_transactions_total": int(total_tx),
            "related_transactions_truncated": bool(truncated or len(selected_rows) < len(tx_ids_full)),
            "related_accounts": member_accounts,
            "related_patterns": [
                _pattern_summary(p) for p in related_patterns
            ],
            "chronological_events": _build_chronological_events(selected_rows),
            "triggered_indicators": [
                i
                for a in member_accounts
                for i in _sorted_indicators(
                    list(getattr(acct_by_id[a["account"]], "indicators", []) or [])
                    if a["account"] in acct_by_id
                    else []
                )
                if i.get("triggered")
            ][:MAX_INDICATOR_LIST],
            "explanations": {
                "reasons": [
                    "Community membership is structural context only and does not alter canonical account or transaction risk scores."
                ],
                "explanation": str(community.get("explanation", "")),
            },
            "evidence_limitations": limitations,
            "plausible_alternative_explanations": [
                "A graph community can reflect ordinary business relationships, customer clusters, shared merchants or dense local transaction activity rather than coordinated wrongdoing."
            ],
            "provenance_references": _provenance_refs(
                entity_type="community",
                entity_id=comm_id,
                tx_ids=[str(r.transaction_id) for r in selected_rows],
                account_ids=[str(a["account"]) for a in member_accounts],
                pattern_ids=[str(p["pattern_id"]) for p in related_patterns],
            ),
        }
    )
    return packet


def get_entity_evidence(result, entity_type: str, entity_id: str) -> dict[str, Any]:
    etype = str(entity_type or "").lower().strip()
    if etype in {"tx", "transaction"}:
        return get_transaction_evidence(result, entity_id)
    if etype in {"account", "acct"}:
        return get_account_evidence(result, entity_id)
    if etype in {"pattern", "pat"}:
        return get_pattern_evidence(result, entity_id)
    if etype in {"chain"}:
        return get_chain_evidence(result, entity_id)
    if etype in {"community", "comm"}:
        return get_community_evidence(result, entity_id)
    raise EvidenceNotFoundError(
        f"Unsupported entity type {entity_type!r}; expected transaction, account, pattern, chain or community."
    )


# Aliases for callers/tests
build_evidence_packet = get_entity_evidence


# ----------------------------------------------------------------------
# Targeted evidence queries
# ----------------------------------------------------------------------
def top_contributing_indicators(packet: dict[str, Any], limit: int = 5) -> list[dict[str, Any]]:
    inds = [
        i
        for i in packet.get("triggered_indicators", [])
        if i.get("triggered")
    ]
    inds.sort(
        key=lambda i: (
            -float(i.get("effective_contribution", i.get("contribution", 0.0)) or 0.0),
            -float(i.get("severity", 0.0) or 0.0),
            str(i.get("feature", "")),
        )
    )
    return inds[: max(1, int(limit))]


def incoming_outgoing_history(
    result, account: str, limit: int = 50
) -> dict[str, list[dict[str, Any]]]:
    account_id = str(account).strip()
    acct_by_id = _accounts_by_id(result)
    if account_id not in acct_by_id:
        raise EvidenceNotFoundError(f"Account {account_id!r} is not in the current dataset.")
    incoming: list[dict[str, Any]] = []
    outgoing: list[dict[str, Any]] = []
    for r in result.transactions.itertuples(index=False):
        sender = str(r.sender_account)
        receiver = str(r.receiver_account)
        if receiver == account_id:
            incoming.append(_tx_detail(r, account=account_id))
        if sender == account_id:
            outgoing.append(_tx_detail(r, account=account_id))
    incoming.sort(key=lambda e: (e["timestamp"], e["transaction_id"]))
    outgoing.sort(key=lambda e: (e["timestamp"], e["transaction_id"]))
    lim = max(1, int(limit))
    return {
        "incoming": incoming[-lim:],
        "outgoing": outgoing[-lim:],
        "incoming_total": len(incoming),
        "outgoing_total": len(outgoing),
        "incoming_truncated": len(incoming) > lim,
        "outgoing_truncated": len(outgoing) > lim,
    }


def chronological_sequence(packet: dict[str, Any]) -> list[dict[str, Any]]:
    return list(packet.get("chronological_events", []))


def related_patterns_for_packet(packet: dict[str, Any]) -> list[dict[str, Any]]:
    return list(packet.get("related_patterns", []))


def associated_counterparties(packet: dict[str, Any]) -> list[dict[str, Any]]:
    if "associated_counterparties" in packet:
        return list(packet.get("associated_counterparties", []))
    return [
        a
        for a in packet.get("related_accounts", [])
        if str(a.get("account")) != str(packet.get("entity_id"))
    ]


def potential_account_roles(packet: dict[str, Any]) -> dict[str, Any]:
    return {
        "entity_type": packet.get("entity_type"),
        "entity_id": packet.get("entity_id"),
        "account_roles": packet.get("account_roles", []),
        "roles": packet.get("roles", {}),
        "note": "Roles describe analytical flow context, not confirmed account ownership or guilt.",
    }


def limitations_and_uncertainty(packet: dict[str, Any]) -> dict[str, Any]:
    return {
        "evidence_limitations": list(packet.get("evidence_limitations", [])),
        "plausible_alternative_explanations": list(
            packet.get("plausible_alternative_explanations", [])
        ),
        "uncertainty_note": packet.get("uncertainty_note", ""),
    }


def query_evidence(
    result,
    entity_type: str,
    entity_id: str,
    focus: str = "all",
    limit: int = 5,
) -> dict[str, Any]:
    """Return a targeted deterministic evidence view over the canonical packet."""

    packet = get_entity_evidence(result, entity_type, entity_id)
    focus_key = str(focus or "all").lower().strip()
    base = {
        "entity_type": packet["entity_type"],
        "entity_id": packet["entity_id"],
        "dataset_fingerprint": packet["dataset"]["fingerprint"],
        "focus": focus_key,
    }
    if focus_key in {"top_indicators", "indicators", "contributions"}:
        base["top_contributing_indicators"] = top_contributing_indicators(packet, limit)
        return base
    if focus_key in {"history", "incoming_outgoing", "transactions"}:
        if packet["entity_type"] == "account":
            base["history"] = incoming_outgoing_history(result, packet["entity_id"], limit=max(limit, 50))
        else:
            base["related_transactions"] = packet.get("related_transactions", [])
        return base
    if focus_key in {"chronology", "timeline"}:
        base["chronological_events"] = chronological_sequence(packet)
        return base
    if focus_key in {"patterns", "related_patterns"}:
        base["related_patterns"] = related_patterns_for_packet(packet)
        return base
    if focus_key in {"counterparties", "accounts"}:
        base["counterparties"] = associated_counterparties(packet)
        base["related_accounts"] = packet.get("related_accounts", [])
        return base
    if focus_key in {"roles"}:
        base.update(potential_account_roles(packet))
        return base
    if focus_key in {"limitations", "uncertainty"}:
        base.update(limitations_and_uncertainty(packet))
        return base
    base["packet"] = packet
    return base


def smallest_reference_id_set(packet: dict[str, Any]) -> set[str]:
    """Collect valid raw entity IDs present in a packet for grounding validation."""

    ids: set[str] = {str(packet.get("entity_id", ""))}
    if packet.get("transaction_details"):
        ids.add(str(packet["transaction_details"]["transaction_id"]))
    for key in ("related_transactions", "chronological_events"):
        for row in packet.get(key, []) or []:
            if row.get("transaction_id"):
                ids.add(str(row["transaction_id"]))
            for acct_key in ("sender_account", "receiver_account"):
                if row.get(acct_key):
                    ids.add(str(row[acct_key]))
    for row in packet.get("related_accounts", []) or []:
        if row.get("account"):
            ids.add(str(row["account"]))
    for row in packet.get("related_patterns", []) or []:
        if row.get("pattern_id"):
            ids.add(str(row["pattern_id"]))
    for row in packet.get("related_chains", []) or []:
        if row.get("chain_id"):
            ids.add(str(row["chain_id"]))
    if packet.get("pattern_details") and packet["pattern_details"].get("pattern_id"):
        ids.add(str(packet["pattern_details"]["pattern_id"]))
    if packet.get("chain_details") and packet["chain_details"].get("chain_id"):
        ids.add(str(packet["chain_details"]["chain_id"]))
    if packet.get("community_details") and packet["community_details"].get("community_id"):
        ids.add(str(packet["community_details"]["community_id"]))
    roles = packet.get("roles", {})
    if isinstance(roles, dict):
        ids.update(str(a) for a in roles.keys())
    for ref in packet.get("provenance_references", []) or []:
        token = str(ref).split()[-1] if str(ref).strip() else ""
        if token:
            ids.add(token)
    ids.discard("")
    return ids
