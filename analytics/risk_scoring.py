"""Central deterministic risk scoring for transactions and accounts.

Scoring contract
----------------
* Every score is an integer in ``[0, 100]``.
* Risk levels: 0-39 Low, 40-69 Medium, 70-100 High.
* Transaction score = sum over triggered indicators of
  ``weight * severity`` capped at 100. The largest two weights (34 + 30 = 64)
  sum below 70, so reaching High requires at least three triggered indicators.
* Account score uses a separate set of account-level indicators (largest two
  weights 44 + 20 = 64 < 70), so an account also needs at least three
  triggered indicators to reach High. It is never a direct copy of the maximum
  transaction score.
* No randomness is involved: identical input + configuration always produces
  identical scores.
"""

from __future__ import annotations

import math
from typing import Any

import pandas as pd

from core.config import AnalysisConfig, DEFAULT_CONFIG
from core.constants import (
    RISK_HIGH_MIN,
    RISK_LEVEL_HIGH,
    RISK_LEVEL_LOW,
    RISK_LEVEL_MEDIUM,
    RISK_LOW_MAX,
    RISK_MEDIUM_MAX,
)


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


def calculate_transaction_risk(features: Any) -> int:
    """Central transaction risk scoring function (0-100, deterministic)."""

    return score_from_indicators(_extract_indicators(features))


def calculate_account_risk(features: Any) -> int:
    """Central account risk scoring function (0-100, deterministic)."""

    return score_from_indicators(_extract_indicators(features))


def score_transactions(
    transactions_df: pd.DataFrame, config: AnalysisConfig | None = None
) -> pd.DataFrame:
    """Add canonical ``risk_score`` and ``risk_level`` to transactions."""

    _ = config or DEFAULT_CONFIG
    out = transactions_df.copy()
    if "indicators" not in out.columns:
        raise ValueError("Transaction indicators must be detected before scoring.")
    scores = [calculate_transaction_risk(row["indicators"]) for _, row in out.iterrows()]
    out["risk_score"] = scores
    out["risk_level"] = [classify_risk_level(s) for s in scores]
    return out


def score_accounts(
    accounts_df: pd.DataFrame, config: AnalysisConfig | None = None
) -> pd.DataFrame:
    """Add canonical account ``risk_score`` and ``risk_level``."""

    _ = config or DEFAULT_CONFIG
    out = accounts_df.copy()
    if "indicators" not in out.columns:
        raise ValueError("Account indicators must be detected before scoring.")
    scores = [calculate_account_risk(row["indicators"]) for _, row in out.iterrows()]
    out["risk_score"] = scores
    out["risk_level"] = [classify_risk_level(s) for s in scores]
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
                "severity": ind.get("severity"),
                "weight": ind.get("weight"),
                "contribution": ind.get("contribution"),
            }
        )
    return rows
