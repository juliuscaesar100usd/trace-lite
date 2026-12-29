# TRACE Lite — Final Submission Checklist (Human/Team Completion)

## Locally verified (no action needed unless re-running)
- [x] Organizer dataset at repository root `transactions.csv` (SHA-256 `f57d66c7…ce6ef98`).
- [x] Official `results.csv` exact 2 columns, 1,000 organizer IDs, integer 0–100, canonical equality, SHA-256 `3ed35b68…bfe66`.
- [x] Working app source + premium Russian `README.md` (team Shubarkudyk; Zhetibayev Arsen — капитан, Aslanuly Sultanbi — участник) + original `assets/banner.svg` + optimized genuine screenshots in `assets/screenshots/` + requirements tested versions.
- [x] Lightweight GitHub Actions workflow `.github/workflows/ci.yml` (Python 3.12.3, dependency install, pytest, submission validator; no LLM credentials). Local equivalent commands verified; GitHub-hosted run is not claimed as passed before actual execution.
- [x] 102 passing automated tests; 20/20 M2A validation scenarios; 7 M2B adversarial diagnostics; 26 browser QA checks passed + 1 skipped (live LLM, no key) / 0 errors / 0 page/console errors; 19 development screenshots.
- [x] `scripts/validate_submission.py` PASS 15/15, including presentation assets/docs checks.
- [x] Clean release candidate verified from fresh Python 3.12.3 virtual environment: 102 tests passed in 58.70 s, submission validator PASS 15/15, browser smoke 9/9 (0 page/console errors), checksums unchanged; regression fixtures included under `tests/fixtures/milestone2a/` (see `FINAL_RELEASE_REPORT.md`).
- [x] Private GitHub repository `https://github.com/juliuscaesar100usd/trace-lite` created with preserved Git history and clean release commit(s); public visibility switch is a deliberate human decision.
- [x] Draft factual PDF project description + demo script (PDF draft fields still require team completion).

## Required human/team actions before portal submission
- [ ] Fill remaining team member/video fields in `submission/TRACE_LITE_PROJECT_DESCRIPTION_DRAFT.pdf` (or source regeneration) as needed; verify ≤5 pages and do not label the unfinished draft as final.
- [ ] Review repository diff and switch `https://github.com/juliuscaesar100usd/trace-lite` to public when ready (`gh repo edit juliuscaesar100usd/trace-lite --visibility public`), confirm no secrets/venv/handover archives are published, and preserve Git history (no force-push). Verify the public URL in the submission portal.
- [ ] Record actual ≤3-minute screen demo following `submission/DEMO_VIDEO_SCRIPT.md`; **explicitly demonstrate CSV upload in the video** (not only automatic organizer loading); verify duration ≤180s and no secrets shown; upload/link per organizers’ instructions. Do not fabricate a video; do not add a fabricated video link to the README.
- [ ] If organizers request a presentation deck, create from the README/docs/`submission/` materials; not required by supplied case.
- [ ] Optional live LLM smoke test (only if a real API key is available): set env secrets, run Copilot with consent on verified organizer synthetic data, verify provider output label/grounding; otherwise keep the honest “live LLM unverified; deterministic fallback verified” statement.
- [ ] Submit before December 29, 2026 23:59 Kazakhstan time.
