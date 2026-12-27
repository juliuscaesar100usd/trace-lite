# Risk Scoring & Explainability — TRACE Lite Milestone 1

> Risk scores indicate potentially suspicious activity and are not proof of fraud. All flagged activity requires human review. No precision, recall or accuracy is claimed: hidden ground-truth labels were not provided and the bundled sample dataset is synthetic and unlabelled.

## 1. Score contract

- Integer scores **0–100**, computed deterministically with half-up rounding and clamped to `[0, 100]`.
- Exact risk levels:

| Score | Risk level |
|---|---|
| 0–39 | **Low** |
| 40–69 | **Medium** |
| 70–100 | **High** |

- Implemented in `analytics/risk_scoring.py`: `classify_risk_level`, `score_from_indicators`, `calculate_transaction_risk`, `calculate_account_risk`, `score_transactions`, `score_accounts`.
- The dashboard displays and `results.csv` exports the exact same integer `risk_score` from the canonical `AnalysisResult`. No separate logic exists anywhere else.

## 2. Transaction risk scoring

```
risk_score = round_half_up( min(100, Σ_triggered weight_i × severity_i ) )
```

Weights (`core/constants.py`, `TRANSACTION_WEIGHTS`, sum 142):

| Indicator | Weight | Trigger / severity summary |
|---|---:|---|
| `fast_forwarding` | **34** | Sender-side or receiver-side forwarding ≥50% in 24 h window; `max(severity)` × speed factor |
| `amount_deviation` | **30** | Ratio vs sender median ≥3×; `min(1, 0.30+(ratio-3)/8)` |
| `layering_similarity` (original) | **26** | Adjacent-hop amount difference ≤10% in 24 h; `1 − 0.3·(diff/threshold)` (0.7–1.0) |
| `rapid_outgoing` | **18** | ≥3 sender outgoing transfers in trailing 60 min; `min(1, 0.45+0.2·(count-3))` |
| `new_recipient` | **14** | Recipient absent from sender's earlier transfers; `min(1, 0.5+0.15·prior_out)` |
| `coordinated_fanin` (original) | **14** | ≥3 distinct senders into receiver within 24 h; `min(1, 0.5+0.25·(senders-3))` |
| `nighttime_activity` | **6** | Hour inside configured night window (00:00–06:00 default); severity 1.0, supporting only |

### Built-in combination safeguard
The two largest transaction weights are `34 + 30 = 64 < 70`. Therefore **no transaction can reach High unless at least three independent indicators are triggered**. The largest single weight is 34, so no single indicator can even reach Medium. A transaction scoring 70+ always has multiple meaningful, independently computed evidence types supporting review.

### Anti-double-counting design
- Fast forwarding takes `max(sender_side, receiver_side)` rather than summing both views of the same pass-through event.
- Layering similarity is separate from forwarding: it checks near-identical amount preservation rather than forwarded value share; weights are bounded and the combination rule above prevents two correlated indicators from reaching High alone (34+26=60 < 70).
- Nighttime is capped at 6 points; account age is capped at 4 points on the account side and never used as a transaction trigger.
- Channel and city are not used as risk indicators at all (no geographic or channel discrimination).

## 3. Account risk scoring

Account risk is **not** a copy of the maximum transaction risk; it uses separate account-level indicators computed from account behaviour, graph position, and an explicit aggregate of related transaction risk.

```
account_risk_score = round_half_up( min(100, Σ_triggered account_weight_j × severity_j ) )
```

Weights (`ACCOUNT_WEIGHTS`, sum 122):

| Indicator | Weight | Trigger / severity summary |
|---|---:|---|
| `intermediary_behavior` | **44** | Incoming & outgoing ≥1, forwarded incoming ≥1, forwarded volume ratio ≥0.5, pass-through ratio ≥0.5; severity = `min(1, 0.75·(fwd_ratio·speed) + 0.20·min(1, layering_events/2) + 0.05·min(1,(fan_in−1)/3))` |
| `transaction_risk_exposure` | **20** | Max related transaction risk ≥40 or any High related tx; severity = `0.6·(max_tx/100) + 0.4·(mean_top3_tx/100)` (aggregation, not max only) |
| `network_intermediary_position` | **16** | Both in/out unique neighbors and betweenness >0; severity = `min(1, log10(1 + 500·betweenness))` (absolute log scale, avoids one hub suppressing all others) |
| `amount_deviation_history` | **14** | ≥1 high-deviation outgoing transfer and outgoing ≥2; severity = `0.5·outgoing_fraction + 0.5·max_deviation_severity` |
| `rapid_activity_burst` | **12** | Max outgoing in window ≥3; severity = `min(1, 0.25·(max_out−2))` |
| `counterparty_funneling` | **12** | Sliding 24 h max distinct senders ≥3; severity = `min(1, 0.5+0.25·(fan_in−3))` |
| `new_account_context` | **4** | Account sender age <30 days; severity 1.0; **context only** |
| `layering_event_count` | — | Evidence component inside `intermediary_behavior` (no separate double-count) |

### Built-in combination safeguard (accounts)
Largest two weights: `44 + 20 = 64 < 70`. Reaching High requires **at least three triggered account indicators**; a single indicator can reach at most 44 (Medium), never High. New account age alone contributes at most 4 points.

### Ability to rank accounts
- Low-risk accounts: no indicators triggered → score 0 (e.g., “no account-level anomaly indicators were triggered” reason).
- Medium: one strong indicator (e.g., 40–69) or several weak-to-moderate indicators.
- High: e.g., an intermediary with strong forwarding + high related transaction exposure + network connector position + new-account context (sample example ACC-100246: 82 High).

