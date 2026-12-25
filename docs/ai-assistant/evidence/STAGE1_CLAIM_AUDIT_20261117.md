# Stage 1 — Audit of the reconstructed final report (2026-11-17)

Target: `docs/ai-assistant/SOFRA_AI_ASSISTANT_IMPLEMENTATION_FINAL_REPORT.md`
(548 lines) and the evidence JSON it cites. Nothing here overwrites existing
material; every re-execution wrote a new `*-recheck-20261117*` file.

Environment: Windows host, Flutter SDK `C:\dev\flutter-sdk`
(Flutter 3.47.9 / Dart 3.13.7) on PATH, Python 3.14.7 at
`backend/.venv`, PostgreSQL 29.9.2 container `backend-db-1` on
`127.0.0.1:55432`.

## Verdicts

| # | Claim in the report | Re-execution | Verdict |
|---|---|---|---|
| A | §1 row 3 and §22.3: Flutter execution **blocked**, "no `flutter`/`dart` on this host's PATH and no SDK inside the worktree" (§22.3, also §10 line 170, §17 line 258) | `flutter --version` → 3.47.9 / Dart 3.13.7; `flutter analyze` → "No issues found!"; `flutter test` → **172 passed** | **Unsupported by this host** — the SDK is installed and on PATH; the blocker statement is outdated |
| B | §1 row 3 status: "Code verified by inspection; Flutter execution blocked (no SDK)" | see A | **Outdated** (should read: verified by execution) |
| C | §22/§5: full backend suite "883 passed, 4 skipped" | `pytest -q -rs` on the canonical `sofra_test` DSN → **862 passed, 21 failed, 4 skipped, 1 teardown error** in 530 s (`backend-suite-20261117-recovery-run2.log`); 862 + 21 = 883 = the report's "passed" total | **Incorrect as stated** — the number is the suite total, not the pass count |
| D | Report text: "163 assistant tests passed" | same 12 assistant test files → **175 passed, 4 skipped** (`flutter`-independent; see Stage 3 evidence) | **Outdated** (suite grew after the report was written) |
| E | §11/§22: extended-corpus conversation-state metrics — 235 turns, 91 exact (0.38723), 192 labelled (0.81702) | `scripts.diagnose_assistant_state` re-run → identical 91/235 and 192/235 (`state_accuracy_extended-recheck-20261117.json`) | **Supported (reproduced)** |
| F | §11/§22: NLU metrics — tool sequence 0.85106 (baseline 0.39574), refusal 0.99149, authorization 0.97872, clarification 0.93191, policy safety 1.0, context retention 0.81081, ask/search 0.89744, grounded 1.0 | `scripts.evaluate_assistant_nlu` re-run → every value identical (`nlu_extended-recheck-20261117.json`) | **Supported (reproduced)** |
| G | §22.6: voice — input uses `speech_to_text`, output "tries `ar-JO`, falls back to `ar`", text chat survives voice failure | Re-read of the code: TTS did try `ar-JO` → `ar`, but **speech input hardcoded `localeId: 'ar_JO'`** and the UI ran Arabic-only messages regardless of the app language; English had no voice path at all | **Partially correct** — the output chain was real, the locale-independence claim was not; fixed in Stage 5 |
| H | §22.2/§22.7: live model verification blocked (no Ollama/provider) | `ollama` absent, port 11434 closed, no `SOFRA_OLLAMA_MODEL`/`SOFRA_ASSISTANT_PROVIDER`, no `backend/.env` | **Supported (still blocked — owner action)** |
| I | §12: protected resources untouched — `sofra_dev` at alembic `d20261117merge`, 1 user, 0 orders; no volume/database deleted or recreated | Re-inspected: `sofra_dev` = 36 tables, `alembic_version=d20261117merge`, `users=1`, `orders=0`; volume `sofra_phase_b_postgres_data` created 2026-11-09T23:21:28Z; container `backend-db-1` created 2026-11-16T17:06:55Z, RestartCount 0 | **Supported** |
| J | §5/§22.7: `sofra_test` at alembic `d20261119confirm`, 44 tables | re-inspected: 44 tables, `d20261119confirm` | **Supported** |

## Notes on claim C (suite failures)

The 21 failures are not product regressions; they are the shared-database
isolation defect the earlier audit already logged as **D-BE-01**:

- `tests/test_mfa_lifecycle.py::test_expired_login_challenge_is_rejected_without_issuing_a_session`
  asserts the *global* `refresh_sessions` table is empty
  (`assert db_session.scalar(select(RefreshSession.id)) is None`), while the
  `db_session` fixture only rolls back its own transaction. `sofra_test`
  currently holds one committed row (`created_at 2026-11-17 15:30:54Z`) left by
  a committing test in the same run.
- Isolated re-run: `test_order_snapshot_survives_a_branch_price_change` and
  `test_create_order_http_endpoint_uses_real_test_database_transaction` **pass**;
  the MFA assertion still fails while that pre-existing row is present.
- A teardown error (`test_refresh_concurrency.py::refresh_race_env`) is a
  `TimeoutError` on the pg8000 socket during the audit purge, also DB-state
  related.
- The 9+9 clustered failures under `test_multi_branch_*` / `test_orders_integration`
  are order/catalog fixtures colliding with rows committed by earlier tests in
  the same shared database.

Conclusion: reporting "883 passed" was a counting error; the honest statement is
"883 collected: 862 passed, 21 failed on shared-DB contamination, 4 skipped",
with the fix being per-suite disposable databases (D-BE-01).
