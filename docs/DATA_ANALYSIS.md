# Dataset Analysis — TRACE Lite Release Candidate 1

## 0. Important provenance note

> **This profile describes the provided dataset transactions.csv (1,000 rows, documented schema). Organizer ground-truth fraud labels are withheld from participants; observations are analytical hypotheses only and are not accuracy claims.** No precision, recall or accuracy metric is claimed because organizer ground-truth fraud labels are withheld from participants.

## 1. Schema, volume and data quality

- Rows: **1000** (accepted: 1000, rejected: 0)
- Raw columns: `transaction_id, timestamp, sender_account, receiver_account, amount, channel, city, sender_account_age_days`
- Unique sender accounts: **181**; unique receiver accounts: **189**; unique accounts overall: **205**
- Total transaction volume: **52,570,190 KZT** across 1000 transactions
- Missing values per column: `{'transaction_id': 0, 'timestamp': 0, 'sender_account': 0, 'receiver_account': 0, 'amount': 0, 'channel': 0, 'city': 0, 'sender_account_age_days': 0}`
- Duplicate transaction IDs: **0**
- Unexpected channels: `none`; validation warnings: `none`
- Normalized data types: `timestamp` datetime64[ns] (timezone-naive), `amount` float64, `sender_account_age_days` float64; identifiers, `channel` and `city` are strings; `transaction_id` is preserved verbatim.
- Timezone handling: Naive timestamps were kept as dataset wall-clock time (no timezone conversion was applied).

### Amount distribution (KZT)

| Statistic | Value |
|---|---:|
| Minimum | 1,000 |
| 25th percentile | 5,305 |
| Median | 10,000 |
| Mean | 52,570 |
| 75th percentile | 22,500 |
| 90th percentile | 99,810 |
| 95th percentile | 309,030 |
| 99th percentile | 679,535 |
| Maximum | 4,200,000 |

## 2. Temporal, channel and geographic profile

- Nighttime window configured: **00:00–06:00**; share of transactions in window: **3.7%**
- Peak activity hour: **10:00** (108 transactions); hourly counts: 00:12, 01:3, 02:2, 03:13, 04:2, 05:5, 06:11, 07:16, 08:30, 09:43, 10:108, 11:65, 12:64, 13:69, 14:72, 15:62, 16:59, 17:74, 18:68, 19:74, 20:53, 21:54, 22:29, 23:12
- Channel distribution: **atm** 65, **card** 268, **mobile** 504, **web** 163 (expected: mobile, atm, card, web)
- City distribution: **Актобе** 308, **Астана** 239, **Алматы** 177, **Караганда** 92, **Атырау** 69, **Шымкент** 65, **Уральск** 50

## 3. Account profile

- Accounts appearing only as sender: **16**; only as receiver: **24**; on both sides: **165**
- Sender account age (days): min 1.0, median 1070.0, mean 1110.61, p95 2323.0, max 2877.0; rows with sender age under 30 days: **60**
- Transactions per account: median 9.0, mean 9.76, max 36; top 10% of accounts account for **25.6%** of account-transaction links
- Top senders by transaction count: ACC0204 (18 tx, 4,329,290 KZT); ACC0184 (18 tx, 164,110 KZT); ACC0056 (16 tx, 4,613,000 KZT); ACC0033 (16 tx, 4,460,000 KZT); ACC0094 (16 tx, 4,365,000 KZT)
- Top receivers by transaction count: ACC0109 (36 tx, 4,582,050 KZT); ACC0006 (35 tx, 409,620 KZT); ACC0145 (31 tx, 1,017,260 KZT); ACC0021 (30 tx, 397,840 KZT); ACC0225 (30 tx, 355,800 KZT)
- Aggregate outgoing volume across accounts: 52,570,190 KZT; aggregate incoming volume: 52,570,190 KZT (both equal the dataset transaction volume); accounts with both incoming and outgoing activity: **165**

## 4. Initial graph structure

