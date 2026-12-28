"""Dataset profiling report (computed from actual ingested data)."""

from __future__ import annotations

from collections import Counter
from typing import Any

import numpy as np
import pandas as pd

from core.config import AnalysisConfig, DEFAULT_CONFIG
from core.constants import EXPECTED_CHANNELS


def _round(value: Any, digits: int = 2) -> Any:
    try:
        if value is None or pd.isna(value):
            return None
        return round(float(value), digits)
    except (TypeError, ValueError):
        return None


def _quantiles(series: pd.Series) -> dict[str, float | None]:
    s = pd.to_numeric(series, errors="coerce").dropna()
    if len(s) == 0:
        return {k: None for k in ["min", "p25", "median", "mean", "p75", "p90", "p95", "p99", "max", "std"]}
    return {
        "min": _round(s.min()),
        "p25": _round(s.quantile(0.25)),
        "median": _round(s.median()),
        "mean": _round(s.mean()),
        "p75": _round(s.quantile(0.75)),
        "p90": _round(s.quantile(0.90)),
        "p95": _round(s.quantile(0.95)),
        "p99": _round(s.quantile(0.99)),
        "max": _round(s.max()),
        "std": _round(s.std()),
    }


def build_profile_report(
    raw_df: pd.DataFrame,
    normalized_df: pd.DataFrame,
    quality: dict[str, Any],
    result: Any,
    config: AnalysisConfig | None = None,
) -> dict[str, Any]:
    """Build a JSON-serializable profiling dictionary."""

    cfg = config or DEFAULT_CONFIG
    tx = normalized_df
    accounts_df = result.accounts
    senders = tx["sender_account"].astype(str)
    receivers = tx["receiver_account"].astype(str)

    hour_counts = tx["timestamp"].dt.hour.value_counts().reindex(range(24), fill_value=0)
    night_hours = list(range(cfg.night_start_hour, cfg.night_end_hour)) if cfg.night_start_hour <= cfg.night_end_hour else list(range(cfg.night_start_hour, 24)) + list(range(0, cfg.night_end_hour))
    nighttime_share = float(hour_counts.loc[[h for h in night_hours if h in hour_counts.index]].sum() / max(1, len(tx)))

    channel_counts = tx["channel"].astype(str).value_counts().to_dict()
    city_counts = tx["city"].astype(str).value_counts().to_dict()
    age_series = tx["sender_account_age_days"].dropna()
    new_acct_count = int((age_series < cfg.new_account_age_days).sum()) if len(age_series) else 0

    all_accounts = sorted(set(senders) | set(receivers))
    sender_set, receiver_set = set(senders), set(receivers)
    sender_only = sorted(sender_set - receiver_set)
    receiver_only = sorted(receiver_set - sender_set)
    both_sides = sorted(sender_set & receiver_set)

    tx_per_account = pd.concat([senders, receivers]).value_counts()
    top_senders = (
        tx.groupby("sender_account")
        .agg(count=("transaction_id", "count"), volume=("amount", "sum"))
        .sort_values(["count", "volume"], ascending=[False, False])
        .head(10)
        .reset_index()
        .to_dict("records")
    )
    top_receivers = (
        tx.groupby("receiver_account")
        .agg(count=("transaction_id", "count"), volume=("amount", "sum"))
        .sort_values(["count", "volume"], ascending=[False, False])
        .head(10)
        .reset_index()
        .to_dict("records")
    )
    top_volume = (
        tx.groupby("sender_account")["amount"].sum().sort_values(ascending=False).head(10)
    )
    top_volume_accounts = [
        {"account": str(acct), "sent_volume": _round(val)} for acct, val in top_volume.items()
    ]

    triggered_counts = Counter()
    for inds in result.transactions["indicators"]:
        for ind in inds:
            if ind["triggered"]:
                triggered_counts[ind["feature"]] += 1

    account_triggered = Counter()
    for inds in result.accounts["indicators"]:
        for ind in inds:
            if ind["triggered"]:
                account_triggered[ind["feature"]] += 1

    high_tx = result.transactions[result.transactions["risk_level"] == "High"].sort_values(
        ["risk_score", "transaction_id"], ascending=[False, True]
    )
    high_tx_examples = []
    for _, row in high_tx.head(5).iterrows():
        high_tx_examples.append(
            {
                "transaction_id": str(row["transaction_id"]),
                "timestamp": str(row["timestamp"]),
                "sender_account": str(row["sender_account"]),
                "receiver_account": str(row["receiver_account"]),
                "amount": _round(row["amount"]),
                "channel": str(row["channel"]),
                "city": str(row["city"]),
                "risk_score": int(row["risk_score"]),
                "triggered_features": list(row["triggered_features"]),
                "explanation": str(row["explanation"]),
            }
        )

    candidates = result.accounts[result.accounts["potential_intermediary"] == True].sort_values(  # noqa: E712
        ["risk_score", "account"], ascending=[False, True]
    )
    candidate_rows = []
    for _, row in candidates.head(10).iterrows():
        candidate_rows.append(
            {
                "account": str(row["account"]),
                "risk_score": int(row["risk_score"]),
                "risk_level": str(row["risk_level"]),
                "incoming_count": int(row["incoming_count"]),
                "outgoing_count": int(row["outgoing_count"]),
                "total_received": _round(row["total_received"]),
                "total_sent": _round(row["total_sent"]),
                "forwarded_volume_ratio": _round(row["forwarded_volume_ratio"], 3),
                "min_forward_delay_minutes": _round(row["min_forward_delay_minutes"]),
                "layering_event_count": int(row["layering_event_count"]),
                "fan_in_24h_max": int(row["fan_in_24h_max"]),
                "sender_age_days_min": _round(row["sender_age_days_min"]),
                "support_count": int(row["intermediary_support_count"]),
                "explanation": str(row["explanation"]),
            }
        )

    # Representative original-feature examples.
    layering_examples = []
    lay_rows = result.transactions[result.transactions["is_layering_match"] == True].sort_values(  # noqa: E712
        ["layering_similarity_severity", "risk_score"], ascending=[False, False]
    )
    for _, row in lay_rows.head(3).iterrows():
        layering_examples.append(
            {
                "transaction_id": str(row["transaction_id"]),
                "sender_account": str(row["sender_account"]),
                "receiver_account": str(row["receiver_account"]),
                "amount": _round(row["amount"]),
                "direction": str(row["layering_similarity_direction"]),
                "relative_difference": _round(
                    row["layering_forward_diff"]
                    if row["layering_similarity_direction"] in {"forward", "both"}
                    else row["layering_backward_diff"],
                    4,
                ),
                "matched_transaction_id": (
                    str(row["layering_forward_matched_tx"])
                    if row["layering_similarity_direction"] in {"forward", "both"}
                    else str(row["layering_backward_matched_tx"])
                ),
                "severity": _round(row["layering_similarity_severity"], 3),
                "risk_score": int(row["risk_score"]),
            }
        )
    fanin_examples = []
    fan_rows = result.transactions[result.transactions["is_coordinated_fanin"] == True].sort_values(  # noqa: E712
        ["risk_score", "coordinated_fanin_severity"], ascending=[False, False]
    )
    for _, row in fan_rows.head(3).iterrows():
        fanin_examples.append(
            {
                "transaction_id": str(row["transaction_id"]),
                "receiver_account": str(row["receiver_account"]),
                "amount": _round(row["amount"]),
                "distinct_senders_in_window": int(row["receiver_distinct_senders_window"]),
                "window_inflow_total": _round(row["receiver_window_inflow_total"]),
                "severity": _round(row["coordinated_fanin_severity"], 3),
                "risk_score": int(row["risk_score"]),
            }
        )

    chain_lengths = Counter(len(c["transaction_ids"]) for c in result.chains)
    top_chains = []
    for chain in result.chains[:3]:
        top_chains.append(
            {
                "chain_id": chain["chain_id"],
                "chain_risk_score": chain["chain_risk_score"],
                "account_sequence": chain["account_sequence"],
                "transaction_ids": chain["transaction_ids"],
                "duration_minutes": chain["duration_minutes"],
                "initial_amount": chain["initial_amount"],
                "final_amount": chain["final_amount"],
                "explanation": chain["explanation"],
            }
        )

    network = result.network_summary
    pattern_counts = dict(
        sorted(Counter(p["pattern_type"] for p in result.patterns).items())
    )
    if str(result.source_name) == "sample_transactions.csv":
        provenance = (
            "This profile describes the bundled synthetic demo sample "
            "data/sample_transactions.csv (not the organizer dataset). Organizer "
            "ground-truth fraud labels are withheld from participants; observations "
            "are analytical hypotheses only."
        )
    else:
        provenance = (
            f"This profile describes the provided dataset {result.source_name} "
            "(1,000 rows, documented schema). Organizer ground-truth fraud labels are "
            "withheld from participants; observations are analytical hypotheses only "
            "and are not accuracy claims."
        )
    return {
        "provenance_note": provenance,
        "source_name": str(result.source_name),
        "milestone": "TRACE Lite Release Candidate 1",
        "row_count": int(len(tx)),
        "raw_columns": list(raw_df.columns),
        "normalized_columns": [
            "transaction_id",
            "timestamp",
            "sender_account",
            "receiver_account",
            "amount",
            "channel",
            "city",
            "sender_account_age_days",
        ],
        "dtypes": {str(k): str(v) for k, v in tx[["timestamp", "amount", "sender_account_age_days"]].dtypes.items()},
        "quality": {
            "total_rows": quality.get("total_rows"),
            "accepted_rows": quality.get("accepted_rows"),
            "rejected_rows": quality.get("rejected_rows"),
            "missing_value_counts": quality.get("missing_value_counts", {}),
            "duplicate_transaction_id_count": quality.get("duplicate_transaction_id_count", 0),
            "unexpected_channels": quality.get("unexpected_channels", {}),
            "warning_counts": quality.get("warning_counts", {}),
            "timezone_handling": quality.get("timezone_handling", ""),
        },
        "unique_senders": len(sender_set),
        "unique_receivers": len(receiver_set),
        "unique_accounts": len(all_accounts),
        "total_volume_kzt": _round(tx["amount"].sum()),
        "amount_stats": _quantiles(tx["amount"]),
        "hourly_distribution": {str(h): int(hour_counts.loc[h]) for h in range(24)},
        "nighttime_window": [cfg.night_start_hour, cfg.night_end_hour],
        "nighttime_share": _round(nighttime_share, 4),
        "channel_distribution": {str(k): int(v) for k, v in sorted(channel_counts.items())},
        "expected_channels": list(EXPECTED_CHANNELS),
        "city_distribution": {str(k): int(v) for k, v in sorted(city_counts.items(), key=lambda kv: -kv[1])},
        "account_age_stats": _quantiles(age_series),
        "new_account_rows": new_acct_count,
        "new_account_threshold_days": cfg.new_account_age_days,
        "account_side_counts": {
            "sender_only": len(sender_only),
            "receiver_only": len(receiver_only),
            "both_sides": len(both_sides),
        },
        "transactions_per_account": {
            "median": _round(tx_per_account.median()),
            "mean": _round(tx_per_account.mean()),
            "max": int(tx_per_account.max()),
            "cumulative_share_top_10_percent": _round(
                tx_per_account.sort_values(ascending=False).head(max(1, len(tx_per_account) // 10)).sum()
                / max(1, tx_per_account.sum()),
                4,
            ),
        },
        "top_senders_by_count": [
            {
                "account": str(r["sender_account"]),
                "count": int(r["count"]),
                "volume": _round(r["volume"]),
            }
            for r in top_senders
        ],
        "top_receivers_by_count": [
            {
                "account": str(r["receiver_account"]),
                "count": int(r["count"]),
                "volume": _round(r["volume"]),
            }
            for r in top_receivers
        ],
        "top_volume_accounts": top_volume_accounts,
        "totals": {
            "total_sent_sum": _round(accounts_df["total_sent"].sum()),
            "total_received_sum": _round(accounts_df["total_received"].sum()),
            "accounts_with_both_in_and_out": int(
                ((accounts_df["incoming_count"] > 0) & (accounts_df["outgoing_count"] > 0)).sum()
            ),
        },
        "graph": {
            "nodes": int(network.get("node_count", 0)),
            "edges": int(network.get("edge_count", 0)),
            "density": _round(network.get("density", 0), 6),
            "weakly_connected_components": int(network.get("weakly_connected_components", 0)),
            "strongly_connected_components": int(network.get("strongly_connected_components", 0)),
            "largest_weak_component_size": int(network.get("largest_weak_component_size", 0)),
            "isolated_nodes": int(network.get("isolated_node_count", 0)),
            "top_betweenness": [
                {
                    "account": str(r["account"]),
                    "betweenness_centrality": _round(r.get("betweenness_centrality"), 6),
                    "pagerank": _round(r.get("pagerank"), 6),
                }
                for r in network.get("top_betweenness", [])
            ],
        },
        "triggered_indicator_counts": dict(sorted(triggered_counts.items())),
        "pattern_counts": pattern_counts,
        "pattern_total": int(len(result.patterns)),
        "patterns_ranked": [
            {
                "rank": p.get("rank"),
                "pattern_id": p.get("pattern_id"),
                "pattern_type": p.get("pattern_type"),
                "strength": p.get("strength"),
                "pattern_risk_score": p.get("pattern_risk_score"),
                "transaction_ids": p.get("transaction_ids", []),
                "accounts": p.get("accounts", []),
                "limitations": p.get("limitations", ""),
            }
            for p in result.patterns[:20]
        ],
        "account_triggered_indicator_counts": dict(sorted(account_triggered.items())),
        "risk_distribution": {
            "transactions": result.transactions["risk_level"].value_counts().to_dict(),
            "accounts": result.accounts["risk_level"].value_counts().to_dict(),
        },
        "potential_intermediary_count": int(len(candidates)),
        "candidate_intermediaries": candidate_rows,
        "chain_count": int(len(result.chains)),
        "chain_lengths": {str(k): int(v) for k, v in sorted(chain_lengths.items())},
        "chain_unique_transaction_count": int(
            len({t for c in result.chains for t in c["transaction_ids"]})
        ),
        "top_chains": top_chains,
        "original_feature_examples": {
            "layering_similarity": layering_examples,
            "coordinated_fanin": fanin_examples,
        },
        "high_risk_transaction_examples": high_tx_examples,
        "high_risk_account_examples": candidate_rows[:3],
        "reproducibility": {
            "sample_generator_seed": 20261228,
            "config": cfg.to_dict(),
            "scoring_method": getattr(result, "scoring_summary", {}).get(
                "method", cfg.scoring_method
            ),
        },
    }


def render_data_analysis_markdown(report: dict[str, Any]) -> str:
    """Render a readable DATA_ANALYSIS.md from the computed profile."""

    q = report["quality"]
    a = report["amount_stats"]
    g = report["graph"]
    lines: list[str] = []
    lines.append("# Dataset Analysis — TRACE Lite Release Candidate 1\n")
    lines.append("## 0. Important provenance note\n")
    lines.append(
        f"> **{report.get('provenance_note', 'This profile describes the provided dataset.')}** "
        "No precision, recall or accuracy metric is claimed because organizer "
        "ground-truth fraud labels are withheld from participants.\n"
    )
    lines.append("## 1. Schema, volume and data quality\n")
    lines.append(
        f"- Rows: **{report['row_count']}** "
        f"(accepted: {q['accepted_rows']}, rejected: {q['rejected_rows']})"
    )
    lines.append(f"- Raw columns: `{', '.join(report['raw_columns'])}`")
    lines.append(
        "- Unique sender accounts: **{:,}**; unique receiver accounts: **{:,}**; "
        "unique accounts overall: **{:,}**".format(
            report["unique_senders"], report["unique_receivers"], report["unique_accounts"]
        )
    )
    lines.append(
        f"- Total transaction volume: **{report['total_volume_kzt']:,.0f} KZT** across "
        f"{report['row_count']} transactions"
    )
    lines.append(
        f"- Missing values per column: `{q['missing_value_counts']}`"
    )
    lines.append(
        f"- Duplicate transaction IDs: **{q['duplicate_transaction_id_count']}**"
    )
    lines.append(
        f"- Unexpected channels: `{q['unexpected_channels'] or 'none'}`; "
        f"validation warnings: `{q['warning_counts'] or 'none'}`"
    )
    lines.append(
        "- Normalized data types: `timestamp` datetime64[ns] (timezone-naive), "
        "`amount` float64, `sender_account_age_days` float64; identifiers, "
        "`channel` and `city` are strings; `transaction_id` is preserved verbatim."
    )
    lines.append(f"- Timezone handling: {q['timezone_handling']}\n")
    lines.append("### Amount distribution (KZT)\n")
    lines.append("| Statistic | Value |")
    lines.append("|---|---:|")
    for key, label in [
        ("min", "Minimum"),
        ("p25", "25th percentile"),
        ("median", "Median"),
        ("mean", "Mean"),
        ("p75", "75th percentile"),
        ("p90", "90th percentile"),
        ("p95", "95th percentile"),
        ("p99", "99th percentile"),
        ("max", "Maximum"),
    ]:
        val = a.get(key)
        lines.append(f"| {label} | {val:,.0f} |" if val is not None else f"| {label} | n/a |")
    lines.append("")
    lines.append("## 2. Temporal, channel and geographic profile\n")
    lines.append(
        f"- Nighttime window configured: **{report['nighttime_window'][0]:02d}:00–"
        f"{report['nighttime_window'][1]:02d}:00**; share of transactions in window: "
        f"**{report['nighttime_share'] * 100:.1f}%**"
    )
    max_hour = max(report["hourly_distribution"].items(), key=lambda kv: kv[1])
    lines.append(
        f"- Peak activity hour: **{int(max_hour[0]):02d}:00** "
        f"({max_hour[1]} transactions); hourly counts: "
        + ", ".join(
            f"{int(h):02d}:{c}" for h, c in report["hourly_distribution"].items() if c > 0
        )
    )
    lines.append(
        "- Channel distribution: "
        + ", ".join(f"**{k}** {v}" for k, v in report["channel_distribution"].items())
        + f" (expected: {', '.join(report['expected_channels'])})"
    )
    lines.append(
        "- City distribution: "
        + ", ".join(f"**{k}** {v}" for k, v in report["city_distribution"].items())
    )
    lines.append("")
    lines.append("## 3. Account profile\n")
    sides = report["account_side_counts"]
    lines.append(
        f"- Accounts appearing only as sender: **{sides['sender_only']}**; only as "
        f"receiver: **{sides['receiver_only']}**; on both sides: **{sides['both_sides']}**"
    )
    age = report["account_age_stats"]
    lines.append(
        f"- Sender account age (days): min {age['min']}, median {age['median']}, "
        f"mean {age['mean']}, p95 {age['p95']}, max {age['max']}; rows with sender age "
        f"under {report['new_account_threshold_days']} days: **{report['new_account_rows']}**"
    )
    tpa = report["transactions_per_account"]
    lines.append(
        f"- Transactions per account: median {tpa['median']}, mean {tpa['mean']}, "
        f"max {tpa['max']}; top 10% of accounts account for "
        f"**{tpa['cumulative_share_top_10_percent'] * 100:.1f}%** of account-transaction links"
    )
    lines.append(
        "- Top senders by transaction count: "
        + "; ".join(
            f"{r['account']} ({r['count']} tx, {r['volume']:,.0f} KZT)"
            for r in report["top_senders_by_count"][:5]
        )
    )
    lines.append(
        "- Top receivers by transaction count: "
        + "; ".join(
            f"{r['account']} ({r['count']} tx, {r['volume']:,.0f} KZT)"
            for r in report["top_receivers_by_count"][:5]
        )
    )
    totals = report["totals"]
    lines.append(
        f"- Aggregate outgoing volume across accounts: {totals['total_sent_sum']:,.0f} KZT; "
        f"aggregate incoming volume: {totals['total_received_sum']:,.0f} KZT "
        f"(both equal the dataset transaction volume); accounts with both incoming and "
        f"outgoing activity: **{totals['accounts_with_both_in_and_out']}**"
    )
    lines.append("")
    lines.append("## 4. Initial graph structure\n")
    lines.append(
        f"- Directed multi-graph: **{g['nodes']} nodes**, **{g['edges']} edges** "
        f"(one edge per transaction; parallel transfers preserved)"
    )
    lines.append(
        f"- Density {g['density']}; weakly connected components "
        f"**{g['weakly_connected_components']}**; strongly connected components "
        f"**{g['strongly_connected_components']}**; largest weak component "
        f"**{g['largest_weak_component_size']}** nodes; isolated nodes "
        f"**{g['isolated_nodes']}**"
    )
    lines.append(
        "- Highest betweenness centrality: "
        + "; ".join(
            f"{r['account']} ({r['betweenness_centrality']:.4f})"
            for r in g["top_betweenness"][:5]
        )
    )
    lines.append("")
    lines.append("## 5. Behavioral patterns found and candidate intermediaries\n")
    lines.append(
        "Triggered transaction indicator counts (before scoring; one transaction can "
        "trigger several indicators):\n"
    )
    for k, v in sorted(
        report["triggered_indicator_counts"].items(), key=lambda kv: -kv[1]
    ):
        lines.append(f"- `{k}`: **{v}** transactions")
    lines.append("")
    lines.append(
        f"Candidate intermediary accounts identified by multiple supporting account "
        f"conditions: **{report['potential_intermediary_count']}**"
    )
    lines.append(
        f"Evidence-backed linear intermediary chains detected: **{report['chain_count']}** "
        f"(covering {report['chain_unique_transaction_count']} unique transactions); "
        f"chain length distribution (edges): `{report['chain_lengths']}`\n"
    )
    pattern_counts = report.get("pattern_counts", {})
    if pattern_counts:
        lines.append(
            "Unified temporal/behavioral patterns detected (ranked separately from "
            "linear chains): **"
            + str(report.get("pattern_total", sum(pattern_counts.values())))
            + "** — "
            + ", ".join(f"`{k}`: {v}" for k, v in pattern_counts.items())
            + "\n"
        )
    if report["candidate_intermediaries"]:
        lines.append("| Account | Risk | Received | Forwarded ratio | Fastest delay | Layering events | Fan-in max | Age (d) |")
        lines.append("|---|---:|---:|---:|---:|---:|---:|---:|")
        for row in report["candidate_intermediaries"][:8]:
            lines.append(
                f"| {row['account']} | {row['risk_score']} {row['risk_level']} | "
                f"{row['total_received']:,.0f} | {row['forwarded_volume_ratio']:.2f} | "
                f"{row['min_forward_delay_minutes'] if row['min_forward_delay_minutes'] is not None else 'n/a'} min | "
                f"{row['layering_event_count']} | {row['fan_in_24h_max']} | "
                f"{row['sender_age_days_min'] if row['sender_age_days_min'] is not None else 'n/a'} |"
            )
        lines.append("")
    lines.append("## 6. Original features selected from the data\n")
    lines.append(
        "Two dataset-justified original features were implemented (both distinct from "
        "the standard amount-deviation, nighttime, burst, new-recipient and "
        "fast-forwarding indicators):\n"
    )
    lines.append(
        "1. **Layering amount similarity (`layering_similarity`)** — checks whether "
        "the amount passed onward on an adjacent hop within 24 h is nearly identical "
        "to the incoming/outgoing transfer (relative difference ≤ 10%). It occurs on "
        f"**{report['triggered_indicator_counts'].get('layering_similarity', 0)}** "
        "transactions in this dataset and directly matches pass-through hops where "
        "each hop retains most of the previous amount. "
        "Distinct from fast forwarding, which measures the *share* of funds moved "
        "regardless of amount preservation."
    )
    lay = report["original_feature_examples"]["layering_similarity"]
    if lay:
        ex = lay[0]
        lines.append(
            f"   - Example: `{ex['transaction_id']}` ({ex['sender_account']} → "
            f"{ex['receiver_account']}, {ex['amount']:,.0f} KZT) matches "
            f"`{ex['matched_transaction_id']}` on the {ex['direction']} hop with "
            f"relative amount difference {ex['relative_difference'] * 100:.1f}% "
            f"(risk score {ex['risk_score']})."
        )
    lines.append(
        "2. **Coordinated fan-in (`coordinated_fanin`)** — counts distinct senders "
        "transferring into the same receiver within a rolling 24 h window; ≥3 distinct "
        "senders triggers a fan-in pattern. It occurs on "
        f"**{report['triggered_indicator_counts'].get('coordinated_fanin', 0)}** "
        "transactions and captures collection hubs that aggregate small inflows from "
        "several accounts before forwarding. Distinct from sender-side rapid outgoing "
        "bursts."
    )
    fan = report["original_feature_examples"]["coordinated_fanin"]
    if fan:
        ex = fan[0]
        lines.append(
            f"   - Example: `{ex['transaction_id']}` into `{ex['receiver_account']}` "
            f"({ex['amount']:,.0f} KZT) sits in a 24 h window with "
            f"{ex['distinct_senders_in_window']} distinct senders and "
            f"{ex['window_inflow_total']:,.0f} KZT total inflow (risk score "
            f"{ex['risk_score']})."
        )
    lines.append("")
    lines.append("## 7. Detected pattern types and limitations\n")
    lines.append(
        "Milestone 2A separates behavioral patterns from temporal network patterns "
        "and ranks all pattern records by final evidence strength and canonical risk "
        "scores. Every pattern carries accounts, transaction IDs, directed relations, "
        "timestamps, amounts, duration, consistency, strength, roles, explanation, "
        "limitations and overlap disclosure. Representative ranked patterns:\n"
    )
    for p in report.get("patterns_ranked", [])[:12]:
        lines.append(
            f"- **#{p.get('rank', '?')} {p.get('pattern_id')}** "
            f"(`{p.get('pattern_type')}`, strength {float(p.get('strength', 0.0)):.2f}, "
            f"pattern risk {p.get('pattern_risk_score', 'n/a')}/100): "
            f"{len(p.get('transaction_ids', []))} transaction(s), "
            f"{len(p.get('accounts', []))} account(s). "
            f"*Limitation:* {p.get('limitations', '')}"
        )
    lines.append("")
    lines.append(
        "Pattern detections are retrospective analytical evidence, not proof of fraud, "
        "fund tracing or account control. Legitimate recurring payments, merchant "
        "collections, payroll, refunds or treasury consolidation can resemble some "
        "patterns; human review is required."
    )
    lines.append("")
    lines.append("## 8. Reproducibility\n")
    lines.append("```bash")
    lines.append("python scripts/profile_dataset.py       # regenerate this report + profile JSON")
    lines.append("python scripts/run_pipeline.py --input transactions.csv --output results.csv")
    lines.append("python scripts/m2a_validation.py        # scenarios, method comparison, sensitivity, ablation")
    lines.append("streamlit run app.py")
    lines.append("```")
    lines.append("")
    lines.append(
        "When profiling a different dataset, pass `--input /path/to/file.csv`; no "
        "code changes are required. The bundled synthetic demo sample remains "
        "available at `data/sample_transactions.csv` for offline demos."
    )
    lines.append("")
    return "\n".join(lines)
