# TRACE Lite — Release Candidate 1

**Follow the money. Reveal the network. Protect the people.**

TRACE Lite is an explainable financial transaction investigation workstation. It ingests and validates a transaction CSV, computes deterministic base features, detects behavioral and temporal network patterns, preserves canonical 0–100 transaction/account risk scores (Low 0–39, Medium 40–69, High 70–100), and provides an evidence-grounded investigation copilot, pattern topology workspace, chronological evidence timelines, human review queue, analyst report export and optional structural graph communities.

> **Ethics / disclaimer:** Risk scores are **not probabilities of fraud** and detected patterns are **investigation hypotheses**, not proof of fraud, guilt, fund provenance or account control. Low risk does not prove legitimacy and high risk does not prove criminal behavior. **Organizer ground-truth fraud labels are withheld from participants**; no accuracy, precision or recall metric is claimed. Community membership is structural context only and does not imply guilt. AI output is an **investigation draft** for human review. Human analysts make final decisions.

## Original analytical innovations

- **Layering amount similarity:** adjacent chronological hop amount relative difference ≤10% within 24h (distinct from forwarded share).
- **Coordinated fan-in:** ≥3 distinct non-self senders to a receiver within a trailing 24h window; captures collection hubs.
- **Behavioral patterns:** repeated near-identical same-pair transfers (+ round-amount structuring), coordinated multi-sender amount similarity, account-takeover-like nighttime burst to new recipients.
- **Temporal network layer:** linear flows (strict chronological hops + amount ratio bounds), circular flows (timed amount-consistent cycles length 3–6), aggregation (bounded FIFO-matched multi-sender inflows → consolidated outflow), split-flow reconstruction (matched inflow split across recipients), unified pattern schema with roles, consistency, strength (evidence match quality, **not probability of fraud**), limitations and overlap disclosure.
- **Canonical evidence & explainability:** leave-one-out/prior amount baselines with confidence, bounded chronological FIFO monetary matching (no double counting), pure-Python weighted PageRank (no SciPy dependency), account roles, raw/effective contribution breakdown and evidence-family diminishing returns (selected `evidence_family`, decay 0.50).
- **Investigation copilot & workspace:** canonical read-only evidence service, optional OpenAI-compatible/DeepSeek provider adapter with opt-in consent/minimization/grounding validation and clearly labelled offline deterministic fallback, topology visualizations for all 7 pattern types, chronological timelines, review queue, CSV/PDF reports, optional deterministic Louvain communities (structural only), protected official export.

## Verified results (organizer dataset, default configuration)

Organizer dataset: `transactions.csv` at repository root — synthetic/anonymous, 1,000 rows, 205 accounts, 52,570,190 KZT, SHA-256 `f57d66c7ef8f2e77e64d79e9f879df2b64f2c5d379cda4788beb7a5a9ce6ef98`. Organizer ground-truth fraud labels are withheld from participants.

| Metric | Verified result |
|---|---:|
| Accepted / rejected rows | 1,000 / 0 |
| Unique accounts | 205 |
| Transaction risk | **42 High / 66 Medium / 892 Low** |
| Account risk | **12 High / 30 Medium / 163 Low** |
| Potential intermediaries | 29 |
| Linear chains | 15 |
| Patterns (all types) | **31** |
| Unique transactions participating in patterns | 116 |
| Pattern distribution | linear 15, circular 2, aggregation 2, split 4, repeated-transfer 3, coordinated-amount 2, takeover-burst 3 |
| Graph communities (optional, structural only) | 15 (Louvain, modularity 0.747734, seed 42, resolution 1.0) |
| Official `results.csv` | 1,000 rows, exact 2 columns, SHA-256 `3ed35b6895d7afcef27b5d86de6e6d1ebb2a57645b8041e8f499f6b99dcbfe66` |

Scoring formula: raw contribution = weight × severity; within each evidence family effective = raw × 0.50^rank (sorted descending); score = half-up rounded min(100, Σ effective). Largest two transaction weights 34+32=66 <70; largest two account weights 38+30=68 <70. Scoring weights, thresholds, decay, pattern detectors and official results are frozen; Milestone 3 changes documentation/release hardening/regression fixtures only.

## Architecture diagram

```
┌──────────────────────────────────────────────────────────────────────────────┐
│ Streamlit analyst dashboard (app.py + components/)                          │
│ Overview · Transaction Analysis · Account Investigation · Network Analysis  │
│ Investigation Copilot · Review Queue · Export                              │
└───────────────────────────────┬──────────────────────────────────────────────┘
                                │ reads canonical AnalysisResult
┌───────────────────────────────▼──────────────────────────────────────────────┐
│ Canonical pipeline — services/analysis_service.py                           │
│ ingestion → base tx features + FIFO monetary matching → base account        │
│ features → behavioral patterns → graph metrics (pure-Python PageRank)       │
│ → temporal network patterns (linear/circular/aggregation/split)             │
│ → evidence aggregation → final tx scores → final account scores             │
│ → account roles → deterministic explanations → risk-colored graph           │
│ → pattern ranking/overlap + linear chains + optional communities            │
└───────┬─────────────────────┬──────────────────────┬────────────────────────┘
        │                     │                      │
┌───────▼────────┐   ┌────────▼─────────┐   ┌────────▼───────────────────────┐
│ Evidence service│   │ AI copilot       │   │ Review / reports / exports     │
│ (read-only)     │   │ provider adapter │   │ session queue · CSV/PDF reports│
│ packets/queries │   │ + deterministic  │   │ protected official results.csv │
│ provenance refs │   │ fallback+grounding│  │ (publication_policy.py)         │
└────────────────┘   └──────────────────┘   └────────────────────────────────┘
```

