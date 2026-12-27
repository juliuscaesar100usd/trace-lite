# Dataset Analysis — TRACE Lite Milestone 1

## 0. Important provenance note

> **The organizer's transaction CSV was not present anywhere in the workspace when this milestone was implemented.** The project directory was empty and no supplied CSV existed on the machine. To keep development, testing, results.csv generation and the demo end-to-end verifiable, this profile describes the bundled **synthetic sample dataset** `data/sample_transactions.csv` (1,000 rows, exactly the documented schema), created deterministically by `scripts/generate_sample_data.py`. It is not the organizer's dataset, carries no labels, and must never be presented as evidence of organizer detection quality or accuracy. The application and CLI accept any valid CSV following the documented schema; replace the input with the organizer CSV and rerun the pipeline to regenerate analysis and `results.csv`.

## 1. Schema, volume and data quality

- Rows: **1000** (accepted: 1000, rejected: 0)
- Raw columns: `transaction_id, timestamp, sender_account, receiver_account, amount, channel, city, sender_account_age_days`
- Unique sender accounts: **250**; unique receiver accounts: **254**; unique accounts overall: **268**
- Total transaction volume: **53,657,500 KZT** across 1000 transactions
- Missing values per column: `{'transaction_id': 0, 'timestamp': 0, 'sender_account': 0, 'receiver_account': 0, 'amount': 0, 'channel': 0, 'city': 0, 'sender_account_age_days': 0}`
- Duplicate transaction IDs: **0**
- Unexpected channels: `none`; validation warnings: `none`
- Normalized data types: `timestamp` datetime64[ns] (timezone-naive), `amount` float64, `sender_account_age_days` float64; identifiers, `channel` and `city` are strings; `transaction_id` is preserved verbatim.
- Timezone handling: Naive timestamps were kept as dataset wall-clock time (no timezone conversion was applied).

### Amount distribution (KZT)

| Statistic | Value |
|---|---:|
| Minimum | 1,700 |
| 25th percentile | 12,100 |
| Median | 20,250 |
| Mean | 53,658 |
| 75th percentile | 36,500 |
| 90th percentile | 75,070 |
| 95th percentile | 322,020 |
| 99th percentile | 653,890 |
| Maximum | 775,600 |

## 2. Temporal, channel and geographic profile

- Nighttime window configured: **00:00–06:00**; share of transactions in window: **11.0%**
- Peak activity hour: **13:00** (91 transactions); hourly counts: 00:16, 01:18, 02:14, 03:19, 04:27, 05:16, 06:14, 07:29, 08:36, 09:63, 10:76, 11:64, 12:88, 13:91, 14:81, 15:80, 16:64, 17:59, 18:50, 19:30, 20:22, 21:22, 22:12, 23:9
- Channel distribution: **atm** 120, **card** 248, **mobile** 443, **web** 189 (expected: mobile, atm, card, web)
- City distribution: **Aktobe** 683, **Astana** 112, **Almaty** 110, **Atyrau** 95

## 3. Account profile

- Accounts appearing only as sender: **14**; only as receiver: **18**; on both sides: **236**
- Sender account age (days): min 4.0, median 345.0, mean 550.39, p95 1745.2, max 3600.0; rows with sender age under 30 days: **113**
- Transactions per account: median 7.0, mean 7.46, max 29; top 10% of accounts account for **23.8%** of account-transaction links
- Top senders by transaction count: ACC-100795 (12 tx, 244,900 KZT); ACC-100583 (12 tx, 187,700 KZT); ACC-100345 (11 tx, 551,900 KZT); ACC-100002 (10 tx, 3,075,900 KZT); ACC-100587 (9 tx, 231,000 KZT)
- Top receivers by transaction count: ACC-100424 (27 tx, 3,626,000 KZT); ACC-100232 (27 tx, 2,379,300 KZT); ACC-100591 (22 tx, 406,400 KZT); ACC-100009 (21 tx, 424,500 KZT); ACC-100564 (21 tx, 393,600 KZT)
- Aggregate outgoing volume across accounts: 53,657,500 KZT; aggregate incoming volume: 53,657,500 KZT (both equal the dataset transaction volume); accounts with both incoming and outgoing activity: **236**

## 4. Initial graph structure

