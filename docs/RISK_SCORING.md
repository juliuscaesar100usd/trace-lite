# Risk Scoring & Explainability — Release Candidate 1 (scoring frozen)

> Risk scores indicate potentially suspicious activity and are not proof of fraud, fund tracing or account control. All flagged activity requires human review. No precision, recall or accuracy is claimed.

## 1. Risk levels

| Score | Level |
|---:|---|
| 0–39 | Low |
| 40–69 | Medium |
| 70–100 | High |

Scores are integers produced by half-up rounding, clamped to 0–100, and classified consistently everywhere (`classify_risk_level`).

## 2. Candidate scoring approaches compared (Stage 4/6)

`analytics/risk_scoring.py` implements three methods:

1. **`legacy_additive`** — original Milestone 1 indicators and weights, plain weighted sum (baseline comparison only).
2. **`weighted_additive`** — Release Candidate 1 baseline indicators/weights, plain weighted sum.
3. **`evidence_family`** (selected default) — Release Candidate 1 baseline indicators/weights with diminishing returns within each evidence family.

For a triggered indicator, raw contribution = `weight × severity`. Under `evidence_family`, indicators are grouped by evidence family, sorted by raw contribution descending, and effective contribution = `raw × family_decay^rank` (default decay 0.50). Score = half-up rounded capped sum of effective contributions. Each indicator stores both `raw_weighted_contribution` and effective `contribution` (plus `effective_contribution`, `evidence_family`, `family_rank`, `family_decay_factor`). The sum of effective contributions reconstructs the score exactly up to the 100 cap and final rounding.

### Organizer comparison summary

| Method | Tx High/Med/Low | Account High/Med/Low | Pattern tx elevated | Pattern tx High | Single-burst controls max | Top-3 effective contribution share |
|---|---:|---:|---:|---:|---:|---:|
| legacy_additive | 19 / 60 / 921 | 3 / 30 / 172 | 51.7% | 16.4% | 12 | 99.6% |
| weighted_additive | 55 / 58 / 887 | 19 / 23 / 163 | 90.5% | 47.4% | 10 | 98.8% |
| **evidence_family** | **42 / 66 / 892** | **12 / 30 / 163** | **90.5%** | **36.2%** | **10** | **99.1%** |

Selection basis: plausibility of evidence combinations, strong pattern coverage (legacy under-scores repeated/coordinated/takeover patterns), false-positive resistance (legitimate high-frequency single-burst controls remain Low), robustness (diminishing returns limit correlated forwarding+layering stacking while preserving independent families), and explainability (exact contribution reconstruction, concise reasons, pattern links). Selection was **not** based on maximising high-risk counts.

## 3. Final transaction indicators and weights

| Indicator | Family | Weight | Trigger / severity summary |
|---|---|---:|---|
| `amount_deviation` | sender_behavior | 30 | LOO sender ratio ≥ 3.0× with baseline confidence; severity × confidence (single history 0.55) |
| `nighttime_activity` | context | 6 | Configured night window; severity 1.0; context only |
| `rapid_outgoing` | sender_behavior | 16 | ≥3 outgoing in trailing 60 min; severity 0.45 + 0.2·(count−threshold), cap 1 |
| `new_recipient` | context | 8 | First chronological sender→recipient transfer; severity 0.5 + 0.15·prior_out, cap 1; context only |
| `fast_forwarding` | flow_dynamics | 34 | FIFO-matched forwarding coverage/share ≥50% within 24h with strict earlier inflow; severity max(sender, receiver) × speed |
| `layering_similarity` | flow_dynamics | 26 | Adjacent chronological hop relative amount difference ≤10% within 24h; severity 0.7–1.0 |
| `coordinated_fanin` | network_structure | 12 | ≥3 distinct non-self senders to receiver in trailing 24h; severity 0.5 + 0.25·(distinct−3) |
| `repeated_near_identical` | behavioral_pattern | 32 | Repeated same-pair group ≥4 near-identical amounts within 24h; severity 0.65 + 0.1·extra + round bonus |
| `structuring_round_amounts` | amount_structure | 24 | Repeated group also ≥80% near multiples of 10,000 within 2%; severity = group severity |
| `coordinated_amount_similarity` | behavioral_pattern | 30 | ≥4 distinct senders / ≥4 near-identical amounts to receiver within 24h; severity 0.65 + 0.08·extra senders + 0.04·extra tx + share bonus |
| `account_takeover_burst` | behavioral_pattern | 32 | ≥4 outgoing in ≤30 min, night fraction ≥0.5, new-recipient fraction ≥0.6; severity structural + amount-anomaly boost |
| `linear_flow` | network_structure | 30 | Membership in validated linear temporal flow; severity = pattern strength × role factor (0.95 internal / 0.85 source-destination) |
| `circular_flow` | network_structure | 28 | Membership in timed amount-consistent cycle; severity = strength × 0.95 |
| `aggregation_flow` | network_structure | 24 | Membership in aggregation pattern; hub outflow factor 1.0, inflow factor 0.75 |
| `split_flow` | network_structure | 22 | Membership in split-flow pattern; hub outflow factor 1.0, inflow factor 0.85 |

