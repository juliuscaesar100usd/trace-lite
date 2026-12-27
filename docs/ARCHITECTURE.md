# Architecture — TRACE Lite Milestone 1

## 1. Overview

TRACE Lite is a modular monolithic Python application:

- **Streamlit** single-page dashboard (`app.py` + `components/`).
- **Pandas/NumPy** ingestion, features, scoring and explanations.
- **NetworkX** directed multi-graph construction, metrics and chain detection.
- **Plotly** interactive risk-coloured network and chain visualizations.
- **Pytest** automated tests.
- Local CSV files only; no database, no backend service, no external AI calls.

The key architectural invariant: **there is exactly one canonical analysis result**. Both the dashboard and `results.csv` export consume the `AnalysisResult` returned by `services.analysis_service.run_pipeline`. No UI component or export function recomputes risk scores.

## 2. Processing pipeline

```
Source CSV (path / uploaded bytes)
        │
        ▼
load_transactions()             ingestion/csv_loader.py
  size limit, binary/encoding checks, CSV parse as strings, header normalization
        │
        ▼
validate_transactions()         ingestion/validator.py
  required schema, per-row reasons, duplicate IDs, warnings, quality report
        │
        ▼
normalize_transactions()        ingestion/normalizer.py
  typed amount/timestamp/age, normalized accounts/channel/city, provenance
        │
        ▼
run_analysis_from_transactions() services/analysis_service.py
  1. calculate_transaction_features()   analytics/transaction_features.py
  2. calculate_account_features()       analytics/account_features.py
  3. build_transaction_graph() + compute_network_metrics()  graph/
  4. detect_transaction_anomalies()     analytics/anomaly_detection.py
  5. score_transactions()               analytics/risk_scoring.py
  6. detect_account_anomalies()         analytics/anomaly_detection.py
  7. score_accounts()                   analytics/risk_scoring.py
  8. generate_transaction_explanations()/generate_account_explanations()
  9. build_transaction_graph() final + analyze_network() + detect_intermediary_chains()
        │
        ▼
AnalysisResult  ──► Streamlit pages (Overview / Transactions / Accounts / Network / Export)
        │
        ├──► services.export_service.generate_results_csv() ──► root results.csv
        └──► scripts/run_pipeline.py ──► data/processed/* artifacts
```

Ordering notes:

- Graph structure and network metrics are computed before account anomaly detection because account scoring explicitly includes network position (betweenness centrality). The final graph is rebuilt with canonical transaction/account risk attributes for visualization and chain evidence.
- Transaction scores are finalized before account annotation so account exposure aggregates canonical transaction scores.
- Explanations are attached before the final graph so edges/nodes carry reasons for UI hover and chain evidence.

## 3. Module responsibilities and interfaces

### `core/`

- `config.py` — frozen `AnalysisConfig` dataclass with every tunable parameter (night window, rapid window, fast-forward window/ratio, layering threshold/window, fan-in window/min senders, chain constraints, upload limit). `to_dict()`/`cache_key()` support caching and CLI overrides.
- `constants.py` — required schema, expected channels/aliases, risk thresholds/levels, indicator weights/labels, colors, disclaimer.
- `exceptions.py` — controlled errors: `ValidationError`, `EmptyDatasetError`, `FileTooLargeError`, `ExportValidationError`.

### `ingestion/`

- `load_transactions(source, max_upload_mb=10)` accepts a path, bytes, or file-like object. Checks size, rejects NUL/binary content, decodes UTF‑8/UTF‑8‑BOM/CP1251/Latin‑1, parses CSV as strings, normalizes headers (strip, lowercase, non‑alphanumerics to `_`), rejects duplicate normalized headers, raises `EmptyDatasetError` for empty/header-only files.
- `validate_transactions(raw_df, config)` checks schema and validates every row. Returns `ValidationResult(valid_df, rejected_df, quality, errors)`.
- `normalize_transactions(valid_df)` returns typed data in original accepted order, preserving `transaction_id` and `amount` values, adding `source_row` and `validation_warnings`. Sets `attrs["timezone_policy"]`.
- `ingest_transactions(source, config)` combines load → validate → normalize; raises `EmptyDatasetError` if zero valid rows remain.
- `ValidationResult.quality` includes: total/accepted/rejected rows, rejection reason counts, warning counts, unexpected channels, duplicate ID counts, missing value counts per column, invalid timestamp/amount counts, missing identifier rows, extra columns, original columns, timezone policy, unique accepted IDs flag.

