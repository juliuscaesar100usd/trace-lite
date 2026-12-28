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
    night_end_hour: int = 6            # exclusive, 06:00 (24 allowed = end of day)
    rapid_window_minutes: int = 60
    rapid_min_transactions: int = 3

    # Amount deviation / leave-one-out baseline
    amount_deviation_min_ratio: float = 3.0
    amount_baseline_full_history_min: int = 2   # other outgoing tx for full confidence
    amount_baseline_single_history_confidence: float = 0.55

    # Fast forwarding / pass-through (FIFO monetary matching window)
    fast_forward_window_hours: float = 24.0
    fast_forward_min_ratio: float = 0.5

    # Original feature: near-identical layering across hops
    layering_window_hours: float = 24.0
    layering_max_relative_diff: float = 0.10

    # Original feature: coordinated fan-in (distinct senders)
    fan_in_window_hours: float = 24.0
    fan_in_min_distinct_senders: int = 3

    # Account context
    new_account_age_days: int = 30

    # Behavioral patterns (Stage 2)
    repeated_transfer_min_count: int = 4
    repeated_transfer_window_hours: float = 24.0
    repeated_transfer_max_relative_range: float = 0.03
    repeated_transfer_round_step: float = 10000.0
    repeated_transfer_round_tolerance: float = 0.02

    coordinated_amount_min_count: int = 4
    coordinated_amount_min_senders: int = 4
    coordinated_amount_window_hours: float = 24.0
    coordinated_amount_max_relative_diff: float = 0.03
    coordinated_amount_dominant_share: float = 0.75

    takeover_burst_window_minutes: int = 30
    takeover_burst_min_transactions: int = 4
    takeover_burst_min_night_fraction: float = 0.5
    takeover_burst_min_new_recipient_fraction: float = 0.6
    takeover_burst_max_duration_minutes: float = 30.0
    takeover_burst_anomaly_ratio_threshold: float = 2.0

    # Temporal network patterns (Stage 3)
    cycle_min_length: int = 3
    cycle_max_length: int = 6
    cycle_max_hop_hours: float = 24.0
    cycle_max_duration_hours: float = 24.0
    cycle_min_amount_ratio: float = 0.5
    cycle_max_amount_ratio: float = 1.5
    cycle_max_cycles: int = 50

    aggregation_min_senders: int = 3
    aggregation_min_forwarded_ratio: float = 0.5
    split_min_recipients: int = 2
    split_min_forwarded_ratio: float = 0.5
    split_max_forwarded_ratio: float = 1.1

    # Intermediary candidate & chain detection
    chain_hop_window_hours: float = 24.0
    chain_min_amount_ratio: float = 0.25
    chain_max_amount_ratio: float = 2.0
    chain_max_edges: int = 6
    chain_max_chains: int = 50
    intermediary_min_forwarded_ratio: float = 0.5
    intermediary_fast_delay_minutes: float = 120.0

    # Scoring approach (Stage 4). Choices: "legacy_additive",
    # "weighted_additive", "evidence_family" (selected default).
    scoring_method: str = "evidence_family"
    family_decay: float = 0.5

    # Pattern overlap/ranking
    pattern_overlap_min_shared_tx: int = 1

    # Ingestion safety
    max_upload_mb: float = 10.0

    def to_dict(self) -> dict:
        return asdict(self)

    def cache_key(self) -> tuple:
        return tuple(sorted(self.to_dict().items()))


DEFAULT_CONFIG = AnalysisConfig()
