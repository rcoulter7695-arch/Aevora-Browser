#!/usr/bin/env bash
# Build and verify the Aevora 1.0.0 RC16 AppImage on Linux x86_64.
# Target: EndeavourOS (Arch-based) or another Linux x86_64 host with glibc 2.34+.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"
OUT_DIR="${OUT_DIR:-$ROOT/../v130}"
WORK="${WORK:-$ROOT/.linux-build}"
OUT="$OUT_DIR/Aevora-1.0.0-rc16-x86_64.AppImage"

PBS_URL="https://github.com/astral-sh/python-build-standalone/releases/download/20250409/cpython-3.12.10%2B20250409-x86_64-unknown-linux-gnu-install_only.tar.gz"
PBS_SHA="e9cf6f7da499a4400ba30ae1da8f7ef25ce97827bd8c1084717aa05438035186"
RUNTIME_URL="https://github.com/AppImage/type2-runtime/releases/download/20251108/runtime-x86_64"
RUNTIME_SHA="2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d"

fail(){ echo "Error: $*" >&2; exit 1; }
need(){
    command -v "$1" >/dev/null 2>&1 || fail "Missing command '$1'. Install: $2"
}

[ "$(uname -s)" = Linux ] || fail "Run this script on Linux."
[ "$(uname -m)" = x86_64 ] || fail "This script builds the x86_64 AppImage."
[ "$(id -u)" -ne 0 ] || fail "Run as a regular user, not root. Chromium sandboxing needs a regular account."

PACMAN="sudo pacman -S --needed base-devel curl tar squashfs-tools fuse2 python"
need curl "$PACMAN"
need tar "$PACMAN"
need sha256sum "$PACMAN"
need mksquashfs "$PACMAN"
need unsquashfs "$PACMAN"
need python3 "$PACMAN"
mksquashfs -help-comp ALL 2>&1 | grep -qw zstd || fail "mksquashfs has no zstd support. Reinstall squashfs-tools: $PACMAN"

python3 sync_sources.py --check || fail "Source copies are stale. Run: python3 sync_sources.py"

mkdir -p "$WORK" "$OUT_DIR"

download(){
    local url="$1" out="$2" want="$3"
    if [ -f "$out" ] && [ "$(sha256sum "$out" | cut -d' ' -f1)" = "$want" ]; then
        echo "Using cached $(basename "$out")"
        return
    fi
    echo "Downloading $(basename "$out")"
    rm -f "$out.part"
    curl -fL --retry 3 --retry-delay 2 -o "$out.part" "$url"
    local got
    got="$(sha256sum "$out.part" | cut -d' ' -f1)"
    if [ "$got" != "$want" ]; then
        rm -f "$out.part"
        fail "Checksum mismatch for $url (got $got)"
    fi
    mv "$out.part" "$out"
}

download "$RUNTIME_URL" "$WORK/runtime" "$RUNTIME_SHA"
download "$PBS_URL" "$WORK/python.tar.gz" "$PBS_SHA"

echo "Staging AppDir"
rm -rf "$WORK/AppDir" "$WORK/verify" "$WORK/py"
cp -a "$ROOT/AppDir" "$WORK/AppDir"
find "$WORK/AppDir" -type d -name __pycache__ -prune -exec rm -rf {} +
mkdir -p "$WORK/py"
tar -xzf "$WORK/python.tar.gz" -C "$WORK/py"
[ -x "$WORK/py/python/bin/python3.12" ] || fail "Standalone Python archive did not contain bin/python3.12"
cp -a "$WORK/py/python/." "$WORK/AppDir/usr/"
chmod +x "$WORK/AppDir/AppRun"
PY="$WORK/AppDir/usr/bin/python3.12"
[ -x "$PY" ] || fail "Packaged interpreter is missing: $PY"

echo "Installing pinned Linux requirements"
"$PY" -m pip --version >/dev/null 2>&1 || "$PY" -m ensurepip --upgrade >/dev/null
"$PY" -m pip install --no-cache-dir --disable-pip-version-check \
    --target "$WORK/AppDir/usr/app" -r "$ROOT/requirements-linux.txt"