Largest two weights: 34 + 32 = **66 < 70**; largest single weight 34 < 40 ⇒ no single indicator reaches Medium/High and High requires at least three triggered indicators before family diminishing returns. Removal ablation shows High scores depend materially on forwarding and linear-flow evidence (each −27 / −21 High when removed) rather than new-recipient context alone (−13 High; context weight 8); single-burst legitimate controls remain Low (max 10).

## 4. Final account indicators and weights

| Indicator | Family | Weight | Trigger / severity summary |
|---|---|---:|---|
| `intermediary_behavior` | behavior | 38 | In/out ≥1, FIFO forwarded ratio ≥0.5, pass-through ≥0.5, matched inflow ≥1; severity 0.75·(fwd_ratio·speed) + 0.20·layering + 0.05·fan-in |
| `transaction_risk_exposure` | context | 8 | Related tx score ≥40 or any High; severity **capped at 0.5** ⇒ max **4 points**; retrospective cluster exposure only, no neighbour-risk propagation to Medium/High |
| `amount_deviation_history` | behavior | 12 | ≥1 outgoing outlier with LOO confidence among ≥2 outgoing; 0.5·fraction + 0.5·deviation severity |
| `rapid_activity_burst` | behavior | 10 | Max outgoing in window ≥ configured threshold; severity 0.25·(max − threshold + 1), cap 1 (anchored to config) |
| `counterparty_funneling` | network | 14 | ≥3 distinct senders in trailing 24h; severity 0.5 + 0.25·(fan-in − 3), cap 1 |
| `network_intermediary_position` | network | 16 | In/out neighbors ≥1 and betweenness >0; severity min(1, log10(1 + 500·betweenness)) |
| `new_account_context` | context | 3 | Sender age <30d; context only |
| `repeated_transfer_activity` | behavior | 30 | ≥1 repeated same-pair cluster; max severity + 0.05·(clusters−1) |
| `structuring_round_activity` | amount_structure | 16 | ≥1 round-amount repeated cluster; same severity logic |
| `coordinated_amount_collection` | pattern | 30 | Receiver collection pattern ≥4 distinct senders; pattern severity |
| `account_takeover_burst` | pattern | 30 | Sender takeover-like burst pattern; pattern severity |
| `aggregation_hub_behavior` | pattern | 26 | Account is collection hub of aggregation pattern; pattern strength |
| `split_flow_behavior` | pattern | 22 | Account is distribution hub of split-flow pattern; pattern strength |
| `circular_flow_participation` | pattern | 24 | Account participates in circular pattern; pattern strength |
| `linear_flow_participation` | pattern | 20 | Account is internal intermediary of linear flow pattern; pattern strength |

Largest two account weights: 38 + 30 = **68 < 70**; single max 38 < 40.

## 5. Account roles

Account roles are derived from patterns + base intermediary criteria + retrospective exposure: `source` (flow origin/net sender), `intermediary` (internal flow node/potential intermediary), `collection` (aggregation hub / coordinated amount collector), `distribution` (split-flow hub), `circular` (cycle participant), `destination` (flow recipient/net receiver), `exposure` (only retrospective cluster exposure context). `primary_role` priority: circular > collection > distribution > intermediary > source > destination > exposure. Roles and `role_evidence` are visible in UI and exports; exposure never substitutes for direct behavioural evidence.

## 6. Explanations (Stage 5)

Every transaction and account has `reasons` (1–3 strings), joined `explanation`, `additional_triggered_features` (triggered indicators beyond top 3), and per-indicator structured records containing:

`feature`, `label`, `triggered`, `trigger`, `severity`, `weight`, `raw_weighted_contribution`, `contribution` (effective), `effective_contribution`, `evidence_family`, `family_rank`, `family_decay_factor`, `related_ids`, `pattern_ids`, `evidence`, `explanation`.

Templates distinguish sender-side baseline/burst evidence, receiver-side forwarding/fan-in evidence, network pattern membership, behavioural pattern evidence and retrospective cluster exposure. Pattern-linked reasons include pattern ID, strength, overlap disclosure and limitations. Wording is cautious (“possible”, “consistent with”, “not proof of fund provenance/illicit intent”) and avoids definitive fraud/tracing/guilt claims; forbidden accusatory phrases are tested absent. Reasons are sorted by effective contribution so the displayed top 3 reflect the final scoring formula.


## 7. Milestone 2B invariance note

Milestone 2B does **not** change default scoring weights, thresholds, evidence-family decay, risk levels, canonical scores or patterns. It adds evidence packets, AI drafting (validated/read-only), review workflow, reports and optional communities around the existing `AnalysisResult`. Canonical organizer results remain 42 High / 66 Medium / 892 Low transactions, 12 High / 30 Medium / 163 Low accounts, 31 patterns and official `results.csv` SHA-256 `3ed35b6895d7afcef27b5d86de6e6d1ebb2a57645b8041e8f499f6b99dcbfe66`.
