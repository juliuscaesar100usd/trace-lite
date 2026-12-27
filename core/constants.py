"""Shared constants for TRACE Lite.

All thresholds that are part of the product contract (risk levels, required
schema, disclaimer) live here so the UI, scoring and export layers stay
consistent.
"""

from __future__ import annotations

APP_NAME = "TRACE Lite"
TAGLINE = "Follow the money. Reveal the network. Protect the people."

DISCLAIMER = (
    "Risk scores indicate potentially suspicious activity and are not proof of "
    "fraud. All flagged activity requires human review."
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

# Feature / indicator keys.
TX_INDICATORS = (
    "amount_deviation",
    "nighttime_activity",
    "rapid_outgoing",
    "new_recipient",
    "fast_forwarding",
    "layering_similarity",
    "coordinated_fanin",
)

ACCOUNT_INDICATORS = (
    "intermediary_behavior",
    "transaction_risk_exposure",
    "amount_deviation_history",
    "rapid_activity_burst",
    "counterparty_funneling",
    "network_intermediary_position",
    "new_account_context",
)

# Transaction risk weights. Sum = 142; final score is capped at 100.
# Important property: the two largest weights (34 + 30 = 64) are below the
# High threshold (70), so a transaction can only reach High when at least
# three independent indicators are triggered.
TRANSACTION_WEIGHTS: dict[str, int] = {
    "amount_deviation": 30,
    "nighttime_activity": 6,
    "rapid_outgoing": 18,
    "new_recipient": 14,
    "fast_forwarding": 34,
    "layering_similarity": 26,
    "coordinated_fanin": 14,
}

# Account risk weights. Sum = 122; final score is capped at 100.
# The two largest weights (44 + 20 = 64) are below the High threshold (70),
# so an account also needs at least three triggered indicators to reach High.
ACCOUNT_WEIGHTS: dict[str, int] = {
    "intermediary_behavior": 44,
    "transaction_risk_exposure": 20,
    "amount_deviation_history": 14,
    "rapid_activity_burst": 12,
    "counterparty_funneling": 12,
    "network_intermediary_position": 16,
    "new_account_context": 4,
}

INDICATOR_LABELS: dict[str, str] = {
    "amount_deviation": "Amount deviation from sender baseline",
    "nighttime_activity": "Nighttime transaction",
    "rapid_outgoing": "Rapid outgoing activity",
    "new_recipient": "New recipient",
    "fast_forwarding": "Rapid forwarding of funds",
    "layering_similarity": "Layering amount similarity (original)",
    "coordinated_fanin": "Coordinated fan-in (original)",
    "intermediary_behavior": "Possible intermediary behavior",
    "transaction_risk_exposure": "Exposure to risky transactions",
    "amount_deviation_history": "History of amount outliers",
    "rapid_activity_burst": "Outgoing burst activity",
    "counterparty_funneling": "Counterparty funneling",
    "network_intermediary_position": "Network connector position",
    "new_account_context": "New account (context only)",
}

DEFAULT_MAX_UPLOAD_MB = 10.0
MAX_REASON_COUNT = 3