### `analytics/`

- `transaction_features.py` — deterministic chronological feature engineering; returns a copy with documented columns (see `FEATURE_ENGINEERING.md`).
- `account_features.py` — aggregates every account appearing as sender or receiver; supports one-sided accounts; computes forwarding/layering/fan-in/amount-deviation history and `potential_intermediary` plus supporting evidence count.
- `anomaly_detection.py` — converts computed features into uniform indicator records:
  `{feature, label, triggered, severity (0..1), weight, contribution, evidence}` for 7 transaction and 7 account indicators.
- `risk_scoring.py` — single source of truth for scoring: `calculate_transaction_risk(features)`, `calculate_account_risk(features)`, `score_from_indicators`, `classify_risk_level`, `score_transactions`, `score_accounts`. Integer scores via half-up rounding, clamped 0–100.
- `explanations.py` — deterministic templates using indicator evidence only; produces `reasons` (list of 1–3 strings), `explanation` (joined), and per-indicator `explanation`/`evidence`.
- `profiling.py` — computes JSON-serializable dataset profile and renders `docs/DATA_ANALYSIS.md`.

### `graph/`

- `graph_builder.py` — `build_transaction_graph(transactions, accounts_df=None)` returns `nx.MultiDiGraph`: accounts are nodes, every transaction is a distinct directed edge keyed by `transaction_id`; preserves parallel transfers, timestamps, amounts, channels, risk scores, explanations. Adds isolated accounts when an accounts table is supplied.
- `network_analysis.py` — `compute_network_metrics` (simple directed structural view: unique in/out neighbors, betweenness centrality, PageRank weighted by summed amount, degree centrality), `get_neighborhood(graph, account, hops=1|2)`, `analyze_network` summary.
- `chain_detection.py` — `detect_intermediary_chains` DFS path enumeration over candidate intermediaries with chronological/amount/time/cycle constraints; `chains_to_dataframe`.

### `services/`

- `analysis_service.py` — `AnalysisResult` dataclass (transactions, accounts, graph, network_summary, chains, chains_df, ingestion_quality, rejected, config, source_name), `run_analysis_from_transactions`, `run_pipeline`, `compute_overview_metrics`.
- `export_service.py` — `results_csv_bytes`, `generate_results_csv`, `validate_results_csv`, `validate_canonical_against_file`; atomic temp-file replace, pre-write canonical checks, read-back validation.

### `components/` and `app.py`

- `app.py` configures page, injects CSS, handles sidebar upload/settings/status/quality/navigation/export, resolves bundled sample fallback, invokes cached canonical pipeline, catches controlled errors and renders friendly error state, routes to pages.
- `components/theme.py` shared CSS/cards/badges/disclaimer.
- `components/overview.py`, `transactions.py`, `accounts.py`, `network.py`, `exports.py` render pages from the canonical `AnalysisResult`; callbacks set navigation/session state only.

### `scripts/`

- `generate_sample_data.py` — deterministic synthetic 1,000-row sample generator (seed 20261228), schema-only columns, no labels.
- `profile_dataset.py` — ingest + run pipeline + write `data/processed/profile_report.json` and `docs/DATA_ANALYSIS.md`.
- `run_pipeline.py` — CLI canonical pipeline → root `results.csv` and `data/processed/{transactions_scored.csv, accounts_scored.csv, chains.json, quality_report.json, analysis_summary.json}`.

## 4. Data contracts

### Normalized transaction columns
`transaction_id` (string), `timestamp` (datetime64[ns], timezone-naive), `sender_account` (string), `receiver_account` (string), `amount` (float64), `channel` (string), `city` (string), `sender_account_age_days` (float64, NaN allowed), plus `source_row` (int) and `validation_warnings` (string).

### Canonical `transactions` DataFrame
Normalized columns + all feature columns + `indicators` (list of dicts), `triggered_features` (list), `triggered_count`, `risk_score` (int 0–100), `risk_level` (`Low`/`Medium`/`High`), `reasons` (list 1–3 strings), `explanation` (string).

