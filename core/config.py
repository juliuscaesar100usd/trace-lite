"""Central, immutable analysis configuration.

The same configuration object drives the dashboard and the CLI exporter so
both always use the exact same canonical analysis.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class AnalysisConfig:
    """All tunable parameters of the deterministic analysis pipeline."""

    # Temporal indicators
    night_start_hour: int = 0          # inclusive, 00:00
    night_end_hour: int = 6            # exclusive, 06:00
    rapid_window_minutes: int = 60
    rapid_min_transactions: int = 3

    # Amount deviation
    amount_deviation_min_ratio: float = 3.0

    # Fast forwarding / pass-through
    fast_forward_window_hours: float = 24.0
    fast_forward_min_ratio: float = 0.5

    # Original feature: near-identical layering across hops
    layering_window_hours: float = 24.0
    layering_max_relative_diff: float = 0.10

    # Original feature: coordinated fan-in
    fan_in_window_hours: float = 24.0
    fan_in_min_distinct_senders: int = 3

    # Account context
    new_account_age_days: int = 30

    # Intermediary candidate & chain detection
    chain_hop_window_hours: float = 24.0
    chain_min_amount_ratio: float = 0.25
    chain_max_amount_ratio: float = 2.0
    chain_max_edges: int = 6
    chain_max_chains: int = 50
    intermediary_min_forwarded_ratio: float = 0.5
    intermediary_fast_delay_minutes: float = 120.0

    # Ingestion safety
    max_upload_mb: float = 10.0

    def to_dict(self) -> dict:
        return asdict(self)

    def cache_key(self) -> tuple:
        return tuple(sorted(self.to_dict().items()))


DEFAULT_CONFIG = AnalysisConfig()
