# Real-Device GPS Validation Checklist (Courier App)

Repeatable acceptance checklist for validating courier GPS behaviour on a
physical Android device. **Status: BLOCKED until a physical device is
supplied** — emulator evidence already covers the same flows with
injected fixes (`adb emu geo fix`); this sheet closes the hardware gap.

## Prerequisites (owner-provided)

- [ ] Physical Android device with USB debugging enabled
      (`adb devices` shows it as `device`, not `unauthorized`).
- [ ] Signed release APK installed (built from the verified commit).
- [ ] A courier test account on the target backend (username/password
      supplied by the owner; never shared in tickets or screenshots).
- [ ] Two seeded ready orders offered to that courier (store operator
      assigns them, or the ephemeral harness pattern on staging).

## Procedure

1. **Permissions:** reject location permission on first launch → app must
   explain and offer retry/system-settings path; then grant
   "While using the app" → tracking controls become available.
2. **Foreground tracking:** accept an offer, confirm pickup, smooth the
   stop-verification gate, tap "start sending location", then move along
   a short real route. Server must receive periodic fixes (20m filter):
   verify on the order tracking view / backend tracking payload.
3. **Accuracy:** at customer and branch points, verify distance/ETA
   values are computed from real coordinates (not stale/simulated
   values) and the safe-stop gate behaves at the destination.
4. **Network loss:** enable airplane mode mid-trip → reporting pauses
   without crashing the trip; disable airplane mode → reporting resumes
   and queued/latest state reconciles (no duplicate delivery possible).
5. **Recovery:** close and reopen the app mid-trip → the active trip and
   its tracking state are restored; re-login after token expiry (120s
   access TTL) must not lose the trip.
6. **Delivery completion:** complete the delivery at the destination;
   confirm the final state, event history, and loyalty/finance side
   effects on the backend. Then run the failed-delivery path on the
   second offer (reason selection + note) and confirm review routing.
7. **Battery/OEM behaviour matrix (document per device):** screen lock
   for 2 minutes (foreground tracking pauses by design), battery-saver
   on/off, and one low/mid-range device pass. Record device model,
   Android version, and any OEM kills.

## Pass criteria

- All steps complete with real fixes server-side (no emulator injection).
- No crash, no duplicate delivery, no lost trip across restart/re-login.
- Background/locked-screen tracking remains **out of scope** unless the
  owner approves the separate permission + foreground-service +
  Play-declaration work item (Section 12 of the production runbook).
