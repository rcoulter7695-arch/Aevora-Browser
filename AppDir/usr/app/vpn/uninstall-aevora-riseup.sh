#!/usr/bin/env bash
# Copyright © 2026 Randall Coulter — GPL-3.0
# Remove Aevora's isolated RiseupVPN helper and its tagged network resources.
set -euo pipefail
if [ "$(id -u)" -ne 0 ]; then
  echo "Run this uninstaller with administrator rights." >&2
  exit 1
fi
if [ -x /usr/local/libexec/aevora-riseup-helper ]; then
  /usr/local/libexec/aevora-riseup-helper down || true
fi
# Fixed resources owned by Aevora's isolated RiseupVPN helper only.
if command -v nft >/dev/null 2>&1; then
  nft delete table inet aevora_riseup 2>/dev/null || true
fi
if command -v ip >/dev/null 2>&1; then
  if ip netns list 2>/dev/null | grep -q '^aevora-riseup '; then
    ip netns del aevora-riseup 2>/dev/null || true
  fi
  if ip link show aevrh0 >/dev/null 2>&1; then
    ip link del aevrh0 2>/dev/null || true
  fi
fi
rm -rf /etc/netns/aevora-riseup /run/aevora-riseup
rm -f /usr/local/libexec/aevora-riseup-helper
# The torrent worker is shared with the WireGuard helper; keep it if that helper remains.
if [ ! -x /usr/local/libexec/aevora-vpn-helper ]; then
  rm -f /usr/local/libexec/aevora-vpn-worker.py
  rm -rf /usr/local/libexec/aevora-worker-runtime
fi
rm -f -- "$0"
echo "Aevora isolated RiseupVPN helper and its network resources were removed."
