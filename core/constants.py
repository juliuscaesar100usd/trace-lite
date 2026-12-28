"""Shared constants for TRACE Lite (Milestone 2A).

All product-contract values (risk levels, required schema, disclaimer), the
final indicator weights, evidence-family maps and pattern/role vocabularies
live here so scoring, explanations, UI and exports stay consistent.
"""

from __future__ import annotations

APP_NAME = "TRACE Lite"
TAGLINE = "Follow the money. Reveal the network. Protect the people."

DISCLAIMER = (
    "Risk scores indicate potentially suspicious activity and are not proof of "
    "fraud. Low risk does not prove legitimacy; high risk does not prove criminal "
    "behavior. All flagged activity requires human review."
)

SHORT_DISCLAIMER = (
    "Analyst decision support only — scores are not proof of fraud."
)

# Exact organizer schema (after column-name normalisation).
REQUIRED_COLUMNS: list[str] = [
    "transaction_id",
    "timestamp",
    "sender_account",
    "receiver_account",
    "amount",
    "channel",
    "city",
    "sender_account_age_days",
]

EXPECTED_CHANNELS: tuple[str, ...] = ("mobile", "atm", "card", "web")

CHANNEL_ALIASES: dict[str, str] = {
    "mobile": "mobile",
    "mobile_app": "mobile",
    "mobileapp": "mobile",
    "app": "mobile",
    "atm": "atm",
    "card": "card",
    "web": "web",
    "online": "web",
    "internet": "web",
}

# Risk level contract. Scores are integer 0..100.
RISK_LOW_MAX = 39
RISK_MEDIUM_MAX = 69
RISK_HIGH_MIN = 70

RISK_LEVEL_LOW = "Low"
RISK_LEVEL_MEDIUM = "Medium"
RISK_LEVEL_HIGH = "High"

RISK_LEVEL_ORDER = [RISK_LEVEL_LOW, RISK_LEVEL_MEDIUM, RISK_LEVEL_HIGH]

# Visual palette (accessible, consistent across charts and UI).
RISK_COLORS: dict[str, str] = {
    RISK_LEVEL_LOW: "#1b8a5a",
    RISK_LEVEL_MEDIUM: "#d97706",
    RISK_LEVEL_HIGH: "#c62828",
}

RISK_BG_COLORS: dict[str, str] = {
    RISK_LEVEL_LOW: "#e7f5ee",
    RISK_LEVEL_MEDIUM: "#fef3e2",
    RISK_LEVEL_HIGH: "#fde8e8",
}

# ----------------------------------------------------------------------
# Transaction indicators / weights (Milestone 2A final configuration)
# ----------------------------------------------------------------------
TX_INDICATORS = (
    "amount_deviation",
    "nighttime_activity",
    "rapid_outgoing",
    "new_recipient",
    "fast_forwarding",
    "layering_similarity",
    "coordinated_fanin",
    "repeated_near_identical",
    "structuring_round_amounts",
    "coordinated_amount_similarity",
    "account_takeover_burst",
    "linear_flow",
    "circular_flow",
    "aggregation_flow",
    "split_flow",
)

# Legacy Milestone 1 indicator tuple/weights, retained for baseline comparison
# in Stage 4/6 only. Production scoring uses TRANSACTION_WEIGHTS below.
LEGACY_TX_INDICATORS = (
    "amount_deviation",
    "nighttime_activity",
    "rapid_outgoing",
    "new_recipient",
    "fast_forwarding",
    "layering_similarity",
    "coordinated_fanin",
)

LEGACY_TRANSACTION_WEIGHTS: dict[str, int] = {
    "amount_deviation": 30,
    "nighttime_activity": 6,
    "rapid_outgoing": 18,
    "new_recipient": 14,
    "fast_forwarding": 34,
    "layering_similarity": 26,
    "coordinated_fanin": 14,
}

