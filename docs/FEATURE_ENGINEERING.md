# Feature Engineering — Release Candidate 1 baseline

All features are deterministic functions of the transaction dataset and `AnalysisConfig`. Organizer ground-truth fraud labels are withheld from participants and are not used. Time arithmetic uses normalized naive timestamps (or UTC-naive if timezone-aware input was detected). Percentages are guarded against zero division and one-sided accounts retain explicit NaN/0 values.

## 1. Correctness semantics

- **Row-order invariance:** computed arrays are mapped back to caller order via index-safe assignment (`assign()`); identical results for shuffled input (tested on organizer).
- **Self-transfers (`sender == receiver`):** accepted by ingestion, counted separately (`self_transfer_count`), excluded from flow totals, counterparties, forwarding, layering, fan-in, rapid bursts, new-recipient and amount baselines; they receive neutral flow values and cannot create intermediary evidence.
- **Strict temporal order:** sequential forwarding/layering/linear/circular relations require inflows strictly earlier than outflows (`inflow_time < outflow_time`). Identical timestamps are simultaneous activity, not proven sequential forwarding. Non-sequential bookkeeping (e.g., new-recipient ordering) uses deterministic `(timestamp, transaction_id)` tie-breaks.
- **Bounded FIFO monetary matching (`analytics/monetary_matching.py`):** chronological allocation per account; only inflows within the configured window (default 24h) and strictly earlier than an outflow are eligible; each inflow/outflow can be matched at most up to its actual amount; an inflow may split across outflows and an outflow may draw from multiple inflows. Matches are an auditable allocation hypothesis, not proof of fund origin.
- **Night window:** supports wrap-around and `night_end_hour=24`; `[0,24)` covers all hours; `[22,24)` covers 22:00–23:59.
- **Leave-one-out and historical amount baselines:** `sender_median_outgoing_amount` excludes the current transaction; `sender_prior_median_outgoing_amount` uses strictly earlier outgoing transfers only; `sender_baseline_confidence` is 1.0 with ≥2 other outgoing transfers, 0.55 with 1, 0 with none. Severity is scaled by confidence; a single isolated transfer gets no deviation claim.
- **PageRank:** deterministic pure-Python weighted power iteration on the collapsed simple directed graph (weights = summed amounts, dangling nodes distributed uniformly); no silent uniform fallback due missing SciPy.

## 2. Transaction base features (`analytics/transaction_features.py`)

| Group | Features |
|---|---|
| Sender baseline | `sender_outgoing_count`, `sender_prior_history_count`, `sender_historical_prior_count`, `sender_median_outgoing_amount`, `sender_prior_median_outgoing_amount`, `sender_baseline_confidence`, `amount_deviation_ratio`, `amount_deviation_ratio_prior`, `amount_baseline_method` |
| Temporal | `hour`, `minute_of_day`, `is_nighttime`, `rapid_outgoing_count_window`, `rapid_outgoing_amount_window` |
| Recipient chronology | `is_new_recipient`, `new_recipient_prior_count`, `sender_prior_outgoing_count`, `sender_prior_new_recipient_rate`, `hours_since_last_to_recipient` |
| Forwarding (FIFO) | `recent_inflow_total`, `recent_inflow_latest_gap_minutes`, `recent_inflow_coverage`, `recent_inflow_share`, `matched_inflow_amount`, `matched_inflow_lot_total`, `matched_inflow_sender_count`, `sender_fast_forward_severity`, `receiver_forwarded_amount`, `receiver_forwarded_ratio`, `receiver_forward_first_delay_minutes`, `receiver_fast_forward_severity`, `fast_forward_severity`, `fast_forward_direction`, `fast_forward_matched_tx_ids` |
| Layering | `layering_forward_diff`, `layering_backward_diff`, `layering_forward_matched_tx`, `layering_backward_matched_tx`, `layering_similarity_severity`, `layering_similarity_direction` |
| Fan-in | `receiver_distinct_senders_window`, `receiver_window_inflow_total`, `coordinated_fanin_severity` |
| Convenience flags | `is_self_transfer`, `is_fast_forward`, `is_funded_forward`, `is_receiver_forwarded`, `is_layering_match`, `is_coordinated_fanin` |

Speed factor for forwarding severity: ≤30 min 1.0, ≤120 min 0.85, ≤360 min 0.75, ≤window 0.55, else 0.4. Forwarding severity = min(coverage, share) × speed with coverage/share ≥ 0.5. Layering severity = 1 − 0.3·(relative difference / max allowed difference) for differences ≤ 10% within 24h.

## 3. Behavioral features (`analytics/behavioral_patterns.py`)

