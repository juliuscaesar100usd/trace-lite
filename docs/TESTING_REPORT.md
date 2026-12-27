# Testing Report — TRACE Lite Milestone 1

## 1. Summary

- **Automated test suite:** `60 passed` (`pytest`, Python 3.12.3, ~15–16 s including Streamlit AppTest page runs).
- **Test files:** `tests/test_ingestion.py` (15), `tests/test_features.py` (9), `tests/test_scoring.py` (16), `tests/test_graph.py` (9), `tests/test_exports.py` (8), `tests/test_ui_integration.py` (3), plus shared fixtures in `tests/conftest.py`.
- **Real-browser QA:** performed with Playwright/Chromium against a live Streamlit server; all pages, filters, links, graph views, invalid upload handling, valid upload handling and export regeneration completed with **0 page errors and 0 console errors** (details in §4).
- **No accuracy/precision/recall tests** are reported: hidden organizer labels were unavailable and the bundled dataset is synthetic/unlabelled. Tests verify correctness of deterministic mechanics, schema, evidence consistency, graph directions, chains and export integrity.

Run command:

```bash
.venv/bin/python -m pytest -q
# ............................................................ [100%]
# 60 passed in 15.51s
```

## 2. Mapping to the 20 required test cases

| # | Required case | Test(s) | Result |
|---:|---|---|---|
| 1 | Valid CSV loads all organizer-equivalent transactions | `test_ingestion.py::test_valid_organizer_schema_dataset_loaded_completely` (1,000 accepted, 0 rejected, exact schema) | PASS |
| 2 | Missing columns clear validation error | `test_ingestion.py::test_missing_required_column_raises_clear_error` (mentions `amount`) | PASS |
| 3 | Invalid amount (negative) rejected/marked | `test_ingestion.py::test_negative_amount_is_rejected_and_reported`, `test_non_numeric_amount_rejected` | PASS |
| 4 | Duplicate transaction IDs detected/reported | `test_ingestion.py::test_duplicate_transaction_ids_detected_and_reported` | PASS |
| 5 | Missing account identifier handled safely | `test_ingestion.py::test_missing_account_identifier_handled_safely` | PASS |
| 6 | Transaction features match manual calculations | `test_features.py` (amount deviation, nighttime/rapid window, chronological new recipient, fast-forward timing/ratio, layering similarity, coordinated fan-in) | PASS |
| 7 | Account aggregation known incoming/outgoing stats | `test_features.py::test_account_aggregation_known_values`, `test_account_features_do_not_require_explicit_ftransaction_features` | PASS |
| 8 | Risk score boundaries 0/39/40/69/70/100 | `test_scoring.py::test_risk_level_boundaries`, `test_risk_level_rejects_out_of_range_scores` | PASS |
| 9 | Deterministic scoring (same dataset twice) | `test_scoring.py::test_deterministic_scoring_same_data_twice` | PASS |
| 10 | Explanation validity for known triggered feature | `test_scoring.py::test_explanation_describes_triggered_feature_with_actual_evidence`, `test_every_transaction_and_account_has_1_to_3_reasons_and_ethical_language`, `test_single_weak_indicator_never_produces_high_score`, `test_suspicious_chain_transaction_reaches_high_with_multiple_indicators` | PASS |
| 11 | Directed graph A→B→C | `test_graph.py::test_directed_graph_preserves_edge_direction` | PASS |
| 12 | Intermediary chain A→B→C with fast forwarding | `test_graph.py::test_intermediary_chain_detected_with_evidence`; negative controls `test_non_intermediary_with_both_sides_and_partial_forwarding_not_flagged`, `test_slow_forwarding_outside_window_does_not_form_chain` | PASS |
| 13 | Two-hop neighborhood | `test_graph.py::test_two_hop_neighborhood_extraction` | PASS |
| 14 | Multiple transactions between same accounts preserved | `test_graph.py::test_multiple_transactions_between_same_accounts_are_preserved` | PASS |
| 15 | results.csv schema exactly two columns | `test_exports.py::test_results_csv_schema_exact_two_columns`, `test_results_csv_bytes_match_written_file` | PASS |
| 16 | results.csv completeness (1,000 rows) | `test_exports.py::test_results_csv_completeness_one_row_per_valid_transaction`, `test_root_results_csv_exists_and_is_valid_for_sample` | PASS |
| 17 | results.csv consistency with canonical results | `test_exports.py::test_results_csv_consistency_with_canonical_scores_exact`, `test_generate_results_csv_refuses_invalid_canonical_frame` | PASS |
| 18 | Empty dataset controlled error | `test_ingestion.py::test_empty_dataset_and_header_only_file_raise_controlled_errors`, `test_all_rows_invalid_raises_controlled_empty_dataset_error` | PASS |
| 19 | Graph with isolated accounts valid | `test_graph.py::test_graph_with_isolated_accounts_remains_valid` | PASS |
| 20 | UI integration all sections no uncaught exceptions | `test_ui_integration.py::test_ui_starts_and_all_sections_navigate_without_exceptions`, `test_ui_uploaded_dataset_flow_via_canonical_pipeline`, `test_ui_invalid_upload_shows_controlled_error_not_traceback`; plus live-browser QA in §4 | PASS |