- Directed multi-graph: **205 nodes**, **1000 edges** (one edge per transaction; parallel transfers preserved)
- Density 0.01913; weakly connected components **1**; strongly connected components **100**; largest weak component **205** nodes; isolated nodes **0**
- Highest betweenness centrality: ACC0184 (0.0763); ACC0027 (0.0590); ACC0217 (0.0573); ACC0220 (0.0570); ACC0013 (0.0532)

## 5. Behavioral patterns found and candidate intermediaries

Triggered transaction indicator counts (before scoring; one transaction can trigger several indicators):

- `new_recipient`: **800** transactions
- `fast_forwarding`: **131** transactions
- `coordinated_fanin`: **114** transactions
- `amount_deviation`: **72** transactions
- `rapid_outgoing`: **54** transactions
- `layering_similarity`: **51** transactions
- `linear_flow`: **44** transactions
- `nighttime_activity`: **37** transactions
- `aggregation_flow`: **19** transactions
- `repeated_near_identical`: **16** transactions
- `structuring_round_amounts`: **16** transactions
- `account_takeover_burst`: **15** transactions
- `coordinated_amount_similarity`: **13** transactions
- `split_flow`: **13** transactions
- `circular_flow`: **7** transactions

Candidate intermediary accounts identified by multiple supporting account conditions: **29**
Evidence-backed linear intermediary chains detected: **15** (covering 44 unique transactions); chain length distribution (edges): `{'2': 6, '3': 4, '4': 3, '5': 2}`

Unified temporal/behavioral patterns detected (ranked separately from linear chains): **31** — `aggregation`: 2, `circular`: 2, `coordinated_amount`: 2, `linear`: 15, `repeated_transfer`: 3, `split`: 4, `takeover_burst`: 3

| Account | Risk | Received | Forwarded ratio | Fastest delay | Layering events | Fan-in max | Age (d) |
|---|---:|---:|---:|---:|---:|---:|---:|
| ACC0005 | 87 High | 215,300 | 0.97 | 77.83 min | 3 | 1 | 2340.0 |
| ACC0018 | 85 High | 226,400 | 0.93 | 70.18 min | 2 | 1 | 1005.0 |
| ACC0223 | 85 High | 900,000 | 0.97 | 10.47 min | 3 | 1 | 26.0 |
| ACC0144 | 77 High | 316,500 | 0.81 | 52.22 min | 2 | 2 | 246.0 |
| ACC0148 | 72 High | 476,000 | 0.98 | 21.73 min | 2 | 1 | 19.0 |
| ACC0141 | 71 High | 683,000 | 0.95 | 16.08 min | 2 | 1 | 10.0 |
| ACC0193 | 71 High | 463,000 | 0.96 | 17.17 min | 2 | 1 | 8.0 |
| ACC0200 | 71 High | 763,000 | 0.96 | 23.23 min | 2 | 1 | 21.0 |

## 6. Original features selected from the data

Two dataset-justified original features were implemented (both distinct from the standard amount-deviation, nighttime, burst, new-recipient and fast-forwarding indicators):

1. **Layering amount similarity (`layering_similarity`)** — checks whether the amount passed onward on an adjacent hop within 24 h is nearly identical to the incoming/outgoing transfer (relative difference ≤ 10%). It occurs on **51** transactions in this dataset and directly matches pass-through hops where each hop retains most of the previous amount. Distinct from fast forwarding, which measures the *share* of funds moved regardless of amount preservation.
   - Example: `T000483` (ACC0087 → ACC0058, 5,000 KZT) matches `T000473` on the backward hop with relative amount difference 0.0% (risk score 100).
2. **Coordinated fan-in (`coordinated_fanin`)** — counts distinct senders transferring into the same receiver within a rolling 24 h window; ≥3 distinct senders triggers a fan-in pattern. It occurs on **114** transactions and captures collection hubs that aggregate small inflows from several accounts before forwarding. Distinct from sender-side rapid outgoing bursts.
   - Example: `T000483` into `ACC0058` (5,000 KZT) sits in a 24 h window with 9 distinct senders and 45,000 KZT total inflow (risk score 100).

## 7. Detected pattern types and limitations

