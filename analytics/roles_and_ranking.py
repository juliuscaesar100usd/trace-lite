"""Account role assignment and post-score pattern ranking (Stage 4).

Roles vocabulary: source, intermediary, collection, distribution, circular,
destination, exposure. Roles are derived from pattern memberships, base
intermediary evidence and retrospective cluster-exposure context only — never
from an unsupported neighbour-risk copy.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from analytics.pattern_schema import compute_pattern_overlaps
from analytics.risk_scoring import round_half_up
from core.config import AnalysisConfig, DEFAULT_CONFIG
from core.constants import ACCOUNT_ROLES

_ROLE_PRIORITY = [
    "circular",
    "collection",
    "distribution",
    "intermediary",
    "source",
    "destination",
    "exposure",
]


def assign_account_roles(
    accounts_df: pd.DataFrame,
    transactions_df: pd.DataFrame,
    patterns: list[dict[str, Any]],
    config: AnalysisConfig | None = None,
) -> pd.DataFrame:
    """Attach ``account_roles``, ``primary_role`` and ``role_evidence``."""

    cfg = config or DEFAULT_CONFIG
    out = accounts_df.copy()
    pattern_roles: dict[str, set[str]] = {}
    pattern_ids_by_acct: dict[str, list[str]] = {}
    for p in patterns:
        pid = str(p.get("pattern_id", ""))
        roles = p.get("roles", {})
        for acct, role_list in roles.items():
            acct = str(acct)
            if isinstance(role_list, str):
                role_list = [role_list]
            for role in role_list:
                if role in ACCOUNT_ROLES:
                    pattern_roles.setdefault(acct, set()).add(role)
            pattern_ids_by_acct.setdefault(acct, []).append(pid)

    # Related risky transaction exposure (retrospective context, not propagation).
    related_high: dict[str, int] = {}
    related_med: dict[str, int] = {}
    for row in transactions_df.itertuples(index=False):
        level = getattr(row, "risk_level", None)
        if level not in {"High", "Medium"}:
            continue
        for acct in {str(row.sender_account), str(row.receiver_account)}:
            if level == "High":
                related_high[acct] = related_high.get(acct, 0) + 1
            else:
                related_med[acct] = related_med.get(acct, 0) + 1

    roles_col: list[list[str]] = []
    primary_col: list[str] = []
    evidence_col: list[str] = []
    for _, row in out.iterrows():
        acct = str(row["account"])
        roles = set(pattern_roles.get(acct, set()))
        evidence_parts = []
        if roles:
            pids = sorted(set(pattern_ids_by_acct.get(acct, [])))
            evidence_parts.append(
                "pattern membership: " + ", ".join(pids[:8])
                + (" (+more)" if len(pids) > 8 else "")
            )
        if bool(row.get("potential_intermediary", False)):
            roles.add("intermediary")
            evidence_parts.append(
                "base intermediary criteria (FIFO forwarding, pass-through, support indicators)"
            )
        has_related_risk = (related_high.get(acct, 0) + related_med.get(acct, 0)) > 0
        directed_roles = roles - {"exposure"}
        if not directed_roles:
            if has_related_risk:
                roles.add("exposure")
                evidence_parts.append(
                    "retrospective cluster exposure only (related medium/high-risk transaction)"
                )
            else:
                net = float(row.get("total_sent", 0.0) or 0.0) - float(
                    row.get("total_received", 0.0) or 0.0
                )
                if int(row.get("outgoing_count", 0) or 0) > 0 and (
                    net > 0 or int(row.get("incoming_count", 0) or 0) == 0
                ):
                    roles.add("source")
                    evidence_parts.append("net sender activity")
                elif int(row.get("incoming_count", 0) or 0) > 0:
                    roles.add("destination")
                    evidence_parts.append("net receiver activity")
                else:
                    roles.add("exposure")
                    evidence_parts.append("no direct flow activity")
        # Keep deterministic, vocabulary-only ordered role list.
        ordered = [r for r in _ROLE_PRIORITY if r in roles]
        if not ordered:
            ordered = ["exposure"]
        primary = next((r for r in ordered if r != "exposure"), ordered[0])
        roles_col.append(ordered)
        primary_col.append(primary)
        evidence_col.append("; ".join(evidence_parts) if evidence_parts else "flow activity context")

    out["account_roles"] = roles_col
    out["primary_role"] = primary_col
    out["role_evidence"] = evidence_col
    out["pattern_ids"] = [
        sorted(set(pattern_ids_by_acct.get(str(acct), [])))
        for acct in out["account"].astype(str)
    ]
    return out


def rank_patterns(
    patterns: list[dict[str, Any]],
    transactions_df: pd.DataFrame,
    accounts_df: pd.DataFrame,
    config: AnalysisConfig | None = None,
) -> list[dict[str, Any]]:
    """Score and rank patterns using final canonical transaction/account scores."""

    _ = config or DEFAULT_CONFIG
    tx_scores = {
        str(r["transaction_id"]): int(round(float(r.get("risk_score", 0) or 0)))
        for _, r in transactions_df.iterrows()
    }
    acct_scores = {
        str(r["account"]): int(round(float(r.get("risk_score", 0) or 0)))
        for _, r in accounts_df.iterrows()
    }
    compute_pattern_overlaps(patterns)
    for p in patterns:
        tx_scores_list = [
            tx_scores.get(str(t), 0) for t in p.get("transaction_ids", [])
        ]
        acct_scores_list = [
            acct_scores.get(str(a), 0) for a in p.get("accounts", [])
        ]
        max_tx = max(tx_scores_list) if tx_scores_list else 0
        avg_tx = (
            float(np.mean(tx_scores_list)) if tx_scores_list else 0.0
        )
        max_acct = max(acct_scores_list) if acct_scores_list else 0
        strength = float(p.get("strength", 0.0) or 0.0)
        risk = round_half_up(
            min(
                100.0,
                0.40 * strength * 100.0
                + 0.30 * max_tx
                + 0.15 * avg_tx
                + 0.15 * max_acct,
            )
        )
        p["max_transaction_risk"] = int(max_tx)
        p["mean_transaction_risk"] = round(avg_tx, 2)
        p["max_account_risk"] = int(max_acct)
        p["pattern_risk_score"] = int(risk)
    patterns.sort(
        key=lambda p: (
            -int(p.get("pattern_risk_score", 0)),
            -float(p.get("strength", 0.0)),
            str(p.get("start_time", "")),
            str(p.get("pattern_id", "")),
        )
    )
    for idx, p in enumerate(patterns, start=1):
        p["rank"] = idx
    return patterns
