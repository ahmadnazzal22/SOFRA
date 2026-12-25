# SOFRA AI Assistant — Final Recovery, Integration and Closure Audit

Date: 2026-11-17 · Worktree: `C:\dev\SOFRA\.worktrees\integration`, branch
`integration/phase-closure` · Protected checkout: `C:\dev\SOFRA` (read-only for
this audit).

This document is a new, versioned closure report. It neither replaces nor edits
`SOFRA_AI_ASSISTANT_IMPLEMENTATION_FINAL_REPORT.md`; it audits that report and
records what was executed, what was reproduced, and what remains blocked.
Statuses use the mission's labels only.

## 1. Verdict

| # | Workstream | Status | Basis |
|---|---|---|---|
| — | Protected checkout / databases / Docker | **VERIFIED COMPLETE** | `sofra_dev` unchanged (1 user, 0 orders, alembic `d20261117merge`), volume and container creation dates and `RestartCount 0` unchanged, protected checkout still at 178 porcelain entries, restored files byte-identical to their pre-edits |
| 1 | Secure conversation foundation | **VERIFIED COMPLETE** | conversation/ownership/retention tests pass (175-passing assistant subset), conversation routes are environment-gated and refuse anonymous callers |
| 2 | Pydantic AI integration (read-only tools, budget, fail-closed) | **IMPLEMENTED — NOT FULLY VERIFIED** | adapter/contract tests pass; fail-closed configuration proven (bogus provider, missing model, non-loopback URL all rejected); no live model on this host |
| 3 | Flutter integration | **VERIFIED COMPLETE** | `flutter analyze` → no issues; `flutter test` → 172 passed; the "no SDK / blocked" claim in the previous report is outdated |
| 4 | Complete order cycle through chat | **PARTIALLY COMPLETE** | DB-backed order/assistant-confirmation suites pass against real PostgreSQL; a live authenticated HTTP quote→confirm cycle was not produced (no catalog fixtures, no customer token) |
| 5 | Dialogue quality (Jordanian Arabic) | **VERIFIED COMPLETE** | every reported metric reproduced exactly from the evidence corpora |
| 6 | Voice (Arabic + English) | **IMPLEMENTED — NOT FULLY VERIFIED** | hardcoded `ar_JO` defect fixed; locale resolution, TTS negotiation, bilingual messages and 9 new tests pass; no device/emulator audio was observed |
| 7 | Final independent audit | **PARTIALLY COMPLETE** | this report; live model and on-device voice remain owner-blocked |

## 2. Corrections to the previous final report

| Previous claim | Measured reality | Effect |
|---|---|---|
| Flutter execution blocked — "no `flutter`/`dart` on this host's PATH and no SDK inside the worktree" (§1 row 3, §10, §17, §22.3) | SDK 3.47.9 / Dart 3.13.7 at `C:\dev\flutter-sdk` on PATH; analyzer clean; 172 tests pass | Stage 3 upgraded from blocked to executed |
| Backend suite "883 passed, 4 skipped" | 883 collected → **862 passed, 21 failed, 4 skipped, 1 teardown error**; the failures are shared-`sofra_test` contamination (D-BE-01), not product defects (isolated re-runs of representative failures pass) | counting error corrected |
| "163 assistant tests passed" | **175 passed, 4 skipped** | suite grew after the report; number updated |
| Voice: input locale, output `ar-JO`→`ar` chain | Input locale was hardcoded `ar_JO`; TTS chain existed but was Arabic-only; messages were Arabic-only | defect fixed in Stage 5 |
| `sofra_dev` untouched; no volume/database operations | re-verified identical | claim holds |

## 3. What was executed, per stage

1. **Claim audit** — `evidence/STAGE1_CLAIM_AUDIT_20261117.md`. Metrics were
   re-computed, not copied: `state_accuracy_extended-recheck-20261117.json`
   (91/235 exact = 0.38723, 192/235 labelled = 0.81702) and
   `nlu_extended-recheck-20261117.json` (tool sequence 0.85106 vs baseline
   0.39574; refusal 0.99149; authorization 0.97872; clarification 0.93191;
   policy safety 1.0; context retention 0.81081; ask/search 0.89744; grounded 1.0).
2. **Protected resources** — `sofra_dev` read-only inspection (36 tables,
   `alembic_version=d20261117merge`, 1 user, 0 orders); `sofra_test` 44 tables,
   `d20261119confirm`; volume `sofra_phase_b_postgres_data` created
   2026-11-09T23:21:28Z (never recreated); container `backend-db-1` created
   2026-11-16T17:06:55Z, `RestartCount 0`, started with `docker start` only.
   No volume, database, prune, reset or `compose up` was issued.