find "$WORK/AppDir" -type d -name __pycache__ -prune -exec rm -rf {} +

echo "Building AppImage"
cp "$WORK/runtime" "$OUT"
OFFSET="$(stat -c%s "$WORK/runtime")"
mksquashfs "$WORK/AppDir" "$OUT" -offset "$OFFSET" -noappend -all-root \
    -comp zstd -Xcompression-level 5 -processors "${BUILD_JOBS:-4}" -no-progress \
    > "$WORK/image.log"
dd if="$WORK/runtime" of="$OUT" conv=notrunc status=none
chmod +x "$OUT"

echo "Verifying packaged files"
python3 - "$OUT" <<'PYEOF'
import sys
with open(sys.argv[1],'rb') as f:
    if f.read(4)!=b'\x7fELF':
        raise SystemExit('Output is not an ELF AppImage')
PYEOF
rm -rf "$WORK/verify"
unsquashfs -o "$OFFSET" -d "$WORK/verify" -no-progress "$OUT" >/dev/null
for required in \
    AppRun aegis.desktop aegis.png \
    usr/bin/python3.12 usr/lib/libpython3.12.so.1.0 usr/lib/python3.12/os.py \
    usr/app/launch.py usr/app/aegis.py usr/app/filters.txt \
    usr/app/printing.py usr/app/vpn.py usr/app/privado_app.py usr/app/riseup_app.py usr/app/passwords.py \
    usr/app/vpn/aevora-vpn-helper.py usr/app/vpn/aevora-vpn-worker.py \
    usr/app/vpn/install-aevora-vpn.sh usr/app/vpn/uninstall-aevora-vpn.sh \
    usr/app/vpn/aevora-riseup-helper.py usr/app/vpn/install-aevora-riseup.sh \
    usr/app/vpn/uninstall-aevora-riseup.sh \
    usr/app/pypdf/__init__.py usr/app/pypdfium2/__init__.py \
    usr/app/consent.js usr/app/youtube.js usr/app/scriptlets.js usr/app/install_linux.py \
    usr/app/download_shield.py usr/app/malware_hashes.txt usr/app/download_blocklist.txt \
    usr/app/PyQt6/Qt6/libexec/QtWebEngineProcess \
    usr/app/PyQt6/Qt6/plugins/platforms/libqxcb.so
do
    [ -e "$WORK/verify/$required" ] || fail "Missing packaged file: $required"
done
[ -d "$WORK/verify/usr/app/adblock" ] || fail "Missing packaged module: adblock"
ls "$WORK/verify/usr/app"/libtorrent*.so >/dev/null 2>&1 || ls "$WORK/verify/usr/app"/libtorrent/*.so >/dev/null 2>&1 || fail "Missing packaged module: libtorrent"
for source in aegis.py printing.py vpn.py privado_app.py riseup_app.py passwords.py transfers.py download_shield.py; do
    cmp "$WORK/verify/usr/app/$source" "$ROOT/desktop/$source" || fail "Packaged $source does not match desktop/$source"
done

echo "Running packaged offscreen self-test"
selftest_ok=0
for attempt in 1 2 3; do
    TEST_HOME="$(mktemp -d)"
    if HOME="$TEST_HOME" QT_QPA_PLATFORM=offscreen "$OUT" --appimage-extract-and-run --self-test; then
        selftest_ok=1
        rm -rf "$TEST_HOME"
        break
    fi
    rm -rf "$TEST_HOME"
    echo "Packaged self-test attempt $attempt failed; retrying ($attempt/3)." >&2
done
if [ "$selftest_ok" -ne 1 ]; then
    fail "Packaged self-test failed. See output above. Install fuse2 or use --appimage-extract-and-run."
fi

echo
echo "Build and verification passed."
echo "AppImage: $OUT"
echo "Launch:   $OUT"
echo "Self-test: HOME=\$(mktemp -d) QT_QPA_PLATFORM=offscreen $OUT --appimage-extract-and-run --self-test"
sha256sum "$OUT"