## Installation

Tested on Python **3.12.3** with: **Streamlit 1.69.0, pandas 3.1.2, numpy 2.5.5, networkx 3.7, plotly 7.3.0, pytest 9.2.0**. No SciPy or extra runtime dependency is required (AI adapter uses standard-library HTTP; PDF report writer is dependency-free).

```bash
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
# Optional tested-version lock (generated from clean fresh venv verification):
# .venv/bin/python -m pip install -r requirements-lock.txt
```

A clean-release reproduction from a fresh virtual environment is documented in `FINAL_RELEASE_REPORT.md`.

## Launch the application

```bash
.venv/bin/streamlit run app.py
```

The app defaults to the organizer dataset `transactions.csv` when present. **CSV upload is available in the sidebar** (the final demo video must explicitly demonstrate uploading a CSV, not only automatic organizer loading); invalid uploads show controlled errors. A synthetic demo sample remains at `data/sample_transactions.csv` (not the organizer dataset).

Navigation: **Overview**, **Transaction Analysis**, **Account Investigation**, **Network Analysis**, **Investigation Copilot**, **Review Queue**, **Export**. Workflow: Detect → Explain → Investigate → Trace → Review → Report.

## Official results regeneration command

Only this explicit official command may update root `results.csv` and official `data/processed`:

```bash
.venv/bin/python scripts/run_pipeline.py --input transactions.csv --publish-official
```

It verifies organizer checksum, default config, explicit intent, 1,000 organizer IDs, canonical score equality, schema and atomic pre/post validation before replacement. Non-official exports are safe and never overwrite official root/processed artifacts:

```bash
.venv/bin/python scripts/run_pipeline.py --input data/sample_transactions.csv --output /tmp/sample_results.csv --no-processed
# or omit --output -> outputs/<stem>_results.csv + outputs/processed_<stem>/
```

## Test and submission validation commands

```bash
# Full automated suite (tests use tracked self-contained fixtures; no ignored handover dirs required)
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q -p no:cacheprovider

# Read-only submission validator (PASS/FAIL; never regenerates/repairs official files)
.venv/bin/python scripts/validate_submission.py
.venv/bin/python scripts/validate_submission.py --json /tmp/submission_validation.json

# Optional diagnostics
.venv/bin/python scripts/m2a_validation.py --output-dir /tmp/m2a_validation
.venv/bin/python scripts/m2b_diagnostics.py --output-dir /tmp/m2b_diagnostics
```

**Current verification:** 102 automated tests pass in **58.70 s** from a clean release using a fresh Python 3.12.3 virtual environment installed only from `requirements.txt`; 20/20 M2A synthetic validation scenarios pass; 7 M2B adversarial ambiguity diagnostics are documented; submission validator **PASS 15/15**; official results checksum unchanged; clean-release browser smoke **9/9** (0 page/console errors); development browser QA verified critical workflows (26 passed / 1 skipped live LLM unavailable / 0 failed). Exact final commands/results are recorded in `FINAL_RELEASE_REPORT.md`.

## Optional LLM configuration & no-key fallback

The core application and deterministic investigation summaries require **no API key and no internet**. Optional external AI uses an OpenAI-compatible chat-completions endpoint (DeepSeek recommended):

| Environment variable | Purpose |
|---|---|
| `LLM_API_KEY` | Provider API key (secret; never committed/displayed/logged) |
| `LLM_BASE_URL` | Base URL or full `/chat/completions` endpoint (default `https://api.deepseek.com/chat/completions`) |
| `LLM_MODEL` | Model name (default `deepseek-chat`) |
| `LLM_TIMEOUT_SECONDS` | Bounded request timeout (default 30, clamp 1–120) |
| `LLM_ENABLED` | Explicit enable/disable (missing key still yields fallback) |
| `LLM_JSON_MODE` | Request JSON object mode (default true) |
| `LLM_MAX_RETRIES` | Bounded transient retries (default 1, clamp 0–2) |

Safe credential-free example: `config/llm.example.env`.

**No-key fallback instructions:** do not configure `LLM_API_KEY` (or set `LLM_ENABLED=false`). In **Investigation Copilot**, click **Generate investigation brief**; output is clearly labelled **“Evidence-based automated summary — no external AI service used.”** External AI remains disabled for unverified uploads; when configured it is opt-in with explicit consent, sends only a minimized evidence packet, validates schema/references/canonical scores/prohibited claims, and labels successful output **“AI-generated investigation draft — verify against the evidence.”** Malformed/provider-failed/unverifiable responses fall back to the deterministic summary without crashing.

