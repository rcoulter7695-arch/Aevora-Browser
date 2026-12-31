#!/usr/bin/env bash
# Copyright © 2026 Randall Coulter — GPL-3.0
# Remove Aevora's VPN helper and all network resources it created.
set -euo pipefail
if [ "$(id -u)" -ne 0 ]; then
  echo "Run this uninstaller with administrator rights." >&2
  exit 1
fi
if [ -x /usr/local/libexec/aevora-vpn-helper ]; then
  /usr/local/libexec/aevora-vpn-helper down || true
fi
# Fixed resources owned by Aevora's helper only.
if command -v ip >/dev/null 2>&1; then
  ip netns del aevora-torrents 2>/dev/null || true
  ip link del aevvh0 2>/dev/null || true
fi
if command -v nft >/dev/null 2>&1; then
  nft delete table inet aevora_vpn 2>/dev/null || true
fi
rm -rf /etc/netns/aevora-torrents /run/aevora-vpn
rm -f /usr/local/libexec/aevora-vpn-helper
if [ ! -x /usr/local/libexec/aevora-riseup-helper ]; then
  rm -f /usr/local/libexec/aevora-vpn-worker.py
  rm -rf /usr/local/libexec/aevora-worker-runtime
fi
rm -f -- "$0"
echo "Aevora VPN helper and its firewall/network resources were removed."
