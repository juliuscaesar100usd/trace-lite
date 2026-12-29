# Testing Report — TRACE Lite Release Candidate 1

## 1. Automated suite

Command: `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q -p no:cacheprovider`

Final release result: **102 passed in 58.70 s** from a clean release copy using a fresh Python 3.12.3 virtual environment installed only from `requirements.txt` (exact commands/log in `FINAL_RELEASE_REPORT.md`). Suite covers:
- ingestion/validation/normalization;
- transaction/account features, FIFO monetary matching, leave-one-out baselines, self-transfer/identical-timestamp semantics, `night_end_hour=24`;
- deterministic risk scoring boundaries, evidence-family contributions, explanations and forbidden language;
- graph direction/parallel edges, 1–2 hop neighborhoods, pure-Python weighted PageRank;
- results.csv schema/completeness/canonical equality and organizer root results;
- Milestone 2A pattern schema/roles/limitations/overlap, positive/negative controls, row-order invariance, organizer patterns/roles/controls;
- Milestone 2B publication policy/CLI protection, investigation evidence service, LLM provider adapter/grounding/fallback/provider failures/prompt-injection resistance, review queue, CSV/PDF reports, seven pattern topology visualizations, deterministic community detection, adversarial ambiguity diagnostics, submission validator, UI AppTest;
- Milestone 3 clean-clone canonical invariance against **tracked regression fixtures** in `tests/fixtures/milestone2a/` (`final_results.csv`, compact canonical `accounts_analysis.csv`, `patterns.json`) — tests do not read ignored audit/handover directories or absolute development paths.

## 2. Regression fixtures (`tests/fixtures/milestone2a/`)

| File | Provenance / checksum |
|---|---|
| `final_results.csv` | Genuine verified Milestone 2A official results copy; SHA-256 `3ed35b6895d7afcef27b5d86de6e6d1ebb2a57645b8041e8f499f6b99dcbfe66` |
| `patterns.json` | Genuine verified Milestone 2A 31-pattern baseline copy; SHA-256 `0951da6e2dbad3e3e1b6fc495f38988b6dfe11d58bdf78bb3708de0b02a31418` |
| `accounts_analysis.csv` | Compact canonical account-score fixture (205 rows) extracted verbatim from genuine Milestone 2A account analysis (`965ad397…`); fixture SHA-256 `4cf61d143c1b7531665767330432ebd063ffe0329927e97cf7289d6e8ce56bd0` |

The fixture README documents provenance/checksums. Fixtures were not regenerated from the current implementation.

## 3. Key invariants asserted

- Organizer dataset checksum `f57d66c7…ce6ef98` unchanged; official results checksum `3ed35b68…bfe66` unchanged.
- Canonical transaction scores identical to tracked Milestone 2A fixture (`0` mismatches); levels **42 High / 66 Medium / 892 Low**.
- Canonical account scores/levels identical to tracked compact account fixture (`0` mismatches); levels **12 High / 30 Medium / 163 Low**.
- All 31 patterns identical IDs/types/membership/strength/explanation/limitations; 116 unique pattern transactions; 15 linear chains; 29 intermediaries; 15 communities (Milestone 2B structural addition; never affects scores).
- Shuffled organizer row order yields identical tx/account features/scores/roles/chains/patterns.
- Effective contribution sum reconstructs canonical integer scores exactly; family decay 50% verified.
- Publication protection: sample/arbitrary uploads/custom config/non-default outputs cannot overwrite official `results.csv` or `data/processed`; failed validation leaves existing file unchanged; official CLI command validates atomically.
- Risk scores/patterns use cautious non-accusatory wording; prohibited definitive fraud/guilt claims rejected in text/AI output; AI grounding rejects unknown IDs, score overrides, prohibited claims; deterministic fallback works with no key; external AI gated by consent + verified organizer dataset.

## 4. Synthetic validation & diagnostics

- **Milestone 2A scenarios:** 20/20 pass (positive typologies + negative controls); scoring methods compared, sensitivity (21 configs) and ablation artifacts retained in development archives; `scripts/m2a_validation.py` default baseline now uses the tracked fixture.
- **Milestone 2B adversarial diagnostics (`scripts/m2b_diagnostics.py`):** 7 documented ambiguity scenarios — equal-amount merchant collections (coordinated_amount), same-day installments (repeated_transfer), payroll split, circular settlement/refund (can reach High), amount-matched unrelated (no patterns), sparse-history accounts (no deviation claim), overlapping aggregation/split hub. Production scores deliberately not recalibrated; false-positive mechanisms and remaining ambiguity reported honestly. Synthetic validation is **not** organizer-dataset accuracy.

## 5. Browser QA

Milestone 2B live Playwright QA (recorded in development handover, not required runtime): **26 passed, 1 skipped (live LLM unavailable without API key), 0 failed; 0 page errors; 0 console errors; 19 screenshots**, primary 1440×950 + narrower 1024×768. Verified default organizer load, upload/invalid upload, overview, transaction/account investigation, 1/2-hop networks, linear/circular/aggregation/split pattern graphs, timeline, community view, copilot deterministic brief/follow-up, provider-failure fallback, mark-for-review, queue status/note, CSV/PDF reports, official results download checksum, export lock, dataset-switch isolation.

Final clean-release browser smoke verification (fresh venv, clean directory): **9/9 checks passed, 0 page errors, 0 console errors** — default organizer metrics, explicit CSV upload (small valid CSV), explicit organizer CSV upload, transaction T000619, account ACC0005, network pattern topology, copilot deterministic fallback without key, Export root CURRENT & VALID, invalid-upload controlled error. Full log in `FINAL_RELEASE_REPORT.md`.

## 6. Submission validator and CI

Command: `.venv/bin/python scripts/validate_submission.py`
Result: **PASS 15/15** (organizer checksum, official results schema/IDs/integer scores/checksum/canonical equality, canonical export checksum, required source/docs/presentation assets, Russian README completeness, requirements, no accidental credential files, official processed summary). Read-only: never regenerates/repairs official files.

A lightweight GitHub Actions workflow (`.github/workflows/ci.yml`) runs dependency installation, the automated suite and the submission validator on Python 3.12.3 without LLM credentials. Local equivalent commands were verified; a GitHub-hosted run is not claimed as passed until it actually executes there.