**Live LLM verification status:** **Not verified live** — no `LLM_API_KEY` was available in the implementation/release environment. No live response is claimed or fabricated. Mocked-provider tests and live browser provider-failure fallback are verified; run an opt-in smoke test with a real key to verify live output. Do not paste credentials into chat or commit secrets.

## Investigation reports, review queue & communities

- **Reports:** CSV and dependency-free PDF downloads from entity pages/Copilot/Review Queue include branding, subject, provenance, canonical score, reasons, raw/effective contributions, transactions, accounts/roles, patterns/limitations/overlap, chronology, alternative explanations, limitations and human-review disclaimer; optional verified external-AI draft only; never writes over official files.
- **Review Queue:** session-scoped fingerprint-isolated workflow (`To review` / `Under review` / `Review completed`), notes, CSV/JSON exports, duplicate prevention; statuses are workflow labels only and never change scores or imply guilt.
- **Communities:** optional deterministic Louvain on undirected weighted non-self projection (seed 42, resolution 1.0, greedy-modularity fallback). Membership is structural context only; communities are not fraud networks and do not imply guilt; scores unchanged.

## Dataset provenance, fixtures & packaging

- `transactions.csv` at repository root is the synthetic/anonymous organizer dataset (1,000 rows; ground-truth fraud labels withheld from participants).
- `results.csv` is the official competition result file (exactly `transaction_id,risk_score`).
- `data/sample_transactions.csv` is a bundled synthetic demo sample, not organizer data.
- `tests/fixtures/milestone2a/` contains tracked self-contained verified Milestone 2A regression fixtures (`final_results.csv`, compact canonical `accounts_analysis.csv`, `patterns.json`, provenance/checksum README) copied/extracted from the genuine Milestone 2A baseline outputs. Tests do not depend on ignored handover/audit directories.
- Development audit/handover archives and temporary diagnostics are excluded from the public release via `.gitignore`/release packaging; they are not runtime dependencies.

## Limitations & ethics

- Organizer ground-truth fraud labels are withheld from participants; no accuracy/precision/recall can be claimed. Scores are not probabilities of fraud; patterns are investigation hypotheses; human review is mandatory.
- Heuristic patterns can match legitimate behaviour; synthetic validation is **not** organizer-dataset accuracy. Legitimate merchant collections, installments, payroll, circular settlement/refunds and overlapping hub patterns can resemble detections (documented in `scripts/m2b_diagnostics.py`; production scores deliberately not recalibrated).
- FIFO monetary matching is a bounded allocation hypothesis, not proof of fund provenance or account control. Self-transfers are excluded from flow evidence; identical timestamps are not treated as sequential forwarding.
- Sparse-history accounts have no/low-confidence baseline; absence of deviation evidence is not evidence of legitimacy.
- Community membership is structural only; modularity does not prove fraud.
- AI output is an investigation draft; even after validation it can contain errors; canonical evidence is rendered directly from local data. Live external LLM remains unverified without credentials.
- Desktop-oriented UI tested at 1440×950 and 1024×768; pipeline tuned for ~1,000 rows; session review/copilot state is not persisted across sessions/database; no auth/deployment implemented.

## Publishing to public GitHub (exact commands; run only with authorization)

Existing Git history is preserved; `master` is the current branch; do not force-push. The handover archives, `.venv`, secrets, outputs and caches are ignored by `.gitignore`.

```bash
# 1. Review exactly what will be published
git status --short
git ls-files --others --exclude-standard
git check-ignore -v TRACE_LITE_HANDOVER TRACE_LITE_MILESTONE_2A_HANDOVER TRACE_LITE_MILESTONE_2B_HANDOVER .venv 2>/dev/null || true

# 2. Stage intended release contents (including organizer dataset, official results,
#    tracked regression fixtures, README, requirements, docs, tests, config template)
git add -A
git status --short

# 3. Commit locally (preserves existing history; no rewrite/force)
git commit -m "TRACE Lite release candidate 1"

# 4. Create public repository on GitHub manually, then add remote and push
git remote add origin https://github.com/<your-account>/<repo>.git
git push -u origin master
```

Before pushing verify `git status` shows no `.env`, API keys, `.venv`, handover archives, `outputs/`, caches, or real financial data. Do not make the repository public or push externally without user/team authorization.

## Submission readiness notes

The release candidate includes working source, organizer dataset, canonical official `results.csv`, README, requirements/lock, tests/fixtures, docs, scripts, and submission draft materials (`submission/TRACE_LITE_PROJECT_DESCRIPTION_DRAFT.pdf` — ≤5 pages, `submission/DEMO_VIDEO_SCRIPT.md`, `submission/SUBMISSION_CHECKLIST.md`). **Remaining human/team actions:** finalize team/repo/video placeholders, publish public GitHub repo, record a ≤3-minute video that explicitly demonstrates CSV upload (plus investigation workflows), optionally run a real-key live LLM smoke test, and submit before the deadline. A separate presentation deck is not required unless organizers request it.
