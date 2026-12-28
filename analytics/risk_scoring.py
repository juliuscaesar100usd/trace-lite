"""Central deterministic risk scoring (Milestone 2A).

Scoring contract
----------------
* Every score is an integer in ``[0, 100]`` with levels 0-39 Low, 40-69
  Medium, 70-100 High.
* Three candidate methods are implemented for Stage 4/6 comparison:

  - ``legacy_additive``: Milestone 1 weights/indicators, plain weighted sum.
  - ``weighted_additive``: Milestone 2A weights/new indicators, plain sum.
  - ``evidence_family`` (default/selected): Milestone 2A weights with
    diminishing returns *within* each evidence family (raw contributions in a
    family sorted descending are multiplied by decay^rank). This limits
    correlated double counting (e.g., forwarding + layering) while independent
    evidence families (sender behaviour, flow dynamics, network structure,
    behavioural pattern, context) still combine.

* Every indicator's stored ``contribution`` is its effective contribution under
  the selected method so the explanation/UI breakdown matches the final score
  formula (sum of effective contributions, capped at 100, rounded half-up).
* The largest two weights in both transaction and account tables sum below 70,
  so a single indicator never makes an entity High; at least three triggered
  indicators are required even before family diminishing returns.
"""

from __future__ import annotations

import math
from typing import Any

import pandas as pd

from core.config import AnalysisConfig, DEFAULT_CONFIG
from core.constants import (
    ACCOUNT_EVIDENCE_FAMILY,
    ACCOUNT_WEIGHTS,
    LEGACY_ACCOUNT_WEIGHTS,
    LEGACY_TRANSACTION_WEIGHTS,
    RISK_HIGH_MIN,
    RISK_LEVEL_HIGH,
    RISK_LEVEL_LOW,
    RISK_LEVEL_MEDIUM,
    RISK_LOW_MAX,
    RISK_MEDIUM_MAX,
    TRANSACTION_WEIGHTS,
    TX_EVIDENCE_FAMILY,
)

VALID_SCORING_METHODS = ("legacy_additive", "weighted_additive", "evidence_family")


def round_half_up(value: float) -> int:
    return int(math.floor(float(value) + 0.5))


def classify_risk_level(score: float) -> str:
    """Map a 0-100 risk score to the exact required risk level."""

    if score is None or (isinstance(score, float) and math.isnan(score)):
        raise ValueError("Risk score must be a finite number between 0 and 100.")
    value = float(score)
    if value < 0 or value > 100:
        raise ValueError(f"Risk score must be between 0 and 100, got {score!r}.")
    if value <= RISK_LOW_MAX:
        return RISK_LEVEL_LOW
    if value <= RISK_MEDIUM_MAX:
        return RISK_LEVEL_MEDIUM
    return RISK_LEVEL_HIGH


def score_from_indicators(indicators: list[dict[str, Any]]) -> int:
    """Plain additive weighted sum (legacy primitive, kept for compatibility)."""

    total = 0.0
    for ind in indicators:
        if ind.get("triggered"):
            severity = float(ind.get("severity", 0.0) or 0.0)
            severity = max(0.0, min(1.0, severity))
            weight = float(ind.get("weight", 0) or 0)
            total += weight * severity
    return int(max(0, min(100, round_half_up(total))))


def _extract_indicators(features: Any) -> list[dict[str, Any]]:
    if isinstance(features, list):
        return features
    if hasattr(features, "get"):
        try:
            indicators = features.get("indicators")
        except Exception:
            indicators = None
        if indicators is not None:
            return list(indicators)
    raise ValueError(
        "Expected a feature row/mapping containing 'indicators' or a list of "
        "indicator records."
    )


def _weights_and_families(
    entity_type: str, method: str
) -> tuple[dict[str, int], dict[str, str]]:
    if entity_type == "transaction":
        if method == "legacy_additive":
            return LEGACY_TRANSACTION_WEIGHTS, TX_EVIDENCE_FAMILY
        return TRANSACTION_WEIGHTS, TX_EVIDENCE_FAMILY
    if entity_type == "account":
        if method == "legacy_additive":
            return LEGACY_ACCOUNT_WEIGHTS, ACCOUNT_EVIDENCE_FAMILY
        return ACCOUNT_WEIGHTS, ACCOUNT_EVIDENCE_FAMILY
    raise ValueError(f"Unknown entity_type: {entity_type!r}")


