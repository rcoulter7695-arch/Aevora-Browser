#!/usr/bin/env bash
# Copyright © 2026 Randall Coulter — GPL-3.0
# Install Aevora's privileged VPN helper. No firewall rules are added here.
set -euo pipefail
if [ "$(id -u)" -ne 0 ]; then
  echo "Run this installer with administrator rights (sudo or pkexec)." >&2
  exit 1
fi
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
for f in aevora-vpn-helper.py aevora-vpn-worker.py uninstall-aevora-vpn.sh; do
  [ -f "$here/$f" ] || { echo "Missing $here/$f" >&2; exit 1; }
done
for tool in ip wg nft sysctl; do
  command -v "$tool" >/dev/null 2>&1 || {
    echo "Missing required tool: $tool. Install wireguard-tools, iproute2 and nftables." >&2
    exit 1
  }
done
install -d -o root -g root -m 0755 /usr/local/libexec
install -o root -g root -m 0755 "$here/aevora-vpn-helper.py" /usr/local/libexec/aevora-vpn-helper
install -o root -g root -m 0644 "$here/aevora-vpn-worker.py" /usr/local/libexec/aevora-vpn-worker.py
install -o root -g root -m 0755 "$here/uninstall-aevora-vpn.sh" /usr/local/libexec/aevora-vpn-uninstall.sh
echo "Installed /usr/local/libexec/aevora-vpn-helper and aevora-vpn-worker.py."
echo "No firewall rules were added. Aevora asks for approval before activating protection."
echo "Remove later with: sudo /usr/local/libexec/aevora-vpn-uninstall.sh"
