#!/usr/bin/env bash
# Copyright © 2026 Randall Coulter — GPL-3.0
# Install or safely upgrade Aevora's isolated RiseupVPN helper and its
# root-owned Python 3.12 + libtorrent worker runtime. No firewall rules are
# added here.
set -euo pipefail
if [ "$(id -u)" -ne 0 ]; then
  echo "Run this installer with administrator rights (sudo or pkexec)." >&2
  exit 1
fi
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
for f in aevora-riseup-helper.py aevora-vpn-worker.py uninstall-aevora-riseup.sh; do
  [ -f "$here/$f" ] || { echo "Missing $here/$f" >&2; exit 1; }
done
runtime_stage="$here/aevora-worker-runtime"
for f in bin/python3.12 lib/libpython3.12.so.1.0 lib/python3.12/os.py; do
  [ -f "$runtime_stage/$f" ] || { echo "Missing worker runtime file: $runtime_stage/$f" >&2; exit 1; }
done
[ -x "$runtime_stage/bin/python3.12" ] || { echo "Worker Python runtime is not executable." >&2; exit 1; }
[ -d "$runtime_stage/lib/python3.12" ] || { echo "Worker Python standard library is missing." >&2; exit 1; }
[ -d "$runtime_stage/app/libtorrent" ] || { echo "Worker libtorrent module is missing." >&2; exit 1; }
if ! find "$runtime_stage/app/libtorrent" -maxdepth 1 -type f -name '*.so' -print -quit | grep -q .; then
  echo "Worker libtorrent shared library is missing." >&2
  exit 1
fi
# Only regular files and directories are allowed in the staged runtime.
if find "$runtime_stage" ! -type d ! -type f -print -quit | grep -q .; then
  echo "Worker runtime staging contains unsupported files or links." >&2
  exit 1
fi
for tool in ip nft sysctl python3; do
  command -v "$tool" >/dev/null 2>&1 || {
    echo "Missing required tool: $tool. Install iproute2, nftables and Python 3." >&2
    exit 1
  }
done

runtime_dir=/usr/local/libexec/aevora-worker-runtime
runtime_tmp=""
script_tmp=""
cleanup_temps() {
  [ -z "$runtime_tmp" ] || rm -rf "$runtime_tmp"
  [ -z "$script_tmp" ] || rm -f "$script_tmp"
}
trap cleanup_temps EXIT

install -d -o root -g root -m 0755 /usr/local/libexec
runtime_tmp="$(mktemp -d /usr/local/libexec/.aevora-worker-runtime.XXXXXX)"
chmod 0700 "$runtime_tmp"
cp -R "$runtime_stage/." "$runtime_tmp/"
chown -R root:root "$runtime_tmp"
find "$runtime_tmp" -type d -exec chmod 0755 {} +
find "$runtime_tmp" -type f -exec chmod 0644 {} +
chmod 0755 "$runtime_tmp/bin/python3.12"
runtime_old=""
if [ -e "$runtime_dir" ] || [ -L "$runtime_dir" ]; then
  runtime_old="/usr/local/libexec/.aevora-worker-runtime.old.$$"
  rm -rf "$runtime_old"
  mv "$runtime_dir" "$runtime_old"
fi
if ! mv "$runtime_tmp" "$runtime_dir"; then
  [ -z "$runtime_old" ] || mv "$runtime_old" "$runtime_dir"
  echo "Could not install the worker runtime." >&2
  exit 1
fi
runtime_tmp=""
[ -z "$runtime_old" ] || rm -rf "$runtime_old"

install_atomic() {
  local source="$1" target="$2" mode="$3"
  script_tmp="${target}.new.$$"
  install -o root -g root -m "$mode" "$source" "$script_tmp"
  mv -f "$script_tmp" "$target"
  script_tmp=""
}
# Worker script first, helper last: an interrupted upgrade never leaves a new
# helper pointing at an old worker or a missing runtime.
install_atomic "$here/aevora-vpn-worker.py" /usr/local/libexec/aevora-vpn-worker.py 0644
install_atomic "$here/uninstall-aevora-riseup.sh" /usr/local/libexec/aevora-riseup-uninstall.sh 0755
install_atomic "$here/aevora-riseup-helper.py" /usr/local/libexec/aevora-riseup-helper 0755
echo "Installed or upgraded /usr/local/libexec/aevora-riseup-helper, aevora-vpn-worker.py and the root-owned worker runtime."
echo "No firewall rules were added. Aevora creates an isolated namespace only when you start protected torrents."
echo "Remove later with: sudo /usr/local/libexec/aevora-riseup-uninstall.sh"
