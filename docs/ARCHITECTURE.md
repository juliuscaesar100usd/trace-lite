# TRACE Lite Architecture — Release Candidate 1

## 1. Overview

TRACE Lite is a deterministic, explainable analyst decision-support monolith. A single canonical pipeline (`services/analysis_service.py`) produces an `AnalysisResult` consumed by every UI page and by the `results.csv` exporter. There is no duplicate scoring logic in components.

## 2. Pipeline order (Stage 4 contract)

1. Ingestion, validation, normalization (`ingestion/`)
2. Base transaction features + bounded chronological FIFO monetary matching (`analytics/transaction_features.py`, `analytics/monetary_matching.py`)
3. Base account features (`analytics/account_features.py`)
4. Behavioral patterns (`analytics/behavioral_patterns.py`)
5. Base graph + structural metrics (`graph/graph_builder.py`, `graph/network_analysis.py`)
6. Temporal network patterns (`analytics/temporal_patterns.py`)
7. Evidence aggregation — transaction indicators (`analytics/anomaly_detection.py`)
8. Final transaction scores (`analytics/risk_scoring.py`)
9. Final account indicators (uses canonical transaction scores only for capped exposure context) + account scores
10. Account roles (`analytics/roles_and_ranking.py`)
11. Deterministic explanations (`analytics/explanations.py`)
12. Risk-colored directed graph (`graph/graph_builder.py`)
13. Pattern ranking + overlap + legacy linear chain view (`analytics/roles_and_ranking.py`, `graph/chain_detection.py`)
14. Canonical `AnalysisResult` → UI / `results.csv` export

## 3. Module responsibilities

- `core/config.py` — immutable `AnalysisConfig` with temporal windows, behavioral/temporal pattern thresholds, cycle/aggregation/split settings, scoring method (`evidence_family`), family decay (0.50), upload limit.
- `core/constants.py` — schema/channel constants, exact risk bands, final and legacy weights, evidence-family maps, indicator/pattern labels, pattern limitations, role vocabulary.
- `ingestion/` — safe CSV loader (10 MB limit, binary rejection, no execution), row validation with rejection reason codes, typed normalization; self-transfers accepted but excluded from flow evidence downstream.
- `analytics/monetary_matching.py` — `match_account_flows`: strict chronological FIFO allocation of inflows to outflows per account, bounded by window and actual amounts; inflows strictly earlier than outflow; self-transfers excluded; produces `FlowMatch` records and account stats.
- `analytics/transaction_features.py` — 35+ base features including leave-one-out median (`amount_deviation_ratio`), prior-only historical median, confidence, night window (`night_end_hour=24` supported), deterministic chronological new-recipient flags, rapid bursts, FIFO forwarding severities, strict temporal layering similarity, coordinated fan-in; index-safe `assign()` mapping guarantees row-order invariance.
- `analytics/account_features.py` — flow aggregates excluding self-transfers, FIFO-derived forwarded amounts/delays, sliding distinct-party maxima, LOO deviation history, candidate intermediary criteria (multi-condition), activity statistics.
- `analytics/pattern_schema.py` — unified pattern record builder (`pattern_id`, `pattern_type`, `accounts`, `transaction_ids`, `directed_relations`, `timestamps`, `amounts`, `duration_minutes`, `consistency`, `strength`, `roles`, `explanation`, `limitations`, `overlap`, `supporting_evidence`), overlap computation, flat DataFrame export.
- `analytics/behavioral_patterns.py` — repeated same-pair near-identical transfers + round-amount structuring flag, coordinated multi-sender near-identical amounts, account-takeover-like nighttime burst to new recipients.
- `analytics/temporal_patterns.py` — linear flows (strict time/amount path DFS), circular flows (timed amount-consistent simple cycles, length 3–6), aggregation (FIFO-matched multi-sender inflows funding outflow), split-flow (matched inflow distributed to multiple recipients).
- `analytics/anomaly_detection.py` — 15 transaction indicators and 15 account indicators; every record contains label, trigger, severity, weight, evidence, evidence family, related IDs and pattern IDs.
- `analytics/risk_scoring.py` — three scoring methods (`legacy_additive`, `weighted_additive`, `evidence_family`), effective contributions stored in indicators, half-up rounded/clamped integer scores, level classification.
- `analytics/explanations.py` — deterministic cautious templates for all transaction/account indicators; 1–3 concise reasons sorted by effective contribution; additional triggered features listed separately; no definitive fraud/fund-tracing claims.
- `analytics/roles_and_ranking.py` — account role assignment (source/intermediary/collection/distribution/circular/destination/exposure) and post-score pattern ranking.
- `graph/graph_builder.py` — `nx.MultiDiGraph`, parallel edges keyed by transaction ID; node attributes carry risk, roles, pattern IDs, reasons; edge attributes carry risk/explanation.
- `graph/network_analysis.py` — simple structural graph, betweenness/degree/neighbors, deterministic pure-Python weighted PageRank power iteration (no SciPy dependency), 1–2 hop neighborhood extraction, network summary.
- `graph/chain_detection.py` — converts ranked linear temporal patterns into legacy chain records (hops, reasons, overlap, limitations) for dashboard compatibility; compatibility wrapper for graph extraction.
- `services/analysis_service.py` — `AnalysisResult` dataclass (transactions, accounts, graph, network_summary, chains, patterns, patterns_df, behavioral_patterns, temporal_patterns, scoring_summary, account_roles, ingestion quality, rejected, config, source_name), `run_pipeline`, `run_analysis_from_transactions`, `compute_overview_metrics`.
- `services/export_service.py` — exact two-column `results.csv` serializer, atomic write, read-back validation, canonical equality checks.
- `app.py` — Streamlit sidebar/upload/settings/status/navigation; default source precedence upload → organizer `transactions.csv` → bundled demo sample; root publishing guard (`organizer default bytes + default config + confirmation`); cached canonical analysis keyed by bytes/label/config.
- `components/` — Overview (metrics/charts/pattern summary/top accounts/chains), Transaction Analysis (filters, dynamic table, detail, linked patterns, effective contribution breakdown, raw evidence), Account Investigation (roles, patterns, breakdown, related tx), Network Analysis (neighborhood 1–2 hop, risky subgraph, unified pattern explorer, readable linear-chain view), Export (validation, protected publish, downloads).

