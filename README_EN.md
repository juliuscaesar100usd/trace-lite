<div align="center">
  <img src="assets/banner.svg" alt="TRACE Lite — Follow the money. Reveal the network. Protect the people." width="100%">
</div>

<h1 align="center">TRACE Lite</h1>

<p align="center"><b>Follow the money. Reveal the network. Protect the people.</b></p>

<p align="center">Explainable financial transaction analysis, anomaly detection and suspicious money-network investigation with deterministic risk scoring and an evidence-grounded AI investigation assistant.</p>

<p align="center">Team <b>Shubarkudyk</b> · Hackathon project TRACE Lite</p>

<p align="center">
  <a href="README.md">Русская версия README</a> ·
  <a href="docs/ARCHITECTURE.md">Architecture</a> ·
  <a href="docs/RISK_SCORING.md">Risk scoring</a> ·
  <a href="docs/GRAPH_ANALYSIS.md">Graph analysis</a> ·
  <a href="docs/TESTING_REPORT.md">Testing</a>
</p>

> **Important:** risk scores are **not probabilities of fraud**, and detected patterns are investigation hypotheses, not confirmed fraud cases. Organizer ground-truth fraud labels are withheld from participants; no accuracy, precision, recall or F1 metric is claimed. Human analysts make all decisions, and community membership is structural context only.

## Verified results

Organizer dataset [`transactions.csv`](transactions.csv): synthetic/anonymous, 1,000 transactions, 205 accounts, 52,570,190 KZT.

| Metric | Verified result |
|---|---:|
| Transactions analysed | 1 000 |
| Unique accounts | 205 |
| Total transfer volume | 52 570 190 KZT |
| High-risk transactions | 42 |
| High-risk accounts | 12 |
| Potential intermediaries | 29 |
| Patterns detected | 31 |
| Pattern types | 7 |
| Graph communities | 15 |

Transaction risk distribution: **42 High / 66 Medium / 892 Low**. Account risk distribution: **12 High / 30 Medium / 163 Low**. Patterns cover **116 unique transactions**; **15** linear chains; **15** structural communities (Louvain, modularity `0.747734`, seed `42`, resolution `1.0`).

<p align="center">
  <img src="assets/screenshots/overview.png" alt="TRACE Lite Investigation Overview dashboard on the organizer dataset" width="100%">
</p>
<p align="center"><sub><b>Investigation Overview.</b> Dataset metrics, risk distribution, detected patterns and investigation shortcuts; CSV upload is available in the sidebar.</sub></p>

## What TRACE Lite does

TRACE Lite is a deterministic, explainable investigation workstation: validate and ingest CSV data, compute 15 transaction and 15 account indicators, detect seven behavioral and temporal-network pattern types, preserve canonical 0–100 risk scores, explain every effective contribution, investigate directed account networks, maintain a human review queue, and generate analyst reports.

Workflow: **Detect → Explain → Investigate → Trace → Review → Report**.

### Original contributions

1. **Temporal circular-flow detection** — directed cycles of 3–6 accounts with strict chronological hops, bounded duration and amount consistency including the closing hop.
2. **Amount-aware aggregation and split-flow reconstruction** — bounded FIFO monetary matching connects multiple inflows to a consolidated outflow or one inflow to multiple recipients, exposing coverage, delays and allocation limitations.
3. **Bounded monetary matching** — strictly earlier inflows only, 24h default window, no double counting, self-transfers excluded; matches are allocation hypotheses, not proof of fund origin.
4. **Evidence-family risk scoring** — grouped indicators with diminishing returns (`family_decay = 0.50`); raw contribution = weight × severity, effective = raw × 0.50^rank; score = half-up rounded min(100, Σ effective). Separate transaction and account scores; deterministic explanations.
5. **Account-role analysis** — `source`, `intermediary`, `collection`, `distribution`, `circular`, `destination`, `exposure`; exposure is capped at 4 points and cannot independently drive High.
6. **Evidence-grounded Investigation Copilot** — reads read-only canonical evidence packets; optional OpenAI-compatible/DeepSeek provider with explicit consent, minimized evidence, strict schema/reference/score/claim validation and a clearly labelled deterministic offline fallback. AI never changes canonical scores.

Detected pattern counts: linear 15, circular 2, aggregation 2, split 4, repeated transfer 3, coordinated amount 2, takeover burst 3. Patterns overlap and do **not** represent 31 independent confirmed fraud incidents.

### Flagship case: PAT-CIR-002

`ACC0188 → ACC0007 → ACC0018 → ACC0005 → ACC0188`

- `T000755` — 214,000 KZT — risk 99 High — `ACC0188 → ACC0007`
- `T000758` — 211,900 KZT — risk 100 High — `ACC0007 → ACC0018`
- `T000762` — 209,800 KZT — risk 100 High — `ACC0018 → ACC0005`
- `T000768` — 207,700 KZT — risk 100 High — `ACC0005 → ACC0188`

Four accounts, four transfers, duration **240.6 minutes**, observed amounts decreased by about **1% per hop**, retention **0.970561 (≈97.1%)**, pattern strength **0.9384**, pattern risk score **96/100**, rank **#2**. Overlaps `PAT-LIN-010` via `T000758`, `T000762`, `T000768`. Round-trip timing and amount consistency warrant further investigation but can also arise from refunds, netting or settlement; the pattern does not establish definitive fund provenance or confirmed fraud.

## Architecture and scoring

