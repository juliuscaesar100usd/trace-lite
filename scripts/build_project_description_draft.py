"""Generate the factual 3-page project description draft (Release Candidate 1).

Team-specific fields are explicit placeholders for the team to complete.
No fabricated names, URLs, metrics or live-LLM claims are included.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.report_service import _MinimalPDF


def build() -> bytes:
    pdf = _MinimalPDF()
    pdf.line("TRACE Lite — Release Candidate 1 Project Description (DRAFT)")
    pdf.line("Case 2 — TRACE Lite | Hackathon submission supporting document")
    pdf.line("Team members: [TO BE COMPLETED BY TEAM]")
    pdf.line("Public GitHub repository: [TO BE COMPLETED BY TEAM]")
    pdf.line("Demonstration video: [TO BE COMPLETED BY TEAM <= 3 minutes; must demonstrate CSV upload]")
    pdf.line("")

    def section(title: str, lines: list[str]) -> None:
        pdf.heading(title)
        for ln in lines:
            pdf.line(ln)

    section(
        "1. Problem and objective",
        [
            "Financial investigators need explainable decision support that separates suspicious patterns from proof, preserves human judgment, and remains reproducible without participant access to organizer fraud labels.",
            "TRACE Lite is a deterministic financial transaction investigation workstation: CSV upload/validation, behavioral and temporal network pattern detection, canonical 0-100 risk scores (not probabilities of fraud), evidence-grounded explanations, interactive topology/timeline investigation, optional grounded AI drafting, human review queue and analyst reports.",
        ],
    )
    section(
        "2. Dataset provenance and verified results",
        [
            "Organizer dataset: transactions.csv at repository root (synthetic/anonymous; organizer ground-truth fraud labels are withheld from participants), 1,000 rows, 205 accounts, 52,570,190 KZT.",
            "Organizer SHA-256: f57d66c7ef8f2e77e64d79e9f879df2b64f2c5d379cda4788beb7a5a9ce6ef98.",
            "Official results.csv: exact two columns transaction_id,risk_score; 1,000 organizer IDs; integer scores 0-100; byte-for-byte reproducible from canonical default pipeline.",
            "Official results.csv SHA-256: 3ed35b6895d7afcef27b5d86de6e6d1ebb2a57645b8041e8f499f6b99dcbfe66.",
            "Transaction risk distribution: 42 High / 66 Medium / 892 Low; Account risk distribution: 12 High / 30 Medium / 163 Low.",
            "29 potential intermediaries; 15 linear chains; 31 patterns (linear 15, circular 2, aggregation 2, split 4, repeated-transfer 3, coordinated-amount 2, takeover-burst 3); 116 unique transactions participating in patterns.",
            "Optional community detection (structural context only; does not imply guilt or alter scores): 15 Louvain communities, modularity 0.747734, seed 42, resolution 1.0.",
        ],
    )
    section(
        "3. Architecture",
        [
            "CSV ingestion/validation/normalization -> base transaction features + chronological bounded FIFO monetary matching -> base account features -> behavioral patterns -> graph metrics (pure-Python weighted PageRank) -> temporal network patterns -> evidence aggregation -> final transaction scores -> final account indicators/scores -> account roles -> deterministic explanations -> risk-colored graph -> pattern ranking/overlap + linear chain view + optional communities -> canonical AnalysisResult.",
            "Canonical AnalysisResult feeds Streamlit pages, official results export, investigation evidence packets, copilot grounding, review queue and report export. No component computes independent scores.",
            "Default scoring: evidence_family method, family_decay=0.50. Raw contribution = weight x severity; within each evidence family effective = raw x 0.50^rank; score = half-up round(min(100, sum effective)). Largest two transaction weights 34+32=66<70; account weights 38+30=68<70. Thresholds: Low 0-39, Medium 40-69, High 70-100. Milestone 2B/3 preserve Milestone 2A scores/patterns/results exactly.",
        ],
    )
    section(
        "4. Original analytical innovations",
        [
            "Layering amount similarity: adjacent chronological hop amount relative difference <=10% within 24h; distinct from forwarded value share.",
            "Coordinated fan-in: >=3 distinct non-self senders to receiver in trailing 24h; captures collection/smurfing hypotheses.",
            "Behavioral patterns: repeated same-pair near-identical transfers (+ round-amount structuring), coordinated multi-sender amount similarity, nighttime takeover-like burst to new recipients.",
            "Temporal network layer: linear flows (chronological hops, amount ratio bounds), circular flows (timed amount-consistent cycles length 3-6), aggregation (FIFO-matched multi-sender inflows funding consolidated outflow), split-flow reconstruction (matched inflow distributed to multiple recipients).",
            "Unified pattern schema with IDs, accounts, tx IDs, directed relations, timestamps, amounts, duration, consistency, strength (evidence-match quality, not probability of fraud), roles, explanation, limitations and overlap. Account roles: source, intermediary, collection, distribution, circular, destination, exposure (exposure capped <=4 points; neighbour risk never independently drives High).",
        ],
    )
    section(
        "5. Release Candidate 1: copilot, workspace, review and reports",
        [
            "Official export protection: root results.csv/data/processed only replaced by verified organizer checksum + default config + explicit intent (--publish-official or UI confirmation) + canonical validation + atomic replace; sample/arbitrary uploads/custom configs cannot overwrite official artifacts.",
            "Canonical read-only evidence service: bounded deterministic packets/queries for transactions/accounts/patterns/chains/communities with provenance references, contributions, roles, timelines, limitations and alternative explanations.",
            "AI Investigation Copilot: OpenAI-compatible/DeepSeek adapter using stdlib HTTP; opt-in consent; minimized evidence only; untrusted-data prompt separation; strict JSON schema/citation/ID/score/claim validation; no score modification; deterministic fallback labelled 'Evidence-based automated summary — no external AI service used.'",
            "Live LLM verification status: not verified live because no LLM_API_KEY was available; no live response is claimed or fabricated. Mocked provider tests and browser-tested provider-failure fallback are verified.",
            "Interactive workspace: topology figures for all seven pattern types, filters, chronological evidence timelines, cross-links, overlap/unique-transaction disclosure, community graph (structural only; not a fraud network; does not imply guilt).",
            "Human review queue: session-scoped fingerprint-isolated workflow (To review / Under review / Review completed), notes, CSV/JSON export; never alters scores or implies guilt.",
            "Analyst reports: CSV and dependency-free PDF with branding, subject, provenance, canonical score, reasons, raw/effective contributions, transactions, accounts/roles, patterns/limitations/overlap, chronology, alternatives, limitations and human-review disclaimer; optional verified AI draft only appended when grounded.",
        ],
    )
    section(
        "6. Strongest actual pattern examples (organizer dataset)",
        [
            "Circular flow PAT-CIR-002: ACC0188 -> ACC0007 -> ACC0018 -> ACC0005 -> ACC0188; transactions T000755, T000758, T000762, T000768; observed transfer amounts decreased by approximately 1% per hop (214,000 -> 207,700 KZT; retention 97.1%, duration ~240.6 min). Pattern risk 96, strength 0.94; overlaps linear pattern PAT-LIN-010.",
            "Circular flow PAT-CIR-001: ACC0071 -> ACC0144 -> ACC0066 -> ACC0071; T000367, T000380, T000381; observed amounts changed 250,000 -> 245,000 KZT (retention 98%, ~283 min); overlaps PAT-LIN-001.",
            "Aggregation PAT-AGG-002: ACC0089 hub with 7 FIFO-matched senders (matched 206,500 KZT of 309,600 KZT outflow; coverage 67%); collection role; account 59 Medium; allocation hypothesis, not proof of provenance.",
            "Aggregation PAT-AGG-001: ACC0126 hub with 10 matched senders (243,500 KZT matched / 273,600 KZT outflow; coverage 89%); account 63 Medium.",
            "Split flow PAT-SPL-004: 900,000 KZT T000803 into ACC0223 split to 3 recipients (outflows 268,000 / 295,000 / 310,000 KZT); overlaps PAT-LIN-012/013/014; hub ACC0223 85 High (distribution).",
            "Repeated/structuring: PAT-REP-001 (ACC0210->ACC0205, 6 transfers ~49.7-49.9k KZT), PAT-REP-002 (ACC0080->ACC0090, 5 ~99.3-99.9k), PAT-REP-003 (ACC0090->ACC0199, 5 ~49.3-49.9k).",
            "Coordinated amount collection PAT-CAM-001/CAM-002 into ACC0058 (multiple 5,000 KZT transfers from distinct senders; collection role; account 55 Medium); takeover-like bursts PAT-TOB-001/002/003 (ACC0078, ACC0076, ACC0188: 5 transfers in ~11-15 min at 03:xx to new recipients).",
            "High examples: T000619 100 High linked PAT-LIN-007; ACC0005 87 High circular/intermediary roles, linked PAT-CIR-002/PAT-LIN-010.",
        ],
    )
    section(
        "7. Testing, validation and clean release",
        [
            "Automated suite: 102 tests passed locally; regression tests use tracked self-contained fixtures under tests/fixtures/milestone2a/ sourced from the genuine verified Milestone 2A baseline (no ignored handover dependency).",
            "Clean release reproduction: fresh Python 3.12.3 virtual environment installed solely from requirements.txt gave 102 tests passed in 58.70 s, submission validator PASS 15/15, and browser smoke 9/9 (0 page/console errors); organizer/official checksums unchanged (exact commands/results in FINAL_RELEASE_REPORT.md).",
            "Submission validator: PASS 15/15 (organizer checksum, official results schema/IDs/integers/checksum/canonical equality, required source files, README, requirements, no credential files, processed summary).",
            "M2A synthetic validation 20/20 scenarios pass (synthetic validation is not organizer-dataset accuracy); M2B adversarial diagnostics document 7 ambiguity scenarios (merchant collections, installments, payroll, circular settlement/refund, sparse history, overlapping hub patterns) without recalibrating production scores.",
            "Browser QA: 26 passed, 1 skipped (live LLM unavailable without key), 0 failed; 0 page/console errors; 19 development screenshots; primary 1440x950 + narrower 1024x768. Critical workflows include explicit CSV upload, invalid upload handling, default organizer metrics, investigation, pattern graphs, timeline, community view, deterministic copilot fallback/follow-up, provider-failure fallback, review queue, reports, official results download checksum and export lock.",
        ],
    )
    section(
        "8. Ethics, limitations and human control",
        [
            "Risk scores are not probabilities of fraud; detected patterns are investigation hypotheses, not proof of fraud, guilt, fund provenance or account control. Organizer ground-truth fraud labels are withheld from participants; no accuracy, precision or recall metric is claimed.",
            "FIFO matching is a bounded allocation hypothesis; legitimate merchant collections, installments, payroll, circular settlement/refunds and treasury consolidation can resemble patterns. Human review is mandatory. Community membership does not imply guilt.",
            "AI output is an optional investigation draft only; canonical scores/evidence are rendered directly from local data; AI cannot modify scores, files or trigger actions; no secrets logged/exported.",
            "Remaining human/team tasks: complete placeholders above with team/repo/video details, publish public repository, record <=3 minute demo video explicitly demonstrating CSV upload (plus investigation workflow), optionally verify live LLM with a real key, finalize PDF <=5 pages and submit before deadline.",
        ],
    )
    section(
        "9. Demonstration sequence (<= 3 minutes) and supporting evidence",
        [
            "0:00-0:20 Launch app; show organizer default metrics (1,000 tx, 205 accounts, 42 High/66 Medium/892 Low tx, 31 patterns, 15 communities), ethics banner, and explicitly demonstrate CSV upload through sidebar uploader (valid upload feedback, then return to organizer dataset).",
            "0:20-0:50 Transaction Analysis: search T000619; show 100/100, structured raw/effective contribution breakdown, PAT-LIN-007, reasons; mark for review; download CSV/PDF report.",
            "0:50-1:20 Account ACC0005: 87/100 circular/intermediary roles, PAT-CIR-002/PAT-LIN-010; open Copilot; generate deterministic brief (no key label), show canonical score preserved, findings/limitations/alternatives; ask suggested follow-up.",
            "1:20-2:00 Network Analysis: 1/2-hop neighborhood; pattern topology linear/circular/aggregation/split; chronological timeline; community view with structural-only disclaimer.",
            "2:00-2:30 Review Queue status/note/export; Export page CURRENT & VALID results download checksum; uploaded sample cannot overwrite official root.",
            "2:30-2:55 Release readiness: --publish-official command, tests/validator/clean release evidence, limitations/ethics, honest live-LLM unverified statement.",
            "Supporting evidence: FINAL_RELEASE_REPORT.md, submission/DEMO_VIDEO_SCRIPT.md, submission/SUBMISSION_CHECKLIST.md, README and docs/ (screenshots were captured in development QA and are not required runtime dependencies).",
        ],
    )
    return pdf.build()


def main() -> None:
    out = ROOT / "submission" / "TRACE_LITE_PROJECT_DESCRIPTION_DRAFT.pdf"
    data = build()
    pages = len(re.findall(rb"/Type /Page\b", data))
    assert pages <= 5, f"Draft PDF must be <=5 pages, got {pages}"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    print(f"Wrote {out} ({len(data)} bytes, {pages} pages)")


if __name__ == "__main__":
    main()