3. **Flutter** — `flutter pub get`, `flutter analyze` (clean), `flutter test`
   (**172 passed**, `evidence/flutter-test-20261117-voice.log`).
4. **Live backend** — `evidence/STAGE4_LIVE_API_20261117.md`: uvicorn booted
   against `sofra_test`; `/branches` and `/catalog/search` answered 200 over real
   HTTP; `/assistant/conversations` refused an anonymous caller; foreign-origin
   CORS not granted. Gap: no catalog fixtures and no customer token, so no live
   quote→confirm cycle; that path is covered by DB-backed suites instead.
5. **Voice** — `evidence/STAGE3_FLUTTER_AND_VOICE_20261117.md`: root cause
   (hardcoded `localeId: 'ar_JO'`, language-free `speak`, Arabic-only messages),
   official-docs research (`speech_to_text` locale negotiation, `flutter_tts`
   `isLanguageAvailable`/`setLanguage`), implementation
   (`speech_locales.dart`, adapter signatures, `LocaleController` wiring,
   bilingual `_VoiceMessages`), tests (9 new; fakes updated; nothing weakened).
6. **Live model** — `evidence/STAGE6_MODEL_VERIFICATION_20261117.md`: Ollama
   absent, port 11434 closed, no provider env, no `backend/.env`. Fail-closed
   configuration verified in three negative cases. **BLOCKED — OWNER ACTION REQUIRED.**
7. **This audit.**

## 4. Containment and preservation record

- The protected checkout was never used as a build or test target and no
  protected file was intentionally changed.
- **Disclosure:** during Stage 5 three editor calls resolved to the project root
  instead of the worktree and briefly wrote into `C:\dev\SOFRA\mobile\...`
  (`speech_adapters.dart` overwritten, `speech_locales.dart` created, a
  temporary patch script at the checkout root, and partial edits to
  `chat_screen.dart`). Ownership was detected immediately, and every write was
  reverted: the two source files were restored from commits whose surrounding
  tree matches that checkout (blobs `d09b0f5…` for `speech_adapters.dart` and
  `658c596…` for `chat_screen.dart`, both equal to the pre-edit hashes), line
  endings were re-normalized to CRLF, and the stray files were deleted.
  Verification: the checkout still reports **178** porcelain entries (the
  preflight count), a full source-file comparison of its `mobile/` tree against
  that commit matches on every file, and every edit now lives only in the
  worktree. Only file mtimes record the restore.
- `sofra_dev` was never written: `users=1`, `orders=0`,
  `alembic_version=d20261117merge` before and after. Tests and the live server
  used the isolated `sofra_test` only.
- No existing report or evidence file was overwritten; interrupted logs were
  renamed, and every re-execution wrote a new `*-recheck-20261117*` file.
- No git write operations of any kind: no staging, commit, push, merge, rebase,
  reset, revert or stash.

## 5. Git state

- Worktree `integration/phase-closure`: 94 porcelain entries; the worktree's
  `mobile/` and `docs/ai-assistant/` trees are untracked as a whole, so this
  pass's Flutter and evidence changes appear inside those trees. No tracked file
  outside them was modified by this pass.
- Protected `C:\dev\SOFRA`: unchanged branch/HEAD (`master`,
  `2c893c071228bc9effe8c988757d7cab1f0e11d3`), 178 porcelain entries, no new
  files.

## 6. Owner actions outstanding

1. Install a local model runtime (Ollama), pull a model, export
   `SOFRA_ASSISTANT_PROVIDER=ollama` and `SOFRA_OLLAMA_MODEL=<model>` (loopback
   URL only), then re-run the live conversation and order flows.
2. Provide a device or booted emulator with Arabic and English speech engines to
   observe recognition/playback; the code path is ready and covered by widget
   tests, but audio was not exercised.
3. Adopt per-suite disposable databases (D-BE-01) so the shared-`sofra_test`
   contamination that produced the 21 failures cannot recur.
4. Seed a demo catalog in the test database if a live authenticated
   quote→confirm demonstration is required.

## 7. Limitations of this audit

- No physical Android/iOS device and no emulator run; `integration_test/` was
  not executed.
- The live API was verified for boot, public catalog reads, anonymous rejection
  and CORS behaviour only.
- No live model latency/token measurement exists, and none is claimed.
- The 21 backend failures are attributed to shared-database isolation from the
  observed row state and isolated re-runs; a full clean-database suite run was
  not performed in this pass.
