#!/usr/bin/env bash
# Build and sign the Aevora 1.0.0 RC15 production Android APK.
# The keystore password is read from the local terminal. It is never written
# to disk, logs, shell history or the repository.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

KEY="${AEVORA_KEY:-$HOME/.local/share/aevora-signing/android-release.p12}"
EXPECTED_SHA256="7bb5e99047346d2a436c0bd12b8bc8a798283981a73540bbc20441a7de22035d"
APK="../v130/Aevora-1.0.0-rc15-Android.apk"

fail(){ echo "Error: $*" >&2; exit 1; }

[ -f "$KEY" ] || fail "Missing production keystore: $KEY"
[ -f android-35/android.jar ] || fail "Missing Android Platform 35 in android-35/"
[ -x android-15/apksigner ] || fail "Missing Android Build Tools 35 in android-15/"
[ -t 0 ] || fail "Run this script in a local terminal so the password prompt is hidden."

printf 'Keystore password: '
IFS= read -rsp '' AEVORA_KEY_PASS
printf '\n'
[ -n "$AEVORA_KEY_PASS" ] || fail "No password entered."
export AEVORA_KEY_PASS
trap 'unset AEVORA_KEY_PASS' EXIT

bash make.sh

CERTS="$(android-15/apksigner verify --verbose --print-certs "$APK")"
printf '%s\n' "$CERTS"
DIGEST="$(printf '%s\n' "$CERTS" | sed -n 's/^Signer #1 certificate SHA-256 digest: //p' | head -1)"
[ "$DIGEST" = "$EXPECTED_SHA256" ] || fail "Signer certificate mismatch. Got: $DIGEST"

BADGING="$(android-15/aapt dump badging "$APK")"
printf '%s\n' "$BADGING" | head -8
printf '%s\n' "$BADGING" | grep -q "^package: name='org.aevora.browser' versionCode='34' versionName='1.0.0-rc15'" || fail "Unexpected package, versionCode or versionName."
printf '%s\n' "$BADGING" | grep -q "^application-label:'Aevora'" || fail "Unexpected application label."
if printf '%s\n' "$BADGING" | grep -q "^application-label-.*Testing\|^application-label-.*Preview"; then
    fail "Unexpected testing or preview label."
fi

echo
echo "Signed production APK verified: $APK"
sha256sum "$APK"
