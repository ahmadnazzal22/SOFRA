#!/usr/bin/env bash
# Verify that the SOFRA Android release artifacts are signed with the owner's
# upload key and not with the Android debug key.
#
# Usage:
#   mobile/tool/verify_release_signing.sh [app-release.aab] [app-release.apk]
#
# Defaults point at the Flutter build output. Requires the Android SDK build
# tools (apksigner) and a JDK (jarsigner) on PATH.

set -euo pipefail

AAB="${1:-build/app/outputs/bundle/release/app-release.aab}"
APK="${2:-build/app/outputs/flutter-apk/app-release.apk}"

fail() {
  echo "FAIL: $*" >&2
  exit 1
}

find_apksigner() {
  if command -v apksigner > /dev/null 2>&1; then
    command -v apksigner
    return
  fi
  local sdk="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-$HOME/Android/Sdk}}"
  if [ -d "$sdk/build-tools" ]; then
    find "$sdk/build-tools" -name apksigner | sort -V | tail -1
  fi
}

[ -f "$AAB" ] || fail "app bundle not found: $AAB"
[ -f "$APK" ] || fail "APK not found: $APK"

APKSIGNER="$(find_apksigner)"
[ -n "$APKSIGNER" ] || fail "apksigner not found; set ANDROID_HOME or add build-tools to PATH"

apk_certs="$("$APKSIGNER" verify --print-certs "$APK")"
echo "== APK =="
echo "$apk_certs"

echo "== AAB =="
aab_output="$(jarsigner -verify -verbose -certs "$AAB")"
echo "$aab_output" | grep -i "jar verified" > /dev/null \
  || fail "jarsigner did not verify the app bundle"

for output in "$apk_certs" "$aab_output"; do
  if echo "$output" | grep -qi "CN=Android Debug"; then
    fail "artifact is debug-signed and must not be distributed"
  fi
done

echo "OK: both artifacts are signed with a non-debug key."
echo "Compare the certificate SHA-256 above with the Play Console upload key."
