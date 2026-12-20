#!/usr/bin/env bash
# Drives the on-device courier location checks (integration_test) on a booted
# Android emulator: installs the app, grants the location permission, injects
# positions in Zarqa, moves the app to the background and back, and records a
# battery snapshot. It never uses mock positions inside the app: the positions
# come from the emulator's own location provider.
#
# Usage:
#   tool/android_field_checks.sh [serial]
#
# A physical device can run the same test, but positions cannot be injected;
# record the real route instead (see docs/android_field_test.md).
set -uo pipefail

SERIAL="${1:-emulator-5554}"
SDK_ROOT="${ANDROID_SDK_ROOT:-${LOCALAPPDATA:-$HOME/AppData/Local}/Android/Sdk}"
ADB="$SDK_ROOT/platform-tools/adb.exe"
PACKAGE="com.sofra.sofra_client"
LOG="build/android_field_checks.log"
BATTERY_LOG="build/android_battery.txt"
TEST="integration_test/courier_location_test.dart"

if [ ! -x "$ADB" ]; then
  echo "adb not found at $ADB" >&2
  exit 1
fi
if [ "$("$ADB" -s "$SERIAL" get-state 2>/dev/null)" != "device" ]; then
  echo "no device/emulator '$SERIAL' (try: emulator -avd <name>)" >&2
  exit 1
fi
if ! "$ADB" -s "$SERIAL" shell getprop ro.kernel.qemu | grep -q 1; then
  echo "warning: $SERIAL is not an emulator; positions cannot be injected." >&2
fi

mkdir -p build
: >"$LOG"

step() { printf '\n== %s ==\n' "$1"; }

step "Preparing device"
"$ADB" -s "$SERIAL" wait-for-device
"$ADB" -s "$SERIAL" shell input keyevent 224 >/dev/null 2>&1 || true   # wake
"$ADB" -s "$SERIAL" shell wm dismiss-keyguard >/dev/null 2>&1 || true
"$ADB" -s "$SERIAL" shell cmd location set-location-enabled true >/dev/null 2>&1 || true
"$ADB" -s "$SERIAL" shell svc wifi enable >/dev/null 2>&1 || true
"$ADB" -s "$SERIAL" shell svc data enable >/dev/null 2>&1 || true

# This AVD's fused provider refuses injected positions ("blocked - too close /
# too fast") and then delivers nothing to the app, so the check only passes on
# the LocationManager path. Disable Play services for the run and restore it on
# exit; SOFRA_KEEP_GMS=1 skips this when the fused path is what you want to see.
GMS_DISABLED=""
if [ "${SOFRA_KEEP_GMS:-0}" != "1" ] && \
  "$ADB" -s "$SERIAL" shell pm list packages -e 2>/dev/null \
  | grep -qx "package:com.google.android.gms"; then
  step "Disabling Google Play services for the run (fused blocks injected fixes)"
  "$ADB" -s "$SERIAL" shell pm disable-user --user 0 com.google.android.gms \
    >/dev/null 2>&1 && GMS_DISABLED="com.google.android.gms"
fi
restore_gms() {
  if [ -n "$GMS_DISABLED" ]; then
    "$ADB" -s "$SERIAL" shell pm enable --user 0 "$GMS_DISABLED" \
      >/dev/null 2>&1 || true
  fi
}
trap restore_gms EXIT

step "Building and installing"
flutter build apk --debug || exit 1
"$ADB" -s "$SERIAL" install -r build/app/outputs/flutter-apk/app-debug.apk || exit 1
# `install` can report Success before PackageManager has published the package;
# granting too early fails with "package not found" and the test then runs
# without permission, so wait for the package to be visible.
for _ in $(seq 1 30); do
  if "$ADB" -s "$SERIAL" shell pm list packages "$PACKAGE" | grep -q "$PACKAGE"; then
    break
  fi
  sleep 1
done
if ! "$ADB" -s "$SERIAL" shell pm list packages "$PACKAGE" | grep -q "$PACKAGE"; then
  echo "install did not register $PACKAGE" >&2
  exit 1
fi
# Pre-grant so the OS dialog cannot block the automated run. The test still
# asserts that the permission is actually held.
"$ADB" -s "$SERIAL" shell pm grant "$PACKAGE" android.permission.ACCESS_FINE_LOCATION \
  || "$ADB" -s "$SERIAL" shell appops set "$PACKAGE" android:fine_location allow
