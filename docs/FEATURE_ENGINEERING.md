# Feature Engineering — TRACE Lite Milestone 1

All features are deterministic, computed from the uploaded transaction dataset and `AnalysisConfig` only. Features are evaluated on synthetic sample data first (see `DATA_ANALYSIS.md`) before scoring design. No hidden labels are used or fabricated. All window intervals are inclusive of their endpoints unless noted; time arithmetic uses naive dataset timestamps as normalized.

## 1. Transaction-level features

Implemented in `analytics/transaction_features.py`. `t` = transaction timestamp, `A` = amount, `S` = sender, `R` = receiver.

### 1.1 Amount deviation from sender baseline (`amount_deviation_ratio`)

- `sender_outgoing_count(S)` = number of outgoing transactions by `S` in the dataset.
- `sender_median_outgoing_amount(S)` = median outgoing amount of `S` (robust baseline).
- `amount_deviation_ratio = A / sender_median_outgoing_amount(S)` when `sender_outgoing_count(S) >= 2` and median > 0; otherwise `1.0` (no baseline, no deviation claimed).

Why median: robust to a single large transfer inflating the mean. A transaction from a sender with only one outgoing transfer is never claimed to deviate from that sender's baseline.

Indicator severity:
```
triggered  iff ratio >= amount_deviation_min_ratio (default 3.0)
severity   = min(1.0, 0.30 + (ratio - threshold) / 8.0)
```
Examples: ratio 3 → 0.30; ratio 5 → 0.55; ratio ~8.6 → 1.0.

### 1.2 Nighttime transaction (`is_nighttime`)

- `is_nighttime = night_start_hour <= hour(t) < night_end_hour` (default 00:00–06:00; supports wrap-around windows).
- Supporting indicator only: severity 1.0, weight 6 (max 6 points out of 100). Nighttime alone can never produce Medium or High.

### 1.3 Rapid outgoing activity (`rapid_outgoing_count_window`, `rapid_outgoing_amount_window`)

For each sender, sorted chronologically, for every outgoing transaction at `t`:
- Count and sum sender outgoing transfers with timestamp in `[t - rapid_window, t]` (default 60 minutes), including all transactions at the same timestamp.
- Trigger if `count >= rapid_min_transactions` (default 3).
- Severity: `min(1.0, 0.45 + 0.20 * (count - rapid_min_transactions))` (count 3 → 0.45, 4 → 0.65, 5 → 0.85, ≥6 → 1.0).

### 1.4 New recipient (`is_new_recipient`)

Computed **chronologically** per sender sorted by `(timestamp, transaction_id)`:
- For transaction `k` of sender `S`, let `prior_count` be the number of earlier outgoing transactions from `S` to `R`.
- `is_new_recipient = (prior_count == 0)` — future transfers are never used.
- Tracked evidence: `new_recipient_prior_count`, `sender_prior_outgoing_count` (number of earlier outgoing transactions by sender), `hours_since_last_to_recipient` (NaN when new).

Severity reflects how informative the new recipient is:
```
severity = min(1.0, 0.50 + 0.15 * sender_prior_outgoing_count)   if is_new_recipient
         = 0.0                                                     otherwise
```
A first-ever sender transfer is weak evidence (0.50); an established sender (≥4 earlier outgoing transfers) sending to a new recipient is strong (1.0).

### 1.5 Fast forwarding of funds (`fast_forward_severity`, `is_fast_forward`)

Window default 24 h (`fast_forward_window_hours`), minimum share default 0.5 (`fast_forward_min_ratio`). Two complementary views are computed and combined with `max()` so the same event is never summed twice:

**Sender side (this outgoing transfer was funded and forwarded shortly after receipt):**
- `recent_inflow_total` = sum of `S`'s incoming transfers with timestamp in `[t - W, t]`.
- `coverage = min(1, recent_inflow_total / A)` — how much of this outgoing transfer is covered by recent inflows.
- `forward_share = min(1, A / recent_inflow_total)` — how much of recent inflows this transfer represents.
- `gap_minutes = t - latest recent inflow timestamp`.
- Trigger only if both `coverage >= 0.5` and `forward_share >= 0.5` (prevents a small payment after a large salary receipt from being mislabelled forwarding).
- `sender_fast_forward_severity = min(coverage, forward_share) * speed_factor(gap)`.