The deterministic pipeline runs in `services/analysis_service.py`: CSV ingestion and validation → transaction/account features and bounded FIFO monetary matching → behavioral patterns → graph metrics (pure-Python weighted PageRank) and temporal network patterns → evidence-family aggregation and transaction/account scores → account roles and deterministic explanations → risk-colored graph, ranked patterns/overlap and linear chains → canonical `AnalysisResult`. Optional Louvain communities are structural context only and never alter scores. The Streamlit workspace, protected official export, analyst reports and read-only Investigation Copilot evidence service all consume the same canonical result.

Risk levels: **Low 0–39**, **Medium 40–69**, **High 70–100**. Largest two transaction weights `34 + 32 = 66 < 70`; largest two account weights `38 + 30 = 68 < 70`. See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md), [`docs/RISK_SCORING.md`](docs/RISK_SCORING.md), [`docs/GRAPH_ANALYSIS.md`](docs/GRAPH_ANALYSIS.md) and [`docs/FEATURE_ENGINEERING.md`](docs/FEATURE_ENGINEERING.md).

## Quick start

Tested on Python **3.12.3** with Streamlit 1.69.0, pandas 3.1.2, numpy 2.5.5, networkx 3.7, plotly 7.3.0, pytest 9.2.0. No SciPy dependency is required.

```bash
git clone https://github.com/juliuscaesar100usd/trace-lite.git
cd trace-lite
python3 -m venv .venv
source .venv/bin/activate            # Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
# optional exact tested lock: python -m pip install -r requirements-lock.txt
streamlit run app.py
```

Open http://localhost:8501. The organizer dataset loads automatically when present; a compatible CSV can also be uploaded in the sidebar (`data/sample_transactions.csv` is a synthetic demo sample). The core application works without an LLM API key.

## Dataset and official results

Required CSV columns: `transaction_id`, `timestamp`, `sender_account`, `receiver_account`, `amount`, `channel`, `city`, `sender_account_age_days`. Channel values may be `mobile`, `atm`, `card` or `web` (normalized aliases supported). Official [`results.csv`](results.csv) contains exactly `transaction_id,risk_score`: 1,000 organizer IDs and integer canonical scores 0–100.

Protected official regeneration command (only this command may update root `results.csv` and `data/processed`):

```bash
.venv/bin/python scripts/run_pipeline.py --input transactions.csv --publish-official
```

Read-only submission validation:

```bash
.venv/bin/python scripts/validate_submission.py
```

Checksums: `transactions.csv` `f57d66c7ef8f2e77e64d79e9f879df2b64f2c5d379cda4788beb7a5a9ce6ef98`; `results.csv` `3ed35b6895d7afcef27b5d86de6e6d1ebb2a57645b8041e8f499f6b99dcbfe66`.

## AI Copilot status and configuration

The optional external provider uses an OpenAI-compatible chat-completions endpoint (default DeepSeek: `https://api.deepseek.com/chat/completions`, model `deepseek-chat`). Configuration is via `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL`, `LLM_TIMEOUT_SECONDS`, `LLM_ENABLED`, `LLM_JSON_MODE` and `LLM_MAX_RETRIES`, or `.streamlit/secrets.toml` (never commit real keys). Template: [`config/llm.example.env`](config/llm.example.env).

Without a key, or when external access is disabled, validation fails or the provider errors, the clearly labelled deterministic summary (`Evidence-based automated summary — no external AI service used.`) is used. **Live external LLM verification has not been completed because no API key was available in the release environment**; mocked provider/validation/failure tests and the offline fallback are verified. Validated live output, when used, is labelled `AI-generated investigation draft — verify against the evidence.`

## Verification

- **102 automated tests pass** in a clean release with fresh Python 3.12.3 environment (also verified from a clean Git clone).
- **Submission validator: PASS 15/15**; zero official score mismatches; organizer/results checksums unchanged.
- **20/20** constructed Milestone 2A synthetic analytical validation scenarios; **7** Milestone 2B adversarial ambiguity diagnostics documented without recalibrating production scores.
- **26** Milestone 2B browser QA checks passed, **1 skipped** (live LLM unavailable without key), **0 failed**, 0 page/console errors, 19 development screenshots.
- **9/9** clean-release browser smoke checks passed, 0 page/console errors.

Synthetic validation and browser QA are **not** organizer-dataset accuracy claims. A lightweight GitHub Actions workflow (`.github/workflows/ci.yml`) runs dependency installation, pytest and the submission validator on Python 3.12.3 without LLM credentials; a GitHub-hosted run is not claimed as passed until it actually executes there.

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q -p no:cacheprovider
.venv/bin/python scripts/validate_submission.py
```

## Ethics, limitations and team

Risk scores are not fraud probabilities. Heuristic patterns can match legitimate behaviour (merchant collections, installments, payroll, treasury, refunds, netting, settlement); sparse histories limit baseline confidence; FIFO matching is a bounded allocation hypothesis; community membership does not imply guilt; AI output is an investigation draft for human review; and only synthetic/anonymous data is used. The workstation is tuned for roughly 1,000 rows, desktop UI was tested at 1440×950 and 1024×768, and review/Copilot state is session-scoped without authentication or production deployment. See the Russian [`README.md`](README.md) for full details, screenshots, methodology and the Russian documentation navigation.

**Team Shubarkudyk**

- **Zhetibayev Arsen** — Team Captain
- **Aslanuly Sultanbi** — Team Member

Repository: [github.com/juliuscaesar100usd/trace-lite](https://github.com/juliuscaesar100usd/trace-lite)

---

<p align="center"><b>Follow the money. Reveal the network. Protect the people.</b></p>
