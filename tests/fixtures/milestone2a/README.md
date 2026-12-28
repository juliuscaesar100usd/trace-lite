# Milestone 2A Verified Regression Fixtures

These files are **tracked, self-contained regression fixtures** for the verified Milestone 2A analytical baseline. They are copied/extracted verbatim from the genuine Milestone 2A handover outputs produced before Milestone 2B/3; they were **not** regenerated from the current implementation.

Organizer dataset provenance: `transactions.csv` at repository root, SHA-256 `f57d66c7ef8f2e77e64d79e9f879df2b64f2c5d379cda4788beb7a5a9ce6ef98` (1,000 transactions, 205 accounts, synthetic/anonymous; organizer ground-truth fraud labels are withheld from participants).

## Files and checksums

| Fixture file | SHA-256 | Provenance |
|---|---|---|
| `final_results.csv` | `3ed35b6895d7afcef27b5d86de6e6d1ebb2a57645b8041e8f499f6b99dcbfe66` | Byte-identical copy of the genuine verified Milestone 2A final results artifact / official `results.csv` (1,000 rows, exact two columns); archival development handover is not a runtime dependency. |
| `patterns.json` | `0951da6e2dbad3e3e1b6fc495f38988b6dfe11d58bdf78bb3708de0b02a31418` | Byte-identical copy of the genuine verified Milestone 2A 31-pattern baseline artifact; archival development handover is not a runtime dependency. |
| `accounts_analysis.csv` | `4cf61d143c1b7531665767330432ebd063ffe0329927e97cf7289d6e8ce56bd0` | Compact canonical account-score fixture (205 rows) extracted verbatim from the genuine verified Milestone 2A final account analysis artifact (original SHA-256 `965ad3971cc577f7a33598b2482f664e38768dca1aaacdd5024804699d5a50fb`, 336,807 bytes); archival development handover is not a runtime dependency. Columns: `account, risk_score, risk_level, primary_role, account_roles, potential_intermediary, incoming_count, outgoing_count, triggered_features, pattern_ids`; no values were recomputed. |

Expected Milestone 2A baseline distribution: transactions 42 High / 66 Medium / 892 Low; accounts 12 High / 30 Medium / 163 Low; 15 linear chains; 29 potential intermediaries; 31 patterns; 116 unique pattern transactions.

Tests load these fixtures through repository-relative paths (`tests/fixtures/milestone2a/`) and do not depend on ignored handover directories or absolute local filesystem paths.