**Receiver side (this incoming transfer was forwarded shortly afterward):**
- `receiver_forwarded_amount` = sum of `R`'s outgoing transfers in `[t, t + W]`.
- `receiver_forwarded_ratio = min(1, receiver_forwarded_amount / A)`.
- `receiver_forward_first_delay_minutes = first outgoing timestamp - t` (≥0).
- Trigger if `receiver_forwarded_ratio >= 0.5`.
- `receiver_fast_forward_severity = receiver_forwarded_ratio * speed_factor(delay)`.

Speed factor: ≤30 min → 1.0; ≤120 min → 0.85; ≤360 min → 0.7; ≤window → 0.5; otherwise 0.4. `fast_forward_severity = max(sender_side, receiver_side)`, direction recorded (`sender_forwarded_recent_inflow`, `receiver_forwarded_within_window`, `both`, or empty).

### 1.6 ORIGINAL FEATURE #1 — Layering amount similarity (`layering_similarity_severity`, `is_layering_match`)

**Definition.** For a transfer of amount `A` at time `t`, look at adjacent-hop transfers within `layering_window_hours` (default 24 h):
- Forward: receiver `R`'s outgoing transfers with timestamp in `[t, t + W]`.
- Backward: sender `S`'s incoming transfers with timestamp in `[t - W, t]`.

For each candidate adjacent-hop amount `B`, compute symmetric relative difference:
```
rel_diff(A, B) = |A - B| / max(A, B)
```
Take the minimum `rel_diff` across candidates (`NaN` if none). Trigger when `min_diff <= layering_max_relative_diff` (default 0.10 = 10%). Severity:
```
severity = 1.0 - 0.3 * (min_diff / max_diff_threshold)   -> range 0.7 .. 1.0
```
Store matched transaction ID, direction, forward/backward differences. `is_layering_match = severity > 0`.

**Why it is original and dataset-justified.** This is not a rename of fast forwarding. Fast forwarding measures *how much* value moves onward (sum forwarded / incoming amount, including split payments); layering similarity measures *whether the amount itself is preserved nearly unchanged* across adjacent hops. In the actual polled/sample dataset, the pass-through chains explicitly preserve 91–96% of value at each hop, so 48 transactions trigger this feature with 5–10% amount differences while many fast-forward events do not match the layering criterion and vice-versa. It identifies the classic “layering” step of money-mule chains where funds are moved onward with minimal skimming. It does not flag ordinary activity: 48 of 1,000 sample transactions trigger, and random amount pairs rarely fall within 10% in the window.

**Example from the sample:** `TXN000778` (sender `ACC-100795` → receiver `ACC-100519`, 18,300 KZT) matches `TXN000751` on the backward hop with only 0.54% relative difference (severity 0.984; risk score 56). In chain CHAIN-001, `TXN000556` (621,300 KZT) differs from downstream `TXN000558` (587,800 KZT) by 5.4%.

### 1.7 ORIGINAL FEATURE #2 — Coordinated fan-in (`coordinated_fanin_severity`, `is_coordinated_fanin`)

**Definition.** For each incoming transfer to receiver `R` at time `t`, examine all incoming transfers to `R` in `[t - F, t]` (`F = 24 h`):
- `receiver_distinct_senders_window` = number of distinct sender accounts in that window.
- `receiver_window_inflow_total` = sum of incoming amounts in that window.
- Trigger when distinct senders `>= fan_in_min_distinct_senders` (default 3).
- Severity: `min(1.0, 0.5 + 0.25 * (distinct_senders - 3))` → 3 senders 0.5, 4 → 0.75, ≥5 → 1.0.

**Why it is original and dataset-justified.** It captures **collection / smurfing hubs**: several otherwise unrelated senders transferring into one receiver inside a short window, which is distinct from the standard sender-side rapid-outgoing burst and from sending-side new recipients. In the sample it triggers on 86 transactions (the fan-in hubs and their surrounding window), and account-level `counterparty_funneling` derives from the sliding-window maximum distinct-sender count. Ordinary activity rarely has 3+ distinct senders into one account within 24 h in the sample, so the feature does not flag almost every transaction.

**Example from the sample:** `TXN000862` into `ACC-100246` (47,800 KZT) falls in a 24 h window with 4 distinct senders and 201,800 KZT total inflow (severity 0.75, risk score 57); that account is a fan-in/fan-out collector (risk 82 High).

## 2. Account-level features

Implemented in `analytics/account_features.py`. Every account appearing in either `sender_account` or `receiver_account` gets a row; accounts appearing only on one side are explicitly handled (missing side statistics are NaN or zero).