"$ADB" -s "$SERIAL" shell pm grant "$PACKAGE" android.permission.ACCESS_COARSE_LOCATION \
  >/dev/null 2>&1 || true
if ! "$ADB" -s "$SERIAL" shell dumpsys package "$PACKAGE" \
  | grep -q "ACCESS_FINE_LOCATION: granted=true"; then
  echo "location permission was not granted to $PACKAGE" >&2
  exit 1
fi
# Position injection. `emu geo fix` is ignored by this AVD's GNSS backend, so a
# mock test provider is used instead: it feeds the real LocationManager, not the
# app, and therefore still exercises the real plugin path.
"$ADB" -s "$SERIAL" shell appops set 2000 android:mock_location allow >/dev/null 2>&1 || true
"$ADB" -s "$SERIAL" shell cmd location providers add-test-provider gps \
  --supportsAltitude --supportsSpeed >/dev/null 2>&1 || true
"$ADB" -s "$SERIAL" shell cmd location providers set-test-provider-enabled gps true \
  >/dev/null 2>&1 || true
"$ADB" -s "$SERIAL" shell dumpsys battery reset >/dev/null 2>&1 || true
"$ADB" -s "$SERIAL" shell dumpsys batterystats --reset >/dev/null 2>&1 || true

step "Running $TEST"
flutter test "$TEST" -d "$SERIAL" >"$LOG" 2>&1 &
TEST_PID=$!

# Zarqa test route: five points around 32.0728N 36.0880E, ~150 m apart.
POINTS_LON=(36.0880 36.0895 36.0910 36.0925 36.0940)
POINTS_LAT=(32.0728 32.0735 32.0742 32.0749 32.0756)
INDEX=0
INJECTED=0
BACKGROUND_SENT=0
FOREGROUND_SENT=0

while kill -0 "$TEST_PID" 2>/dev/null; do
  LON="${POINTS_LON[$((INDEX % ${#POINTS_LON[@]}))]}"
  LAT="${POINTS_LAT[$((INDEX % ${#POINTS_LAT[@]}))]}"
  if "$ADB" -s "$SERIAL" shell cmd location providers set-test-provider-location gps \
    --location "$LAT,$LON" --accuracy 5 >/dev/null 2>&1; then
    INJECTED=$((INJECTED + 1))
  elif "$ADB" -s "$SERIAL" emu geo fix "$LON" "$LAT" >/dev/null 2>&1; then
    INJECTED=$((INJECTED + 1))
  fi
  INDEX=$((INDEX + 1))

  if [ "$BACKGROUND_SENT" -eq 0 ] && grep -q "SOFRA_READY_FOR_BACKGROUND" "$LOG"; then
    step "Sending the app to the background (HOME)"
    "$ADB" -s "$SERIAL" shell input keyevent 3 >/dev/null 2>&1
    BACKGROUND_SENT=1
  fi
  if [ "$FOREGROUND_SENT" -eq 0 ] && grep -q "SOFRA_READY_FOR_FOREGROUND" "$LOG"; then
    step "Bringing the app back to the foreground"
    "$ADB" -s "$SERIAL" shell monkey -p "$PACKAGE" -c android.intent.category.LAUNCHER 1 \
      >/dev/null 2>&1 || "$ADB" -s "$SERIAL" shell am start -n "$PACKAGE/.MainActivity" >/dev/null 2>&1
    FOREGROUND_SENT=1
  fi
  # 10 s, not 2 s: Android's fused provider throttles "too fast" deliveries, so
  # a faster loop would starve the app of fixes instead of feeding it.
  sleep 10
done

wait "$TEST_PID"
STATUS=$?

step "Battery snapshot"
"$ADB" -s "$SERIAL" shell dumpsys batterystats --charged "$PACKAGE" >"$BATTERY_LOG" 2>&1 || true
grep -E "Uid u0a.*$PACKAGE|Capacity|Screen on" "$BATTERY_LOG" | head -20 || true

step "Result"
printf 'injected positions: %s\n' "$INJECTED"
if grep -q "All tests passed!" "$LOG"; then
  echo "PASS: on-device checks passed (see $LOG)"
else
  echo "FAIL: see $LOG"
fi
exit "$STATUS"