## 4. Determinism and safety

- No randomness in scoring; Plotly spring layout uses fixed `seed=42` only for display.
- Same input bytes/config → identical tx/account features, scores, explanations, patterns, chains.
- Ordering/tie-breaks use timestamps and IDs, never input row position; shuffled organiser CSV tested to produce identical results.
- CSV content is parsed as text and never executed; upload limit 10 MB; binary content rejected.
- The deterministic analytical pipeline makes no network calls and uses no LLM calls or secrets; the optional, opt-in Investigation Copilot provider is isolated in `services/investigation_assistant.py` / `services/llm_client.py` (§6) and never changes canonical scores. No real personal data or deployment infrastructure is included.
- Root `results.csv` cannot be overwritten from uploaded arbitrary datasets or non-default settings; Export page requires explicit confirmation.

## 5. Current data snapshot

Organizer dataset `transactions.csv` is synthetic/anonymous (organizer ground-truth fraud labels are withheld from participants); 1,000 accepted rows, 205 accounts, 52,570,190 KZT. See `docs/DATA_ANALYSIS.md` for the generated profile and `docs/IMPLEMENTATION_REPORT.md` for results.


## 6. Milestone 2B additions (delta)

- `services/publication_policy.py` — centralized official export policy shared by CLI (`--publish-official`) and Streamlit Export page: checksum-verified organizer bytes + default config + explicit intent + 1,000 organizer IDs + canonical score equality + schema validation + atomic replace with failure rollback; blocks sample/arbitrary uploads/custom configs from official root `results.csv` and `data/processed`; non-official CLI runs write to safe `outputs/` paths.
- `services/investigation_service.py` — read-only bounded canonical evidence packets and targeted queries for transactions, accounts, patterns, chains and communities; dataset/content/config fingerprint for isolation; provenance references; limitations/alternatives; no score recalculation.
- `services/llm_client.py` — optional OpenAI-compatible (DeepSeek recommended) provider adapter using stdlib HTTP; bounded timeout/retries; safe error mapping (no key leakage); env/secrets configuration and credential-free `config/llm.example.env`.
- `services/investigation_assistant.py` — grounded structured brief/follow-up generation; untrusted-data prompt separation; evidence minimization; strict JSON schema/citation/ID/score/claim validation; clearly labelled deterministic fallback (`Evidence-based automated summary — no external AI service used.`); external AI requires opt-in consent + verified organizer synthetic dataset; fallback on missing key/malformed/failed/unverifiable output.
- `components/investigation.py` — Investigation Copilot page: canonical evidence panel, direct rendered canonical scores, copy/download brief, suggested grounded questions, session/case/fingerprint-isolated chat, consent/provider status, report downloads, mark for review, cross-links.
- `components/pattern_visuals.py` — canonical pattern topology figures for all seven pattern types (linear, circular, aggregation, split, repeated-transfer, coordinated-amount, takeover-burst) with directed arrows, amounts/timings, risk colors, parallel-edge arcs and limitations/overlap annotations.
- `components/timeline.py` — chronological evidence timeline table (sequence, timestamp, IDs, amount, risk, pattern role, delta from previous event) with non-causal caption.
- `services/review_queue.py` + `components/review.py` — session-scoped, fingerprint-isolated human review queue (To review / Under review / Review completed), duplicate prevention, notes, CSV/JSON export, status updates; never alters scores.
- `services/report_service.py` — read-only analyst report builders (CSV + dependency-free PDF) from canonical evidence packets; optional verified AI draft only; safe handling of notes/identifiers; no file writes/official overwrite.
- `graph/community_detection.py` — optional deterministic Louvain communities on undirected weighted non-self projection (seed 42, resolution 1.0, greedy-modularity fallback); structural context only; never modifies scores.
- `app.py` — page nav adds Investigation Copilot + Review Queue; dataset-fingerprint switch clears selection/copilot session state; queues isolated per fingerprint; root publish uses shared policy.
- `scripts/validate_submission.py` — read-only PASS/FAIL submission validator; `scripts/m2b_diagnostics.py` — adversarial ambiguity scenarios.


## 7. Milestone 3 release hardening
- Clean-clone regression fixtures live at `tests/fixtures/milestone2a/` (`final_results.csv`, compact canonical `accounts_analysis.csv`, `patterns.json`, provenance README); tests no longer reference ignored handover directories or absolute development paths.
- Documentation corrections: organizer ground-truth fraud labels are withheld from participants; risk scores are not probabilities of fraud; patterns are investigation hypotheses; community membership does not imply guilt; AI output is an investigation draft; live LLM status is reported accurately as unverified without credentials.
- `TRACE_LITE_RELEASE_CANDIDATE_1.zip` contains only competition-ready repository contents; `FINAL_RELEASE_REPORT.md` records clean-environment verification commands/results.