| Detector | Config (defaults) | Tx features | Account features |
|---|---|---|---|
| Repeated near-identical same-pair transfers | ≥4 transfers, 24h window, relative amount range ≤3% | `repeated_transfer_count`, `repeated_transfer_total_amount`, `repeated_transfer_relative_range`, `repeated_transfer_is_round`, `repeated_transfer_severity`, `repeated_transfer_pattern_id` | `repeated_transfer_cluster_count`, outgoing/incoming counts, max group size, max severity, total amount |
| Round-amount structuring | ≥80% of repeated-group amounts within 2% of multiples of 10,000 KZT | `structuring_round_severity` | `repeated_transfer_round_cluster_count`, `repeated_transfer_round_max_severity` |
| Coordinated multi-sender amount similarity | ≥4 distinct senders, ≥4 transfers, 24h window, relative amount difference ≤3% | `coordinated_amount_sender_count`, `coordinated_amount_transfer_count`, `coordinated_amount_total`, `coordinated_amount_relative_range`, `coordinated_amount_severity`, `coordinated_amount_pattern_id` | `coordinated_amount_pattern_count`, max senders, max transfer count, total amount, max severity |
| Account-takeover-like burst | ≥4 outgoing transfers within ≤30 min, nighttime fraction ≥0.5, new-recipient fraction ≥0.6; anomaly ratio vs median reported/boosted | `takeover_burst_count`, `takeover_burst_total_amount`, `takeover_burst_duration_minutes`, `takeover_burst_night_fraction`, `takeover_burst_new_recipient_fraction`, `takeover_burst_anomaly_ratio`, `takeover_burst_severity`, `takeover_burst_pattern_id` | `takeover_burst_count`, max tx count, max total amount, max night/new fractions, max anomaly ratio, max severity |

## 4. Temporal network features (`analytics/temporal_patterns.py`)

- **Linear flows:** candidate intermediaries (FIFO forwarding ratio ≥0.5, pass-through ≥0.5, multi-support count ≥2); chronological DFS with strict timestamp increase, hop window 24h, consecutive amount ratio 0.25–2.0, no repeated nodes, max 6 edges; amount preservation/speed/intermediary count give pattern strength.
- **Circular flows:** simple directed cycles length 3–6; each hop strictly later within 24h; total duration ≤24h; consecutive amount ratios and closing ratio within 0.5–1.5; captures timed round-trips.
- **Aggregation:** collection hub accounts with pass-through ≥0.5, forwarded volume ratio ≥0.5, and individual outgoing transfer FIFO-matched to inflows from ≥3 distinct senders; matched inflow coverage ≥50% of the outflow; emits matched-flow allocation details, sender count, coverage, delay and strength.
- **Split flow:** a single incoming transaction FIFO-matched to outgoing transfers to ≥2 distinct recipients with forwarded ratio ≥0.5 (≤1.1) and recorded first-outflow delay; emits matched allocations and strength.

All pattern records include consistency (max consecutive relative difference, amount range, total, retention, distinct senders/receivers), strength (0–1), roles, limitations and overlap (shared transactions/pattern IDs).

## 5. Account features and roles (`analytics/account_features.py`, `analytics/roles_and_ranking.py`)

Account features: non-self incoming/outgoing counts and totals; self-transfer count/amount; median/mean amounts; unique counterparties; first/last timestamps, active span, tx frequency, average gap; pass-through ratio; FIFO matched forwarded amount/ratio/count, avg/min forward delay; sender-side funded-forward counts/amounts; deviation history; nighttime count/fraction; layering counts; max outgoing in rapid window; sliding-window max distinct senders/receivers (24h); fan-in events; minimum sender age/new-account flag; intermediary support count and `potential_intermediary`. Graph metrics merged: unique in/out neighbors, betweenness, PageRank (fixed), degree centrality.

Roles vocabulary: `source`, `intermediary`, `collection`, `distribution`, `circular`, `destination`, `exposure`. Roles derive from pattern memberships (e.g., linear intermediate = intermediary; aggregation hub = collection; split hub = distribution; circular participants = circular), base intermediary criteria, and retrospective cluster exposure only when no direct pattern role exists. `primary_role` uses priority circular > collection > distribution > intermediary > source > destination > exposure. `exposure` is context, never a direct behavioural claim.

## 6. Known limitations

- Repeated transfers can be legitimate instalments; coordinated amounts can be merchant/shared-bill/payroll collections; takeover bursts can be travel/emergencies; round amounts are common legitimately; circular flows can be refunds/netting; split/aggregation can be treasury disbursement.
- Amount baselines require at least one other sender outgoing transaction; isolated single transfers cannot claim amount deviation.
- FIFO allocation is bounded by window and amounts but does not model actual account balances or intent.
- Thresholds are configurable and calibrated on the organizer synthetic dataset without labels.
