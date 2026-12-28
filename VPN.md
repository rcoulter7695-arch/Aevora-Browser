# Torrent VPN protection in RC16

Updated: 2026-12-28

RC16 adds provider-independent WireGuard torrent protection on Linux x86-64.
Aevora accepts a validated WireGuard configuration from any compatible
provider, creates a dedicated kill-switched network namespace for the torrent
worker, and never routes the browser or changes an existing Proton VPN app.
Normal (unprotected) torrents require an explicit Unprotected mode confirmation
and are never a silent fallback.

## What RC16 implements

- **Provider-independent WireGuard import.** `desktop/vpn.py` and the root
  helper use one strict parser that accepts only a single-peer WireGuard
  `[Interface]`/`[Peer]` configuration with known keys/options. PreUp/PostUp,
  PostDown, unknown sections/options, extra peers and malformed values are
  rejected. Provider names are shown for Proton VPN, hide.me, PrivadoVPN,
  Windscribe, Mullvad, IVPN, AirVPN and other compatible providers.
- **Proton plan safeguards.** Proton VPN Free is always blocked for P2P.
  Any other Proton configuration stays blocked until the user explicitly
  confirms a paid P2P-capable plan (Plus/Unlimited). Aevora cannot verify a
  Proton subscription without account credentials; the provider server still
  enforces the plan. Other providers are not affected by Proton checks.
- **Protected mode (default).** A torrent or magnet link in protected mode
  starts the VPN protection first. If the VPN config is missing, blocked,
  declined, unauthenticated or disconnected, the torrent does not start.
  If protection is lost while torrents are active, the worker is stopped and
  the torrents are paused. Only torrents that were running before the loss are
  resumed after protection is restored; resuming while unprotected is refused.
- **Explicit Unprotected mode.** A separate mode with a confirmation dialog
  allows normal torrent transfers without a VPN. It is visually distinct and
  never selected automatically.
- **Auto-connect and auto-disconnect.** Protected torrents connect the VPN
  automatically. A user option can disconnect the VPN after the last torrent
  finishes.
- **No interference with other VPN apps.** Aevora does not stop, modify or
  route through the Proton VPN app. Its helper only owns the fixed resources
  `aevora-torrents` netns, `aevvh0`/`aevvn0` veth pair, `aevwg0` WireGuard
  interface, `/etc/netns/aevora-torrents` DNS override, `/run/aevora-vpn`
  and nftables tables `inet aevora_vpn` (host) and `inet aevora_guard`
  (namespace).

## Privileged helper and network isolation

Files: `vpn/aevora-vpn-helper.py`, `vpn/aevora-vpn-worker.py`,
`vpn/install-aevora-vpn.sh`, `vpn/uninstall-aevora-vpn.sh`.

1. The user imports a WireGuard config. It is validated on the desktop and
   stored in the OS credential store when available (Secret Service or KWallet
   on Linux, DPAPI on Windows); otherwise it stays in memory for that session
   only and is never written to QSettings/disk.
2. Aevora asks for approval before installing the root helper or activating
   protection (`pkexec` / administrator authorization). No firewall rule is
   installed by `install-aevora-vpn.sh` itself.
3. The root daemon receives only one validated configuration at activation. It
   resolves the single endpoint IPv4 address, then creates:
   - netns `aevora-torrents` with veth `aevvn0` and default route via the host;
   - veth `aevvh0` on the host with only an IPv4 `/30` transit link;
   - host nftables table `inet aevora_vpn` that permits forwarding/NAT for
     the single validated endpoint's UDP port only (WireGuard traffic);
   - namespace nftables table `inet aevora_guard`: output is allowed only to
     the WireGuard interface and to the endpoint address/port over the veth;
     everything else, including direct physical traffic and DNS when the
     tunnel is down, is dropped with reject rules;
   - WireGuard interface `aevwg0` with the imported config, IPv4 address,
     MTU and default route; IPv6 is disabled in the namespace (`disable_ipv6`
     sysctls) and IPv6 addresses are not configured;
   - per-namespace `/etc/netns/aevora-torrents/resolv.conf` using the config's
     DNS servers (or `1.1.1.1` when absent), reachable only through the tunnel.