### Canonical `accounts` DataFrame
One row per account: account stats (counts, totals, medians/means, counterparties, span/frequency/gaps, pass-through/ratio, forwarding stats, deviation stats, nighttime/layering/burst/fan-in stats, age/new-account flags, support count, `potential_intermediary`), merged graph metrics (`unique_in_neighbors`, `unique_out_neighbors`, `betweenness_centrality`, `pagerank`, `degree_centrality`), `indicators`, `triggered_features`, `triggered_count`, `risk_score`, `risk_level`, `reasons`, `explanation`.

### Graph
Nodes carry account id, risk score/level, counts/totals, counterparties, potential intermediary, new-account flag, reasons/explanation. Edges carry transaction id (also key), sender/receiver, amount, timestamp, channel, city, risk score/level, explanation, reasons, source order.

### Chain record
`chain_id`, `chain_risk_score`, `account_sequence`, `intermediary_accounts`, `transaction_ids`, `hops[]` (hop number, transaction id, sender, receiver, amount, timestamp, channel, city, transaction risk score/level, explanation, minutes since previous, amount ratio vs previous), start/end/duration, initial/final amount, retention ratio, max/avg transaction risk, max account risk, max relative amount difference, `reasons`, `explanation`.

## 5. Validation policy

Hard-invalid rows (rejected, never scored; row + reason codes preserved in `rejected_df`):
`missing_transaction_id`, `duplicate_transaction_id` (first occurrence kept, later rejected), `missing_sender_account`/`missing_receiver_account`, `invalid_sender_account`/`invalid_receiver_account`, `invalid_amount`, `non_positive_amount`, `invalid_timestamp`, `missing_channel`, `invalid_account_age`, `negative_account_age`.

Accepted with warning:
`unexpected_channel` (reported in `quality.unexpected_channels` and warning counts), `missing_city` (normalized to `Unknown`), `missing_account_age` (NaN; account-age context unavailable).

Missing required columns raise `ValidationError` with explicit column names. Empty files/header-only/no-valid-rows raise `EmptyDatasetError`. Upload/file size over limit raises `FileTooLargeError`. The original upload is never modified.

### Timestamp/timezone policy
- If all timestamps are naive: parsed and stored as naive wall-clock time (assumption: dataset local time; no silent conversion).
- If any timestamp carries a timezone: all timestamps parsed to UTC and stored as timezone-naive UTC for consistent arithmetic.
- Policy text is recorded in quality reports and normalization attrs.

## 6. Centralization, caching and reproducibility

- `app.py` caches `_cached_analyze(source_bytes, source_label, config_dict)` via `st.cache_data(max_entries=8)`. Cache key includes the entire uploaded bytes and full config dict; minor UI interactions do not rerun the pipeline.
- Same dataset + same config + same code → identical feature values, indicator severities, scores, explanations, graph edges and chains. No random sampling, no stochastic model, no random seeds in scoring. Plotly spring layout uses fixed `seed=42` only for display positions.
- CLI and UI both call `run_pipeline`; tested exact equality between canonical scores and `results.csv`.
- Defaults live only in `core/config.py`; CLI overrides and sidebar settings construct a new `AnalysisConfig`, never duplicating logic.

## 7. Security and responsible handling

- Upload restricted to ≤10 MB (enforced in loader and Streamlit server config), parsed as CSV text only; never executed; binary/NUL rejected; filenames are not trusted for type.
- No credentials, no network/banking calls, no real personal data; synthetic sample only.
- Error handling renders controlled messages for validation/empty/export errors; unexpected errors are caught in the app with a friendly message and non-zero CLI exit.
- Disclaimer is visible on every page, in the sidebar and in the Export page: *“Risk scores indicate potentially suspicious activity and are not proof of fraud. All flagged activity requires human review.”*
- No automated blocking or punitive actions; language avoids “confirmed fraud”, “criminal account” or “guilty customer”.

## 8. Provenance and environment

- Implemented December 28, 2026 (environment clock); Python 3.12.3; Streamlit 1.69.0, Pandas 3.1.2, NumPy 2.5.5, NetworkX 3.7, Plotly 7.3.0, Pytest.
- The organizer CSV was not present in the workspace; the pipeline is dataset-agnostic and tested on synthetic fixtures and the bundled 1,000-row synthetic sample. See `DATA_ANALYSIS.md` and `IMPLEMENTATION_REPORT.md`.