Additional tests beyond the 20 required cases:

- Ingestion: column header normalization (`Transaction ID` → `transaction_id`), unexpected channel warning (`crypto`), missing city/age warnings, missing channel rejection, invalid timestamp rejection, negative age rejection, naive timestamp preservation, timezone-aware conversion consistency, file size limit, binary content rejection.
- Features: single-outgoing sender baseline neutral (no false deviation), fast-forward negative tests for slow and small transfers, row-order invariance of chronological new-recipient computation.
- Scoring: score clamping and `score_from_indicators` exact arithmetic, weights property (`top two weights sum < 70`), account score not simply max transaction risk, all scores bounds/integer/level consistency, forbidden accusatory phrases absent.
- Graph: chain record integrity and edge attributes include canonical risk attributes.
- Export: validation rejects extra column, wrong header, wrong delimiter, missing row, duplicate IDs, out-of-range/non-numeric scores, score mismatch, missing file; atomic regeneration checked; root file checked for exact header/data row counts.

## 3. Fixtures and determinism

- `tests/conftest.py` builds small raw CSV fixtures through the real `ingest_transactions` pipeline and a session-scoped canonical `sample_result = run_pipeline(data/sample_transactions.csv)`.
- Determinism is verified by running the full pipeline twice and comparing transaction/account risk scores/levels and chain sequences for exact equality.
- Tests do not modify original data or root `results.csv` (export tests write to `tmp_path`; the root check is read-only).

## 4. Live browser QA (manual automated run)

Tools: Streamlit server on `127.0.0.1:8501` + Playwright Chromium headless (`--no-sandbox`) at viewport 1440×1100/1150. The gstack `browse` helper could not launch Chromium in this environment due to a Chromium sandbox failure, so the locally installed Playwright module was used directly.

Verified flows and evidence:

1. **Initial load (bundled sample):** title “Investigation Overview”, 7 metric cards, 4 Plotly charts render (`risk level distribution`, `amount distribution` with log-binned bars, `activity and volume over time`, `channel distribution`); 0 page/console errors.
2. **Navigation:** clicked every sidebar page (Overview, Transaction Analysis, Account Investigation, Network Analysis, Export) — all render expected titles/sections, no exceptions.
3. **Transactions:** search `TXN000250` returns the matching high-risk transaction; filtered table/filters and detail panel show score, reasons, indicator breakdown and raw evidence.
4. **Account Investigation:** search `ACC-100246`, shows High 82/100, 4 incoming / 3 outgoing, 201,800 KZT received, 187,700 KZT sent, 93% forwarded volume, 7 counterparties, reasons, indicator table.
5. **Account → Network link:** button “Open in Network Analysis →” navigates to Network Analysis with `ACC-100246` selected; graph shows 8 nodes / 7 edges with directed arrows, risk-coloured nodes (center red high-risk), legend, and hover markers.
6. **Network interactions:** 2-hop toggle works; “Medium/high-risk subgraph” view renders (79 accounts, 62 transactions scored ≥40); “Open Account Investigation →” callback navigates back to the selected account; chain section shows CHAIN-001 details, chain graph and hop evidence table.
7. **Invalid upload:** uploaded CSV missing `amount` → controlled “Dataset could not be analysed” screen with explicit missing-column message and schema hint; no crash or traceback.
8. **Valid upload:** uploaded 3-row valid CSV (`valid_small.csv`) → sidebar shows “Uploaded dataset · valid_small.csv · Accepted: 3 · Rejected: 0 · Accounts: 5 · Chains: 1”; Overview updates to 3 transactions; Network shows ACC-B High 72/100 and 1 chain; Export correctly warns root `results.csv` is stale relative to the uploaded dataset.
9. **Export:** on default sample, clicked “Generate / regenerate root results.csv” → success message “Validated and wrote … — 1000 rows, scores match canonical analysis.” Root status badge “CURRENT & VALID”; in-memory validation shows 5 PASS checks.
10. **Visual checks:** reviewed screenshots of Overview, Transactions, Account Investigation, Network neighborhood, chain visualization, Export, invalid upload error. Found and fixed during QA: empty HTML wrapper boxes around indicator tables, transient initial static-chunk load failure (resolved by normal page load; not reproducible after server warm-up), log-axis histogram rendering empty (replaced with precomputed log-binned bar chart), time-chart legend/title overlap (spacing fixed), chain plot label padding.

Screenshots were saved under `/tmp/opencode/qa*.png` for the QA session; they are not part of the repository.

## 5. Known testing gaps / limitations

- The organizer dataset and hidden labels were absent, so tests validate the full pipeline on the bundled synthetic sample and independent small fixtures; no organizer accuracy can be measured or claimed.
- Browser upload automation is not part of `pytest` (performed separately with Playwright); automated app-shell tests use Streamlit `AppTest` for all page navigation and canonical upload-pipeline simulation.
- No load/performance regression test for very large datasets; 1,000-row analysis completes in ~1.1–3.1 s cold/warm UI cache and is comfortably within requirements.
- Streamlit requires a server restart/cache refresh to pick up Python module edits during development; normal user workflow is unaffected.