| Feature | Definition |
|---|---|
| `incoming_count`, `outgoing_count` | Count of transactions received / sent |
| `total_received`, `total_sent` | Sum of received / sent amounts |
| `median/mean_incoming_amount`, `median/mean_outgoing_amount` | Robust/mean statistics (NaN if side absent) |
| `unique_incoming_counterparties`, `unique_outgoing_counterparties`, `unique_counterparties` | Distinct counterparty counts (union excludes self) |
| `first_tx_timestamp`, `last_tx_timestamp`, `active_span_days` | Chronological activity span |
| `tx_frequency_per_day` | `tx_count / max(active_span_days, 1.0)` |
| `avg_time_between_transactions_minutes` | Mean gap between sorted timestamps (NaN if <2 tx) |
| `pass_through_ratio` | `min(total_sent, total_received) / total_received` if received > 0 else 0 |
| `incoming_outgoing_ratio` | `total_received / total_sent` if sent > 0 else NaN |
| `forwarded_incoming_count` | Incoming tx where receiver-side fast-forward severity > 0 |
| `forwarded_matched_amount` | Sum over forwarded incoming tx of `min(amount, receiver_forwarded_amount)`, capped by actual `total_sent` (prevents overlapping-inflow double counting) |
| `forwarded_volume_ratio` | `min(1, forwarded_matched_amount / total_received)` if received > 0 else 0 |
| `rapid_outgoing_count`, `rapid_outgoing_amount` | Outgoing tx where sender-side fast-forward severity > 0 |
| `rapid_transfer_count` | Account-related tx with any fast-forward severity > 0 |
| `avg_forward_delay_minutes`, `min_forward_delay_minutes` | Mean/min first-forward delay over forwarded incoming transfers (NaN if none) |
| `high_deviation_outgoing_count`, `max_amount_deviation_ratio`, `amount_deviation_outgoing_fraction` | Outgoing amount outliers (`ratio >= threshold` and sender_outgoing_count ≥ 2) |
| `nighttime_tx_count`, `nighttime_fraction` | Nighttime activity volume/share |
| `layering_event_count`, `layering_outgoing_count`, `layering_incoming_count` | Layering-match transactions involving the account |
| `max_outgoing_1h` | Max trailing-window outgoing count observed among account's transfers |
| `fan_in_24h_max`, `fan_out_24h_max` | Sliding-window maximum distinct senders received / distinct receivers sent within 24 h |
| `fan_in_events` | Incoming tx flagged coordinated fan-in |
| `sender_age_days_min`, `is_new_account` | Minimum known sender age; new if `< 30` days (context only, never sufficient alone) |
| `intermediary_support_count`, `potential_intermediary` | Multiple-condition intermediary candidate flag (see `GRAPH_ANALYSIS.md`) |

Graph metrics merged before account scoring: `unique_in_neighbors`, `unique_out_neighbors` (simple directed graph), `betweenness_centrality` (normalized, unweighted simple directed graph), `pagerank` (simple directed graph weighted by summed pair amount), `degree_centrality`.

## 3. Chronology, leakage and edge-case guarantees

- **New recipient** is strictly chronological per sender; rows may be in any order in the uploaded CSV (the pipeline sorts internally by `timestamp, transaction_id` and maps features back to original accepted order). Tests verify shuffled-row invariance.
- **Rapid outgoing** and **fast forwarding / layering / fan-in** use only timestamp windows around the transaction; they may include same-timestamp transfers, which are legitimate simultaneous activity.
- **Sender median baseline** is a retrospective dataset-level robust baseline (not a label; no ground truth involved). A sender with only one transfer gets ratio 1.0.
- One-sided accounts (sender-only / receiver-only), missing account age, zero received amounts, empty groups and duplicate timestamps are handled explicitly and tested.
- Zero/negative amounts never reach feature computation (rejected during validation).
- All formulas are deterministic arithmetic; no sampling, no randomness, no model training, no leakage from hidden labels.

## 4. Evidence schema

Each indicator record is:
```json
{
  "feature": "amount_deviation",
  "label": "Amount deviation from sender baseline",
  "triggered": true,
  "severity": 0.85,
  "weight": 30,
  "contribution": 25.5,
  "evidence": {"transaction_amount": 621300.0, "sender_median_outgoing_amount": 31500.0, "sender_outgoing_count": 2, "deviation_ratio": 19.7, "threshold_ratio": 3.0},
  "explanation": "..."
}
```
Explanations use these actual values; see `RISK_SCORING.md`.