- Directed multi-graph: **268 nodes**, **1000 edges** (one edge per transaction; parallel transfers preserved)
- Density 0.013626; weakly connected components **1**; strongly connected components **46**; largest weak component **268** nodes; isolated nodes **0**
- Highest betweenness centrality: ACC-100778 (0.0952); ACC-100889 (0.0752); ACC-100544 (0.0628); ACC-100218 (0.0612); ACC-100518 (0.0558)

## 5. Behavioral patterns found and candidate intermediaries

Triggered transaction indicator counts (before scoring; one transaction can trigger several indicators):

- `new_recipient`: **975** transactions
- `fast_forwarding`: **169** transactions
- `nighttime_activity`: **110** transactions
- `coordinated_fanin`: **86** transactions
- `amount_deviation`: **51** transactions
- `layering_similarity`: **48** transactions
- `rapid_outgoing`: **12** transactions

Candidate intermediary accounts identified by multiple supporting account conditions: **23**
Evidence-backed intermediary chains detected: **34** (covering 45 unique transactions); chain length distribution (edges): `{'2': 24, '3': 7, '4': 3}`

| Account | Risk | Received | Forwarded ratio | Fastest delay | Layering events | Fan-in max | Age (d) |
|---|---:|---:|---:|---:|---:|---:|---:|
| ACC-100246 | 82 High | 201,800 | 0.93 | 37.0 min | 2 | 4 | 10.0 |
| ACC-100668 | 82 High | 200,600 | 0.87 | 46.0 min | 4 | 4 | 7.0 |
| ACC-100989 | 70 High | 311,500 | 0.93 | 9.53 min | 2 | 1 | 24.0 |
| ACC-100995 | 70 High | 291,000 | 0.94 | 28.3 min | 2 | 1 | 25.0 |
| ACC-100627 | 69 Medium | 775,600 | 0.93 | 20.55 min | 2 | 1 | 25.0 |
| ACC-100662 | 69 Medium | 338,400 | 0.92 | 15.62 min | 2 | 1 | 14.0 |
| ACC-100265 | 68 Medium | 760,100 | 0.95 | 29.77 min | 2 | 1 | 27.0 |
| ACC-100275 | 68 Medium | 422,100 | 0.94 | 9.72 min | 2 | 1 | 19.0 |

## 6. Original features selected from the data

Two dataset-justified original features were implemented (both distinct from the standard amount-deviation, nighttime, burst, new-recipient and fast-forwarding indicators):

1. **Layering amount similarity (`layering_similarity`)** — checks whether the amount passed onward on an adjacent hop within 24 h is nearly identical to the incoming/outgoing transfer (relative difference ≤ 10%). It occurs on **48** transactions in the sample and directly matches the observed pass-through chains where each hop retains roughly 91–96% of the previous amount. Distinct from fast forwarding, which measures the *share* of funds moved regardless of amount preservation.
   - Example: `TXN000778` (ACC-100795 → ACC-100519, 18,300 KZT) matches `TXN000751` on the backward hop with relative amount difference 0.5% (risk score 56).
2. **Coordinated fan-in (`coordinated_fanin`)** — counts distinct senders transferring into the same receiver within a rolling 24 h window; ≥3 distinct senders triggers a fan-in pattern. It occurs on **86** transactions and captures collection hubs that aggregate small inflows from several accounts before forwarding. Distinct from sender-side rapid outgoing bursts.
   - Example: `TXN000862` into `ACC-100246` (47,800 KZT) sits in a 24 h window with 4 distinct senders and 201,800 KZT total inflow (risk score 57).

## 7. Typical suspicious patterns observed in the sample

Because the organizer dataset was absent, the synthetic sample deliberately contains realistic patterns to exercise the analytics (no labels are stored):

- Short directed intermediary chains (source → 2–3 new intermediary accounts → destination) with 91–96% of value forwarded at each hop within minutes.
- Fan-in/fan-out collection hubs receiving from several distinct senders in under an hour and splitting funds across several destinations.
- Account-takeover style bursts: a few older accounts sending several elevated-amount transfers at night to new recipients in under an hour.
- Large legitimate business payments and ordinary daytime activity, including activity from new accounts, to check that no single weak indicator produces an excessive risk score.

## 8. Reproducibility

```bash
python scripts/generate_sample_data.py   # deterministic sample (seed 20261228)
python scripts/profile_dataset.py       # regenerate this report + profile JSON
python scripts/run_pipeline.py --input data/sample_transactions.csv --output results.csv
streamlit run app.py
```

When the organizer CSV is available, run the same commands with `--input /path/to/organizer.csv`; no code changes are required.