# Final Milestone 2A transaction weights. Largest two weights (34 + 32 = 66)
# sum below the High threshold (70), so a single indicator can never reach
# Medium/High and High still requires multiple independent indicators. The
# evidence-family aggregation in risk_scoring applies diminishing returns
# within each family to limit correlated double counting.
TRANSACTION_WEIGHTS: dict[str, int] = {
    "amount_deviation": 30,
    "nighttime_activity": 6,
    "rapid_outgoing": 16,
    "new_recipient": 8,
    "fast_forwarding": 34,
    "layering_similarity": 26,
    "coordinated_fanin": 12,
    "repeated_near_identical": 32,
    "structuring_round_amounts": 24,
    "coordinated_amount_similarity": 30,
    "account_takeover_burst": 32,
    "linear_flow": 30,
    "circular_flow": 28,
    "aggregation_flow": 24,
    "split_flow": 22,
}

# Evidence families (for diminishing-return aggregation and explanations).
TX_EVIDENCE_FAMILY: dict[str, str] = {
    "amount_deviation": "sender_behavior",
    "rapid_outgoing": "sender_behavior",
    "account_takeover_burst": "behavioral_pattern",
    "repeated_near_identical": "behavioral_pattern",
    "structuring_round_amounts": "amount_structure",
    "coordinated_amount_similarity": "behavioral_pattern",
    "fast_forwarding": "flow_dynamics",
    "layering_similarity": "flow_dynamics",
    "coordinated_fanin": "network_structure",
    "linear_flow": "network_structure",
    "circular_flow": "network_structure",
    "aggregation_flow": "network_structure",
    "split_flow": "network_structure",
    "nighttime_activity": "context",
    "new_recipient": "context",
}

# ----------------------------------------------------------------------
# Account indicators / weights
# ----------------------------------------------------------------------
ACCOUNT_INDICATORS = (
    "intermediary_behavior",
    "transaction_risk_exposure",
    "amount_deviation_history",
    "rapid_activity_burst",
    "counterparty_funneling",
    "network_intermediary_position",
    "new_account_context",
    "repeated_transfer_activity",
    "structuring_round_activity",
    "coordinated_amount_collection",
    "account_takeover_burst",
    "aggregation_hub_behavior",
    "split_flow_behavior",
    "circular_flow_participation",
    "linear_flow_participation",
)

LEGACY_ACCOUNT_INDICATORS = (
    "intermediary_behavior",
    "transaction_risk_exposure",
    "amount_deviation_history",
    "rapid_activity_burst",
    "counterparty_funneling",
    "network_intermediary_position",
    "new_account_context",
)

LEGACY_ACCOUNT_WEIGHTS: dict[str, int] = {
    "intermediary_behavior": 44,
    "transaction_risk_exposure": 20,
    "amount_deviation_history": 14,
    "rapid_activity_burst": 12,
    "counterparty_funneling": 12,
    "network_intermediary_position": 16,
    "new_account_context": 4,
}

# Final Milestone 2A account weights. Largest two weights (38 + 30 = 68)
# sum below 70; exposure is deliberately small/contextual so neighbouring
# transaction risk cannot by itself drive an account to High (no unjustified
# neighbour-risk propagation).
ACCOUNT_WEIGHTS: dict[str, int] = {
    "intermediary_behavior": 38,
    "transaction_risk_exposure": 8,
    "amount_deviation_history": 12,
    "rapid_activity_burst": 10,
    "counterparty_funneling": 14,
    "network_intermediary_position": 16,
    "new_account_context": 3,
    "repeated_transfer_activity": 30,
    "structuring_round_activity": 16,
    "coordinated_amount_collection": 30,
    "account_takeover_burst": 30,
    "aggregation_hub_behavior": 26,
    "split_flow_behavior": 22,
    "circular_flow_participation": 24,
    "linear_flow_participation": 20,
}

ACCOUNT_EVIDENCE_FAMILY: dict[str, str] = {
    "intermediary_behavior": "behavior",
    "amount_deviation_history": "behavior",
    "rapid_activity_burst": "behavior",
    "account_takeover_burst": "pattern",
    "repeated_transfer_activity": "behavior",
    "structuring_round_activity": "amount_structure",
    "network_intermediary_position": "network",
    "counterparty_funneling": "network",
    "aggregation_hub_behavior": "pattern",
    "split_flow_behavior": "pattern",
    "circular_flow_participation": "pattern",
    "linear_flow_participation": "pattern",
    "coordinated_amount_collection": "pattern",
    "transaction_risk_exposure": "context",
    "new_account_context": "context",
}