4. The helper forks the torrent worker, joins the namespace, drops groups and
   switches to the browser user's UID/GID, and execs `aevora-vpn-worker.py`
   with a minimal environment. The worker refuses root and binds libtorrent
   to the tunnel IPv4 address with UTP, LSD, UPnP and NAT-PMP off.
5. The worker communicates with Aevora over a local UNIX socket (newline JSON)
   for add/status/pause/resume/limits/files/prioritize/remove/shutdown. No
   network socket is opened for control.
6. A root helper control socket accepts only status, down and reconnect
   requests. The helper checks the WireGuard handshake age (240 s limit),
   restarts/rebuilds protection when needed and stops/recreates resources.
   On stop it removes the namespace, veth, nftables tables, DNS override,
   config copies and restores `net.ipv4.ip_forward` if it changed it.
7. The helper never executes a shell, hooks or provider scripts. It invokes
   fixed network tools with argument lists (`ip`, `wg`, `nft`, `sysctl`) and
   fixed resource names. The helper verifies the browser client PID/start time
   before accepting activation. IPv4 forwarding is enabled only while active
   and restored on stop.

Install/uninstall:

```sh
sudo ./vpn/install-aevora-vpn.sh
sudo /usr/local/libexec/aevora-vpn-uninstall.sh
```

`aevora-vpn-uninstall.sh` stops the helper, deletes the fixed namespace,
veth, nftables tables, `/etc/netns/aevora-torrents`, `/run/aevora-vpn` and
the installed helper/worker/uninstaller files. `vpn/uninstall-aevora-vpn.sh`
in the source tree is the same removal script.

## Provider investigation for free P2P (2026-12-28)

The goal was a legitimate free provider that officially permits P2P and offers
an official integration method (static WireGuard/OpenVPN profile or a
supported daemon/API) that can run inside Aevora's isolated torrent namespace
without bypassing plan restrictions or using untrusted public servers.

| Provider | Free plan and official integration | Free P2P evidence | RC16 decision |
| --- | --- | --- | --- |
| Proton VPN | Free has no P2P; WireGuard configs are paid. | Official P2P restriction; RC15/known Proton policy. | Block Proton Free; require paid-plan confirmation for Proton configs. Generic WireGuard works for a paid P2P plan. |
| hide.me | Official help: WireGuard is available in free apps as dynamic per-session configuration; static WireGuard and `.ovpn` configs are Premium-only. Official Linux CLI exists for account login, but it manages a dynamic tunnel/account session, not a static config for an isolated namespace. | Official help says standard servers support P2P and streaming servers do not, but does not clearly confirm free-plan P2P or a free third-party export path; independent reviews/tests report free P2P blocked. | No automatic free integration. A hide.me paid static WireGuard config is accepted by the generic importer; free dynamic app/CLI is not imported or emulated. |
| PrivadoVPN | Official support: manual WireGuard/OpenVPN config generator is Premium-only; Free users can use WireGuard/OpenVPN only through the PrivadoVPN app. Free plan is 10 GB/month with 12 cities. | Official plan page does not confirm P2P on Free; third-party reviews report P2P works on Free servers, but there is no official free config export. | No automatic free integration. A Premium-generated static config is accepted and clearly labeled; Aevora does not extract credentials from or automate the Privado app. |
| Windscribe | Official help: WireGuard configs are available only to paid accounts. | Official help: P2P is disabled on free servers. | Blocked for free; paid/static configs are accepted by the generic importer with a provider note. |
| Mullvad, IVPN, AirVPN | Paid providers with official WireGuard configs. | Paid plans. | Accepted via generic WireGuard import. |
| Other reputable providers reviewed | No verified official free WireGuard/OpenVPN config export with confirmed P2P and a supported third-party integration path was found. | Not verified. | Not used. Aevora does not use untrusted public VPN servers. |

Official sources checked:

- https://hide.me/en/help/does-hide-me-work-with-any-wireguard-client
- https://hide.me/en/blog/wireguard-static-configuration-now-available-to-premium-users/
- https://hide.me/en/help/where-can-i-download-openvpn-configuration-files
- https://hide.me/en/help/what-is-the-difference-between-free-and-paid-account
- https://hide.me/en/help/differences-between-hide-me-vpn-streaming-standard-and-multihop-servers
- https://support.privadovpn.com/kb/article/1130-how-to-generate-a-wireguard-or-openvpn-configuration-file-for-manual-setups
- https://support.privadovpn.com/kb/article/875-what-is-the-difference-between-the-free-and-paid-vpn-plans
- https://www.privadovpn.com/free-vpn
- https://windscribe.com/knowledge-base/articles/where-do-i-access-my-wireguard-configs
- https://windscribe.com/knowledge-base/articles/does-windscribe-allow-peer-to-peer-p2p-traffic

### Result and documented limitation

**No free provider currently offers an official free static WireGuard/OpenVPN
configuration (or supported third-party API) that both permits P2P and can be
verified for Aevora's isolated-namespace design.** The free options that
exist are app/account-managed dynamic tunnels (hide.me, PrivadoVPN) or block
P2P (Proton Free, Windscribe Free). Aevora therefore does **not** ship an
automatic free VPN provider, does not bypass subscription restrictions, and
does not use untrusted public VPN servers. Torrents remain blocked in the
default protected mode until the user imports a valid WireGuard config from a
provider/plan that officially permits P2P, or explicitly chooses Unprotected
mode. Paid Proton P2P configs, hide.me/PrivadoVPN/Windscribe paid static
configs and other compatible WireGuard providers work without code changes.

### OpenVPN compatibility investigation

OpenVPN was investigated for providers that only offer `.ovpn` profiles.

- hide.me Free: OpenVPN only inside native apps; `.ovpn` files are Premium-only.
- PrivadoVPN Free: OpenVPN only inside the app; manual `.ovpn` generator is Premium-only.
- No investigated free P2P-capable provider offers a free official `.ovpn`
  profile for third-party clients.
- Adding OpenVPN would require bundling/validating the OpenVPN binary and
  managing `.ovpn` credentials/certs in the root helper. It was deferred
  rather than adding an untested second privileged parser.

RC16 therefore **does not support OpenVPN**. Importing an `.ovpn` file is
rejected with an explicit message that points to this document; it is not
silently accepted or weakened. Compatible WireGuard providers are supported
now.

## Leak and kill-switch verification

`vpn/netns_leak_test.py` runs in an unprivileged user+network namespace
(`unshare -Urn`) with a local WireGuard test peer and nftables, and verifies:

- tunnel TCP/DNS works through the WireGuard interface;
- direct physical IPv4 and direct DNS are blocked;
- DNS through the tunnel works;
- IPv6 is blocked and the namespace has no global IPv6 addresses;
- with the tunnel down, direct traffic, DNS and tunnel traffic are blocked
  (fail-closed kill switch).

All 10 checks passed on 2026-12-28. `vpn/worker_test.py` separately exercises
the isolated libtorrent worker RPC through the local UNIX socket. The root
helper daemon, `pkexec` approval, live firewall rules on the host and a live
Proton paid session were **not** activated on the build host because root
helper/firewall approval was not granted. Automated helper/controller tests
use fake helpers; live activation, disconnect/reconnect and IPv4 forwarding
restoration require administrator-approved manual testing.

## Limits and manual checks

- Linux only for protected torrents in RC16. Windows installer includes the
  VPN UI module but protected mode is blocked on Windows with a clear message
  ("Torrent VPN protection is Linux-only in RC16"); Unprotected mode is the
  explicit alternative.
- Aevora cannot verify a provider account's plan; provider servers enforce
  it. The Proton paid checkbox is a user confirmation, not an account check.
- The helper needs `wireguard-tools`, `iproute2` and `nftables` on the host.
  Root helper installation and firewall changes require user approval.
- No free-provider automatic setup; no OpenVPN; no live free-provider test.
- The helper allows only the endpoint IP resolved at activation; if a provider
  rotates the endpoint address, protection reconnects and re-resolves only
  through the helper's fixed flow. DNS changes require stopping/restarting.
- Same-user malware or a compromised user account can read the worker socket
  or OS credential store while the user is logged in; this protects against
  traffic leaks and copied vault/config files, not a fully compromised desktop.