def score_indicators_with_breakdown(
    indicators: list[dict[str, Any]],
    entity_type: str = "transaction",
    method: str | None = None,
    family_decay: float = 0.5,
    config: AnalysisConfig | None = None,
) -> dict[str, Any]:
    """Compute score plus per-indicator effective/raw contributions."""

    cfg = config or DEFAULT_CONFIG
    resolved_method = method or cfg.scoring_method
    if resolved_method not in VALID_SCORING_METHODS:
        raise ValueError(
            f"Unknown scoring_method {resolved_method!r}; expected one of "
            f"{VALID_SCORING_METHODS}."
        )
    decay = float(family_decay if method is not None else cfg.family_decay)
    weight_map, family_map = _weights_and_families(entity_type, resolved_method)

    n = len(indicators)
    raw = [0.0] * n
    eff = [0.0] * n
    weight_used = [0] * n
    family = [family_map.get(str(ind.get("feature", "")), "other") for ind in indicators]
    rank = [0] * n
    decay_factor = [1.0] * n

    for i, ind in enumerate(indicators):
        feature = str(ind.get("feature", ""))
        if not ind.get("triggered"):
            continue
        if feature not in weight_map:
            # Legacy method ignores newly added indicators.
            weight_used[i] = 0
            continue
        w = int(weight_map[feature])
        weight_used[i] = w
        sev = max(0.0, min(1.0, float(ind.get("severity", 0.0) or 0.0)))
        raw[i] = float(w) * sev

    if resolved_method == "evidence_family":
        family_members: dict[str, list[int]] = {}
        for i in range(n):
            if raw[i] > 0:
                family_members.setdefault(family[i], []).append(i)
        for fam, members in family_members.items():
            members.sort(
                key=lambda i: (
                    -raw[i],
                    -float(indicators[i].get("severity", 0.0) or 0.0),
                    str(indicators[i].get("feature", "")),
                )
            )
            for r, i in enumerate(members):
                factor = decay ** r
                rank[i] = r
                decay_factor[i] = factor
                eff[i] = raw[i] * factor
        family_totals = {
            fam: round(sum(eff[i] for i in members), 4)
            for fam, members in family_members.items()
        }
    else:
        eff = list(raw)
        family_totals = {}
        for i in range(n):
            if raw[i] > 0:
                family_totals[family[i]] = round(
                    family_totals.get(family[i], 0.0) + eff[i], 4
                )

    total = float(sum(eff))
    score = int(max(0, min(100, round_half_up(total))))
    return {
        "score": score,
        "uncapped_score": round(total, 6),
        "capped": bool(total > 100.0),
        "method": resolved_method,
        "family_decay": decay,
        "raw_contributions": raw,
        "effective_contributions": eff,
        "weight_used": weight_used,
        "evidence_family": family,
        "family_rank": rank,
        "decay_factor": decay_factor,
        "family_totals": family_totals,
    }


def calculate_transaction_risk(
    features: Any, config: AnalysisConfig | None = None
) -> int:
    """Central transaction risk scoring function (0-100, deterministic)."""

    cfg = config or DEFAULT_CONFIG
    indicators = _extract_indicators(features)
    return score_indicators_with_breakdown(
        indicators, entity_type="transaction", config=cfg
    )["score"]


def calculate_account_risk(
    features: Any, config: AnalysisConfig | None = None
) -> int:
    """Central account risk scoring function (0-100, deterministic)."""

    cfg = config or DEFAULT_CONFIG
    indicators = _extract_indicators(features)
    return score_indicators_with_breakdown(
        indicators, entity_type="account", config=cfg
    )["score"]