## 4. Deterministic explainability

Implemented in `analytics/explanations.py`.

```
Computed features -> structured indicators (feature, triggered, severity, weight, contribution, evidence)
                  -> deterministic template per indicator using evidence values
                  -> top 1–3 triggered indicators sorted by contribution desc, severity desc, fixed feature order
                  -> reasons (1–3 strings) + explanation (joined)
```

- **Every transaction** gets 1–3 reasons (`reasons` list, `explanation` joined). If no indicator is triggered, the single reason states that the amount is consistent with baseline and no forwarding/burst/layering/fan-in was observed (including median values where available).
- **Every account** gets 1–3 reasons. No indicator → baseline reason states incoming/outgoing counts, counterparties, received/sent amounts. Triggered → top 3 indicator reasons with real numbers (forwarded %, fastest delay, layering events, fan-in, betweenness, related risk counts, age caveat).
- Explanations contain actual computed numbers (amounts, ratios, delays, percentages, counts, transaction IDs) and use cautious language: “possible intermediary behavior”, “potentially suspicious”, “requires review”, “supporting indicator only”. Forbidden/accusatory phrases are tested absent (`confirmed fraud`, `criminal account`, `guilty customer`).
- No DeepSeek or generative model is used in Milestone 1; explanations are fully deterministic and testable. UI shows the top reasons, indicator contribution table, and raw evidence JSON.

## 5. Calibration process and reasoning (no labels)

Because hidden labels were unavailable, calibration used analytical review of the sample data and score distribution rather than an invented accuracy metric:

1. **Initial scoring run:** high-risk transactions were concentrated on chain source transfers; intermediary-account scores topped out at 68 (Medium). Inspection showed concrete causes: first-time sender new-recipient severity was too low for mules (their first outgoing transfer is trivially to a new recipient), layering severity at threshold was low, network centrality relative to the single largest hub in the dataset suppressed real connector positions, forwarded volume for multi-inflow hubs could be double-counted across overlapping inflows, and account weights made High unreachable for strong intermediaries.
2. **Analytical fixes:** raised the first-time new-recipient floor from 0.2 to 0.5 (while keeping established-sender severity stronger), adjusted layering severity curve to 0.7–1.0, capped `forwarded_matched_amount` by actual `total_sent` (fixing double counting), switched network position to absolute log-scaled betweenness, adjusted account weights to 44/20/16/14/12/12/4 while preserving the `top-2 < 70` rule, and required sender-side fast-forwarding to satisfy both inflow coverage and substantial forwarded share.
3. **Post-tuning distribution on the bundled sample (default config):**
   - Transactions: **10 High (1.0%)**, **52 Medium (5.2%)**, **938 Low (93.8%)**; mean score 17.0; max 98.
   - Accounts: **4 High**, **26 Medium**, **238 Low**.
   - High-risk transactions are reviewed manually below; all involve 3–5 triggered indicators.
4. **Representative manual review:**
   - `TXN000556` (High 98): 621,300 KZT night transfer, 19.7× sender median, receiver forwarded 95% in 36 min, 5.4% amount layering match. Five indicators triggered; clear pass-through evidence.
   - `TXN000526` (High 80): sender-side recent-inflow forwarding + amount deviation + layering + new recipient; day-time, showing the score does not depend on nighttime.
   - `TXN000673` (Medium 69): 4 indicators (night, new recipient, forwarding, layering) just below high threshold; listed for review rather than overstated as high.
   - High-risk account `ACC-100246` (82 High): 4 incoming / 3 outgoing, 93% forwarded, fastest 37 min, 4 distinct senders within 24 h, layering matches, connector position, 10 days old. Account has all expected collector/intermediary evidence.
   - Fan-in hubs ACC-100668 and ACC-100246 score High; single-chain intermediaries range Medium–High depending on number of supporting indicators (e.g., 70 High for strong 2-hop case; 51–67 Medium where exposure/centrality weaker). This is intentionally evidence-proportional rather than forcing a fixed high-risk share.
5. **False-positive review:** Ordinary large business payments have matched baselines/repeat recipients and do not score High; new ordinary accounts receive only 4 context points; a nighttime transfer alone scores below 40; new recipients are extremely common (975/1000) and carry only 14 max weight with chronologically computed severity. Medium scores include some ordinary accounts affected by chain-related risk exposure (e.g., chain sources/fan-in participants), which is appropriate investigation prioritisation, not an accusation.
6. **No forced percentage thresholds:** Classification depends only on documented fixed weights/severities; no quantile or target-rate forcing is used. The distribution above is an observed outcome on the synthetic sample, not an optimization target or accuracy claim.

## 6. Determinism, consistency and re-calibration

- Scores depend only on normalized transaction values and `AnalysisConfig`; identical inputs produce identical output (tested). No random seed is needed for scoring; Plotly layout uses fixed seed 42 for display only.
- Changing analysis settings in the sidebar (night window, rapid window, fast-forward window, layering difference, amount deviation threshold) deterministically reruns the canonical pipeline; Export page and sidebar clearly indicate whether root `results.csv` still matches the current canonical analysis and regenerate on demand.
- If the organizer CSV becomes available, rerun `scripts/profile_dataset.py` and `scripts/run_pipeline.py --input <organizer.csv>`; review score distribution and representative cases before submission, updating `AnalysisConfig`/weights only with documented reasoning.
