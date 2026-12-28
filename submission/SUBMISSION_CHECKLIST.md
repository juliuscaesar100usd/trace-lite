# TRACE Lite — Final Submission Checklist (Human/Team Completion)

## Locally verified (no action needed unless re-running)
- [x] Organizer dataset at repository root `transactions.csv` (SHA-256 `f57d66c7…ce6ef98`).
- [x] Official `results.csv` exact 2 columns, 1,000 organizer IDs, integer 0–100, canonical equality, SHA-256 `3ed35b68…bfe66`.
- [x] Working app source + README + requirements tested versions.
- [x] 102 passing automated tests; 20/20 M2A validation scenarios; 7 M2B adversarial diagnostics; 26 browser QA checks passed + 1 skipped (live LLM, no key) / 0 errors / 0 page/console errors; 19 screenshots.
- [x] `scripts/validate_submission.py` PASS 15/15.
- [x] Clean release candidate verified from fresh Python 3.12.3 virtual environment: 102 tests passed in 58.70 s, submission validator PASS 15/15, browser smoke 9/9 (0 page/console errors), checksums unchanged; regression fixtures included under `tests/fixtures/milestone2a/` (see `FINAL_RELEASE_REPORT.md`).
- [x] Draft factual PDF project description + demo script (team fields left as placeholders).

## Required human/team actions before portal submission
- [ ] Fill team member names/roles in `submission/TRACE_LITE_PROJECT_DESCRIPTION_DRAFT.pdf` (or source regeneration), README/handover if desired; verify ≤5 pages.
- [ ] Create/confirm public GitHub repository containing production source, `transactions.csv`, `results.csv`, README, requirements, tests/docs (do not commit `.venv`, `.env`, secrets, handover zips unless desired; `.gitignore` prepared). Preserve existing git history; no force-push. Add repository URL to README/PDF/script.
- [ ] Record actual ≤3-minute screen demo following `submission/DEMO_VIDEO_SCRIPT.md`; **explicitly demonstrate CSV upload in the video** (not only automatic organizer loading); verify duration ≤180s and no secrets shown; upload/link per organizers’ instructions. Do not fabricate a video.
- [ ] If organizers request a presentation deck, create from `FINAL_RELEASE_REPORT.md` and `submission/`; not required by supplied case.
- [ ] Optional live LLM smoke test (only if a real API key is available): set env secrets, run Copilot with consent on verified organizer synthetic data, verify provider output label/grounding; otherwise keep the honest “live LLM unverified; deterministic fallback verified” statement.
- [ ] Submit before December 29, 2026 23:59 Kazakhstan time.