Milestone 2A separates behavioral patterns from temporal network patterns and ranks all pattern records by final evidence strength and canonical risk scores. Every pattern carries accounts, transaction IDs, directed relations, timestamps, amounts, duration, consistency, strength, roles, explanation, limitations and overlap disclosure. Representative ranked patterns:

- **#1 PAT-LIN-010** (`linear`, strength 0.94, pattern risk 96/100): 3 transaction(s), 4 account(s). *Limitation:* Temporal/amount sequence evidence only; matching does not prove fund provenance or account control.
- **#2 PAT-CIR-002** (`circular`, strength 0.94, pattern risk 96/100): 4 transaction(s), 4 account(s). *Limitation:* Round-trip timing and amount consistency is consistent with circular movement but can also arise from refunds, netting or settlement; not proof of layering.
- **#3 PAT-SPL-004** (`split`, strength 0.99, pattern risk 95/100): 4 transaction(s), 5 account(s). *Limitation:* Split-flow links one or more matched inflows to multiple outflows as an allocation hypothesis; legitimate treasury or payroll disbursement can produce similar shapes.
- **#4 PAT-CIR-001** (`circular`, strength 0.90, pattern risk 93/100): 3 transaction(s), 3 account(s). *Limitation:* Round-trip timing and amount consistency is consistent with circular movement but can also arise from refunds, netting or settlement; not proof of layering.
- **#5 PAT-LIN-001** (`linear`, strength 0.82, pattern risk 90/100): 2 transaction(s), 3 account(s). *Limitation:* Temporal/amount sequence evidence only; matching does not prove fund provenance or account control.
- **#6 PAT-LIN-007** (`linear`, strength 0.90, pattern risk 89/100): 4 transaction(s), 5 account(s). *Limitation:* Temporal/amount sequence evidence only; matching does not prove fund provenance or account control.
- **#7 PAT-CAM-001** (`coordinated_amount`, strength 1.00, pattern risk 88/100): 9 transaction(s), 10 account(s). *Limitation:* Similar amounts from multiple senders can reflect merchant collections, shared bills or payroll; not proof of smurfing.
- **#8 PAT-LIN-009** (`linear`, strength 0.88, pattern risk 88/100): 5 transaction(s), 6 account(s). *Limitation:* Temporal/amount sequence evidence only; matching does not prove fund provenance or account control.
- **#9 PAT-LIN-005** (`linear`, strength 0.86, pattern risk 87/100): 5 transaction(s), 6 account(s). *Limitation:* Temporal/amount sequence evidence only; matching does not prove fund provenance or account control.
- **#10 PAT-LIN-002** (`linear`, strength 0.86, pattern risk 87/100): 4 transaction(s), 5 account(s). *Limitation:* Temporal/amount sequence evidence only; matching does not prove fund provenance or account control.
- **#11 PAT-LIN-003** (`linear`, strength 0.85, pattern risk 87/100): 2 transaction(s), 3 account(s). *Limitation:* Temporal/amount sequence evidence only; matching does not prove fund provenance or account control.
- **#12 PAT-LIN-014** (`linear`, strength 0.75, pattern risk 86/100): 3 transaction(s), 4 account(s). *Limitation:* Temporal/amount sequence evidence only; matching does not prove fund provenance or account control.

Pattern detections are retrospective analytical evidence, not proof of fraud, fund tracing or account control. Legitimate recurring payments, merchant collections, payroll, refunds or treasury consolidation can resemble some patterns; human review is required.

## 8. Reproducibility

```bash
.venv/bin/python scripts/profile_dataset.py       # regenerate this report + profile JSON
.venv/bin/python scripts/run_pipeline.py --input transactions.csv --publish-official
.venv/bin/python scripts/validate_submission.py  # read-only submission checks
.venv/bin/python scripts/m2a_validation.py --output-dir /tmp/m2a_validation
.venv/bin/streamlit run app.py
```

Only the explicit `--publish-official` command may update the official root `results.csv` and `data/processed` artifacts; see [`ARCHITECTURE.md`](ARCHITECTURE.md) for the publication policy.

When profiling a different dataset, pass `--input /path/to/file.csv`; no code changes are required. The bundled synthetic demo sample remains available at `data/sample_transactions.csv` for offline demos.