def _apply_contributions(
    indicators: list[dict[str, Any]], breakdown: dict[str, Any]
) -> list[dict[str, Any]]:
    updated: list[dict[str, Any]] = []
    for i, ind in enumerate(indicators):
        copy = dict(ind)
        copy["evidence_family"] = breakdown["evidence_family"][i]
        copy["weight_used"] = int(breakdown["weight_used"][i])
        copy["raw_weighted_contribution"] = round(
            float(breakdown["raw_contributions"][i]), 4
        )
        copy["contribution"] = round(
            float(breakdown["effective_contributions"][i]), 2
        )
        copy["effective_contribution"] = round(
            float(breakdown["effective_contributions"][i]), 6
        )
        copy["family_rank"] = int(breakdown["family_rank"][i])
        copy["family_decay_factor"] = round(
            float(breakdown["decay_factor"][i]), 4
        )
        copy.setdefault("pattern_ids", [])
        copy.setdefault("related_ids", [])
        updated.append(copy)
    return updated


def score_transactions(
    transactions_df: pd.DataFrame, config: AnalysisConfig | None = None
) -> pd.DataFrame:
    """Add canonical ``risk_score`` and ``risk_level`` to transactions."""

    cfg = config or DEFAULT_CONFIG
    out = transactions_df.copy()
    if "indicators" not in out.columns:
        raise ValueError("Transaction indicators must be detected before scoring.")
    scores: list[int] = []
    new_indicators: list[list[dict[str, Any]]] = []
    uncapped: list[float] = []
    for _, row in out.iterrows():
        inds = list(row["indicators"])
        breakdown = score_indicators_with_breakdown(
            inds, entity_type="transaction", config=cfg
        )
        new_indicators.append(_apply_contributions(inds, breakdown))
        scores.append(breakdown["score"])
        uncapped.append(breakdown["uncapped_score"])
    out["indicators"] = new_indicators
    out["risk_score"] = scores
    out["risk_level"] = [classify_risk_level(s) for s in scores]
    out["risk_score_uncapped"] = uncapped
    out["scoring_method"] = cfg.scoring_method
    return out


def score_accounts(
    accounts_df: pd.DataFrame, config: AnalysisConfig | None = None
) -> pd.DataFrame:
    """Add canonical account ``risk_score`` and ``risk_level``."""

    cfg = config or DEFAULT_CONFIG
    out = accounts_df.copy()
    if "indicators" not in out.columns:
        raise ValueError("Account indicators must be detected before scoring.")
    scores: list[int] = []
    new_indicators: list[list[dict[str, Any]]] = []
    uncapped: list[float] = []
    for _, row in out.iterrows():
        inds = list(row["indicators"])
        breakdown = score_indicators_with_breakdown(
            inds, entity_type="account", config=cfg
        )
        new_indicators.append(_apply_contributions(inds, breakdown))
        scores.append(breakdown["score"])
        uncapped.append(breakdown["uncapped_score"])
    out["indicators"] = new_indicators
    out["risk_score"] = scores
    out["risk_level"] = [classify_risk_level(s) for s in scores]
    out["risk_score_uncapped"] = uncapped
    out["scoring_method"] = cfg.scoring_method
    return out


def scoring_breakdown(indicators: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Human-readable contribution breakdown used by the UI."""

    rows = []
    for ind in indicators:
        rows.append(
            {
                "feature": ind.get("feature"),
                "label": ind.get("label"),
                "triggered": bool(ind.get("triggered")),
                "trigger": ind.get("trigger"),
                "severity": ind.get("severity"),
                "weight": ind.get("weight"),
                "weight_used": ind.get("weight_used", ind.get("weight")),
                "raw_contribution": ind.get("raw_weighted_contribution", ind.get("contribution")),
                "contribution": ind.get("contribution"),
                "evidence_family": ind.get("evidence_family"),
                "family_rank": ind.get("family_rank"),
                "related_ids": ind.get("related_ids", []),
                "pattern_ids": ind.get("pattern_ids", []),
                "evidence": ind.get("evidence"),
                "explanation": ind.get("explanation"),
            }
        )
    return rows