INDICATOR_LABELS: dict[str, str] = {
    "amount_deviation": "Amount deviation from sender baseline",
    "nighttime_activity": "Nighttime transaction (context)",
    "rapid_outgoing": "Rapid outgoing activity",
    "new_recipient": "New recipient (context)",
    "fast_forwarding": "Rapid forwarding of recent inflows",
    "layering_similarity": "Layering amount similarity",
    "coordinated_fanin": "Coordinated fan-in",
    "repeated_near_identical": "Repeated near-identical transfers to same recipient",
    "structuring_round_amounts": "Repeated round-amount structuring",
    "coordinated_amount_similarity": "Coordinated multi-sender amount similarity",
    "account_takeover_burst": "Account-takeover-like nighttime burst",
    "linear_flow": "Linear temporal flow pattern",
    "circular_flow": "Circular flow (round-tripping) pattern",
    "aggregation_flow": "Aggregation / fan-in to outflow pattern",
    "split_flow": "Split-flow distribution pattern",
    "intermediary_behavior": "Possible intermediary behavior",
    "transaction_risk_exposure": "Exposure to risky transactions (context)",
    "amount_deviation_history": "History of amount outliers",
    "rapid_activity_burst": "Outgoing burst activity",
    "counterparty_funneling": "Counterparty funneling",
    "network_intermediary_position": "Network connector position",
    "new_account_context": "New account (context only)",
    "repeated_transfer_activity": "Repeated near-identical transfers",
    "structuring_round_activity": "Repeated round-amount structuring activity",
    "coordinated_amount_collection": "Coordinated amount collection",
    "aggregation_hub_behavior": "Aggregation hub behavior",
    "split_flow_behavior": "Split-flow distribution behavior",
    "circular_flow_participation": "Circular-flow participation",
    "linear_flow_participation": "Linear-flow intermediary participation",
}

PATTERN_TYPES = (
    "linear",
    "circular",
    "aggregation",
    "split",
    "repeated_transfer",
    "coordinated_amount",
    "takeover_burst",
)

TEMPORAL_PATTERN_TYPES = ("linear", "circular", "aggregation", "split")
BEHAVIORAL_PATTERN_TYPES = ("repeated_transfer", "coordinated_amount", "takeover_burst")

PATTERN_TYPE_LABELS: dict[str, str] = {
    "linear": "Linear flow",
    "circular": "Circular flow",
    "aggregation": "Aggregation fan-in → outflow",
    "split": "Split-flow distribution",
    "repeated_transfer": "Repeated near-identical transfers",
    "coordinated_amount": "Coordinated multi-sender amount similarity",
    "takeover_burst": "Account-takeover-like burst",
}

ACCOUNT_ROLES = (
    "source",
    "intermediary",
    "collection",
    "distribution",
    "circular",
    "destination",
    "exposure",
)

PATTERN_LIMITATIONS: dict[str, str] = {
    "linear": (
        "Temporal/amount sequence evidence only; matching does not prove fund "
        "provenance or account control."
    ),
    "circular": (
        "Round-trip timing and amount consistency is consistent with circular "
        "movement but can also arise from refunds, netting or settlement; not "
        "proof of layering."
    ),
    "aggregation": (
        "Aggregation compares outgoing amounts with bounded FIFO-matched recent "
        "inflows; inflows may have other sources and matches are allocation "
        "hypotheses, not proof of origin."
    ),
    "split": (
        "Split-flow links one or more matched inflows to multiple outflows as an "
        "allocation hypothesis; legitimate treasury or payroll disbursement can "
        "produce similar shapes."
    ),
    "repeated_transfer": (
        "Repeated near-identical transfers can be legitimate instalments, "
        "subscriptions or scheduled payments; context and human review required."
    ),
    "coordinated_amount": (
        "Similar amounts from multiple senders can reflect merchant collections, "
        "shared bills or payroll; not proof of smurfing."
    ),
    "takeover_burst": (
        "Nighttime rapid outgoing activity to new recipients is retrospective "
        "pattern evidence and can have legitimate explanations; not proof of "
        "account takeover."
    ),
}

DEFAULT_MAX_UPLOAD_MB = 10.0
MAX_REASON_COUNT = 3
