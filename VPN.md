# Torrent VPN protection in RC16

Updated: 2027-01-01

## Final RC16 build update (2027-01-01)

The RC16 Windows x64 installer was rebuilt with the current shared sources
(SHA-256 `3e20d01dd8bb041cc6f902cb62d06e7910f4908fa20e0295d233077618361609`).
The Windows PrivadoVPN summary and Settings note now state that torrent traffic
is bound to the adapter only and is **not an OS kill switch or isolation**.
Windows failure mode is pause and reconnect only: the
continue-without-VPN option is hidden in the Windows UI and rejected by the
controller, because that fallback requires the isolated Linux RiseupVPN
worker. `rc16_privado_app_test.py`, `rc16_riseup_app_test.py`, `rc16_vpn_test.py`,
`rc16_isolated_riseup_test.py` and `rc16_acceptance_test.py` passed after these
changes. Real PrivadoVPN/Windows network and leak tests are not claimed, and
there is still no claim of Windows isolation. The Android RC16 APK is
production-signed (`org.aevora.browser`, versionCode 35; signature matches
RC15) and passed owner-reported manual acceptance 11/11; Android has no torrent
engine. Windows RiseupVPN automatic protection remains unsupported, and the
Windows VPN error popup truncates its message.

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
- **RiseupVPN external app (preferred free option on Linux).** Aevora detects
  the separately installed official RiseupVPN app, provides its official
  download page when missing, launches it with the official local control API,
  connects automatically, verifies status and an active VPN route, pauses
  torrents on loss, reconnects its own session and never stops a user-started
  session. RiseupVPN's built-in Linux firewall is the OS-level kill switch;
  the app is never bundled and no partnership is claimed. See the RiseupVPN
  section below for platform limits, terms and the live test results.
- **No interference with other VPN apps.** Aevora does not stop, modify or
  route through the Proton VPN app or an independently started RiseupVPN or
  PrivadoVPN session. Its helper only owns the fixed resources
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
| hide.me | Official help: WireGuard is available in free apps as dynamic per-session configuration; static WireGuard and `.ovpn` configs are Premium-only. Official Linux CLI exists for account login, but it manages a dynamic tunnel/account session, not a static config for an isolated namespace. Consumer Terms section 4 permits personal use only and forbids integrating or bundling the service in a product offered to third parties without separate written terms. | hide.me's 2026 official information says P2P is allowed on all servers; the free plan is not explicitly excluded. No live free-tier P2P test was run. | No automatic free integration. Without separate hide.me terms or a Business/Reseller agreement, the consumer Terms prevent embedding. A paid static WireGuard config is still accepted by the generic importer; free dynamic app/CLI is not imported or emulated. |
| PrivadoVPN | Official support: manual WireGuard/OpenVPN config generator is Premium-only; Free users use the official app (Windows/Android/macOS). Windows app 4.1+ documents an official local MCP control API (localhost only, opt-in in Settings > Application). Linux has no official app (Free unsupported; Premium manual OpenVPN only). Free plan is 10 GB/month with 12 cities. | Official support article says torrents are supported and does not list P2P as Premium-only; official plan page does not explicitly confirm P2P on Free; third-party reviews report P2P works on Free servers. | No direct free config import. **Windows app control implemented** through the official local MCP API (launch, connect, verify, pause, reconnect, owned-only disconnect); Linux app method unavailable; Android not applicable (no torrent engine). No credential extraction or UI automation. Live Windows leak test pending. |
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
- https://support.privadovpn.com/kb/article/1966-mcp-server-privadovpn (official MCP server / local HTTP control)
- https://privadovpn.com/software/ (official downloads and Linux setup link)
- https://support.privadovpn.com/kb/article/874-is-there-linux-support (no Linux support for Free; Premium manual setup)
- https://support.privadovpn.com/kb/article/359-linux-openvpn-setup/ (Premium manual Linux OpenVPN)
- https://support.privadovpn.com/kb/article/351-can-i-use-torrents-safely-and-anonymously (torrent support statement)
- https://blog.privadovpn.com/privadovpn-windows-app-version-log (Windows 4.1.0 added MCP support)
- https://play.google.com/store/apps/details?id=io.privado.android
- https://windscribe.com/knowledge-base/articles/where-do-i-access-my-wireguard-configs
- https://windscribe.com/knowledge-base/articles/does-windscribe-allow-peer-to-peer-p2p-traffic
- https://hide.me/llms.txt
- https://hide.me/en/legal
- https://github.com/eventure/hide.client.linux
- https://hide.me/en/help/hide-me-vpn-for-linux-cli-commands-and-usage/
- https://riseup.net/provider.json
- https://riseup.net/en/vpn/why-is-needed
- https://riseup.net/en/tos
- https://www.riseup.net/en/vpn/windows
- https://dotvpn.org/about
- https://dotvpn.org/terms
- https://github.com/payam-foundation/dotvpn-client
- https://github.com/payam-foundation/dotvpn-android
- https://github.com/nning/juist
- https://github.com/anywherelan/awl
- https://github.com/freepn/fpnd
- https://github.com/freelan-developers/freelan
- https://docs.mudfish.net/v3/en/docs/mudfish-product/misc/muddog
- https://www.vpngate.net/en/about_abuse.aspx
- https://www.softether.org/spec
- https://calyxos.org/news/2026/05/04/calyxos-progress-update-4/

### Result and documented limitation

**No free provider currently offers an official free static WireGuard/OpenVPN
configuration that both permits P2P and can be verified for Aevora's
isolated-namespace design.** The free options that exist are app/account-managed
dynamic tunnels (hide.me, PrivadoVPN) or block P2P (Proton Free, Windscribe
Free). Aevora therefore does **not** ship an automatic free WireGuard provider,
does not bypass subscription restrictions, and does not use untrusted public
VPN servers. Torrents remain blocked in the default protected mode until the
user imports a valid WireGuard config from a provider/plan that officially
permits P2P, uses the RiseupVPN Linux app method (implemented, live test
pending), uses the Windows PrivadoVPN app method after a successful live
check, or explicitly chooses Unprotected mode. Paid Proton P2P configs,
hide.me/PrivadoVPN/Windscribe paid static configs and other compatible
WireGuard providers work without code changes. The additional requirement to
control RiseupVPN and PrivadoVPN official installed apps is covered in the
next two sections; neither app is bundled and no partnership is claimed.

### Expanded free and community VPN review (second pass)

A second review checked FreePN, Freelan, Muddog, Anywherelan, juist,
RiseupVPN, CalyxVPN, VPN Gate, SoftEther VPN, hide.me, and additional
open-source, nonprofit, decentralized, and community-funded services.

The review found no service that meets every requirement today as a free static
WireGuard/OpenVPN profile provider for Aevora's isolated namespace. RiseupVPN
is instead supported as an external installed app on Linux using its official
control interface; see the next section.

- **RiseupVPN:** free, nonprofit, open-source Bitmask-based clients. The Linux
  app has an official local web API and a built-in host firewall kill switch;
  the Windows app has no kill switch and no Linux-style control API. RC16 uses
  only the separately installed official Linux app, with no bundling or
  partnership. Windows and Android detect the app and show official links but
  fail closed for torrents.
- **Dot VPN:** beta, 20 GB free monthly limit, first-party ads, and no
  official third-party control API or explicit BitTorrent permission; not
  integrated.
- **hide.me:** P2P is allowed on its servers according to hide.me's 2026
  official information, but consumer Terms section 4 prohibits embedding the
  service in a third-party product. Aevora does not embed it; a paid static
  WireGuard config remains accepted by the generic importer.
- **Self-hosted tools only:** Freelan, Anywherelan, juist, and SoftEther VPN
  provide software for user-owned exits. They do not provide a free exit
  pool, and none has a built-in independent kill switch.
- **Rejected:** FreePN, Muddog, VPN Gate, OpenRung, URnetwork, tomiNet, and
  similar services use users or volunteers as exit nodes, lack required
  protection, or fail privacy requirements. CalyxVPN has no verified active
  service at this time.

RC16 adds no formal partnership, no bundled VPN and no provider account. The
preferred free option on Linux is the separately installed official RiseupVPN
app, controlled only through its official local API; Windows/Android detect it
and provide official links but fail closed. Existing PrivadoVPN, custom
WireGuard, Proton safeguards and fail-closed protections remain unchanged.

## RiseupVPN installed-app control (preferred free external app)

RiseupVPN is the preferred free external VPN application for Aevora RC16 on
Linux. Aevora never bundles RiseupVPN, never uses UI automation or credentials,
and has no formal partnership with Riseup. It uses only the separately
installed official app and its official Linux control interface.

| Platform | Official RiseupVPN app and control | Aevora RC16 result |
| --- | --- | --- |
| **Linux** | Official package `riseup-vpn` (Arch/AUR `riseup-vpn`, Debian `riseup-vpn`, official instructions at `https://help.riseup.net/en/vpn/linux`). Official local web API (`--web-api --web-port`) with token `$TMPDIR/bitmask-token`; built-in `bitmask-root` host firewall. | **Implemented** in `desktop/riseup_app.py`, `desktop/vpn.py` and `desktop/transfers.py`: detection, official download link, automatic launch/connect/verification, reconnect, owned-only disconnect, toggleable protection, and fail-closed torrent gating. Fake API/token tests pass; **live EndeavourOS package/polkit/firewall/leak verification passed on 2026-12-30 (113/113) and the smart-VPN follow-up passed on 2026-12-31 (91/91)**; see the live sections below. |
| **Windows** | Official Windows app (`https://riseup.net/en/vpn/windows`). The official page states there is no kill switch on Windows; the token/control API is Linux-only. | Detection and official link only; **fail-closed** for torrents. Selecting it shows the limitation and does not start torrents. Use the PrivadoVPN Windows app method or explicit Unprotected mode; no UI automation was added. |
| **Android** | Official app `se.leap.riseupvpn` (`https://riseup.net/en/vpn/android`). No documented external API/deep link for another app to connect/disconnect the VPN. | Aevora Android has no torrent engine/VPN panel. Detection/link helpers exist in `desktop/riseup_app.py`; no control code, UI automation or torrent path is added. Fail-closed by design. |
| **macOS** | Official app exists, but RC16 targets Linux/Windows/Android. | Not supported; no control path. |

### Linux app behavior in RC16

- **Detection and official download link.** `desktop/riseup_app.py` checks
  `/usr/bin/riseup-vpn`, `/usr/local/bin/riseup-vpn`, `/opt/riseup-vpn/riseup-vpn`
  and PATH, and scans `/proc` for a running `riseup-vpn` process with its
  `--web-api`/`--web-port` arguments. If the app is missing, Aevora shows the
  official Linux setup page (`https://help.riseup.net/en/vpn/linux`; Arch/AUR
  package page `https://aur.archlinux.org/packages/riseup-vpn`) and does not
  start torrents. The Downloads VPN panel has RiseupVPN download/launch/check
  buttons; the method is labeled "RiseupVPN app (official control, Linux —
  preferred free)".
- **Official control only.** Aevora launches the installed binary as
  `riseup-vpn --web-api --web-port <random high port>`. The GUI ignores
  `--start-vpn on` (its C++ entry point sets `SkipLaunch=true`), so Aevora
  does not rely on that flag. It connects only to `127.0.0.1`, requires the
  token file to be a regular user-owned file with mode `0600` and a 20–128
  character alphanumeric token, and uses only `/vpn/status`, `/vpn/start`,
  `/vpn/stop` and `/vpn/quit`. No UI automation, credential extraction or
  plan bypass is used.
- **Startup readiness.** Upstream starts its web API before the Bitmask backend
  is fully initialized, and an early `/vpn/start` can crash the Go process.
  Aevora first waits for RiseupVPN's own log marker (`Updating status in
  context` in `~/.config/leap/systray.log`) after launch; if the log is
  unavailable it allows only a short grace delay, and it never sends `/vpn/start`
  until initialization is verified. If verification fails, torrents stay
  paused and Aevora prompts for manual connect/Retry.
- **Automatic launch and connection.** In Protected mode with method "RiseupVPN
  app", starting a torrent detects the app; if it is missing, Aevora shows the
  official link and stops. If a running app has an official API, Aevora uses
  it. If the app is running without the API (for example started from the
  desktop menu), Aevora cannot control or verify it, so torrents stay paused
  and it prompts the user to quit and retry or use another method. If no API
  app is running, Aevora checks for a conflicting active VPN route, launches
  RiseupVPN with the API, calls `/vpn/start` when disconnected, and waits for
  `/vpn/status` = `on` plus an active default/half-default VPN route. The user
  may need to approve RiseupVPN's polkit/administrator prompt for its firewall.
  Aevora does not bypass or pre-approve polkit.
- **OS-level kill switch.** RiseupVPN's built-in Linux firewall
  (`bitmask-root`) is the OS-level torrent kill switch. It permits only Riseup
  gateway/local-network traffic, rejects IPv4 traffic on the default device
  and rejects IPv6. Aevora additionally requires the API to report `on` and an
  active VPN route before starting torrents, and runs its libtorrent session on
  the system default route with UPnP, NAT-PMP, local peer discovery and IPv6
  disabled (`interface=''`). Any loss of API control, `on` status or VPN route
  pauses active torrents immediately; resume is refused while protection is not
  verified. If RiseupVPN's helper/polkit is missing, connection/verification
  fails closed and torrents stay paused.
- **Automatic reconnection and optional disconnect.** RiseupVPN's own OpenVPN
  reconnect states (`starting`/`stopping`) keep torrents paused until the API
  reports `on` and the route is verified again. If an Aevora-launched app exits
  or its control is lost, Aevora relaunches only that app it launched for an
  Aevora-owned session (with backoff 5–30 s), waits for readiness and calls
  `/vpn/start` again. A session the user started/connected independently is
  never stopped, quit, or relaunched; Aevora tells the user to reconnect in
  RiseupVPN. The existing "Disconnect VPN after the last torrent finishes"
  option and shutdown disconnect apply only to Aevora-owned sessions.
- **User enable/disable and limits.** Existing Protected/Unprotected mode
  controls whether protection is required, and the protection-method selector
  chooses WireGuard helper vs RiseupVPN app vs PrivadoVPN app. On Linux,
  `riseup-app` is the default method when no WireGuard config is stored;
  existing WireGuard configs still default to `wireguard`. Windows keeps its
  `privado-app` default. Switching method or disabling protection stops only
  Aevora-owned protection after confirmation and leaves a user-started RiseupVPN
  session connected. Unprotected mode remains explicit and is never a silent
  fallback.

### RiseupVPN terms and P2P use check (2026-12-28)

- Riseup's official "Why VPN is needed" page lists peer-to-peer use as a
  supported use of RiseupVPN (`https://riseup.net/en/vpn/why-is-needed`).
- Riseup's Terms of Service (`https://riseup.net/en/tos`) contain **no explicit
  BitTorrent/P2P ban**, but prohibit abuse, harassment, malware, spam,
  denial-of-service, unauthorized access and other listed activities, and state
  that Riseup may terminate service at any time. The DMCA policy says Riseup
  takes reasonable steps to terminate repeat infringers. No blanket permission
  or special BitTorrent/third-party integration endorsement was found, and no
  formal partnership exists. Users must follow Riseup's terms and applicable
  law; do not use RiseupVPN for infringement or abuse.
- RiseupVPN is donation-funded; uptime, speed and gateway availability are not
  guaranteed. Aevora does not bypass limits or create accounts.

### Native OpenVPN investigation for RiseupVPN

The RiseupVPN/Bitmask clients use OpenVPN internally, but Riseup publishes no
free static `.ovpn` profile for third-party clients and no Windows control API
or Windows kill switch. Adding a native OpenVPN importer would require bundling
or validating an OpenVPN binary and building a second privileged parser and
credential/certificate manager, which was not justified for RC16. Aevora
instead controls the official Linux app through its supported API and uses
RiseupVPN's own firewall. `.ovpn` imports remain explicitly rejected; generic
WireGuard import is unchanged.

### Verification status for RiseupVPN Linux app (important)

**The RiseupVPN Linux path is implemented and automated-tested, but live
verification did not complete with a real RiseupVPN package, network and
firewall in RC16.** On 2026-12-29 the owner-approved setup installed the
official-source `riseup-vpn 0.25.8-2` package with `bitmask-root` on the
EndeavourOS build host, but connection attempts failed TLS verification: the
0.25.8 binary's bundled Riseup/LEAP CA certificate expired 2026-11-02 while
the Riseup API and gateways now use a new LEAP Root CA (2026-11-03). Cleanup
restored firewalld, routing and normal internet and preserved Proton VPN; see
`RC16-TEST-REPORT.md`. `rc16_riseup_app_test.py` passes using a fake local
HTTP API and token, fake process/route probes and an injected launcher. It
verifies detection, official links, token safety, launch, readiness gating,
connect/verification, manual fallback, owned-only disconnect, fail-closed
paths, reconnect, controller defaults and Transfers session handling. It does
not prove real firewall/leak behavior.

Before relying on the Linux RiseupVPN path, perform this manual live test on
EndeavourOS (ask the owner for approval before package installation or
`pkexec`/networking changes):

1. Install the official `riseup-vpn` package (AUR `yay -S riseup-vpn` or
   official instructions) and confirm `riseup-vpn`, `bitmask-root`,
   `openvpn`, `iptables`, `ip` and a polkit agent are present.
2. In Aevora Downloads > VPN protection choose "RiseupVPN app" and Protected
   mode; confirm detection shows installed. Start a test torrent and confirm
   Aevora launches `riseup-vpn --web-api --web-port <port>`, waits for
   readiness, calls `/vpn/start`, and waits for your polkit approval.
3. Confirm `/vpn/status` is `on`, `ip route` has a Riseup `tun`/VPN route, and
   Aevora shows PROTECTED. Check with `iptables` that RiseupVPN's firewall rules
   exist, public IP is a Riseup gateway, and IPv6/direct traffic is blocked.
4. While torrenting, force a disconnect/quit or kill the RiseupVPN app/Tunnel.
   Confirm torrents pause immediately, no torrent traffic leaks outside the
   tunnel, and resume happens only after status + VPN route are verified again.
5. Let Aevora reconnect its owned session; then test a user-started connected
   RiseupVPN session: confirm Aevora reuses it, never disconnects it, and
   disabling protection/changing method/quitting Aevora leaves it connected.
6. Test auto-disconnect on/off with an Aevora-owned session, missing app
   download prompt, running-app-without-API prompt, and explicit Unprotected
   mode.

Record observed results in `RC16-TEST-REPORT.md` and this file before
describing RiseupVPN protection as live-verified. Official sources checked:
`https://help.riseup.net/en/vpn/linux`, `https://aur.archlinux.org/packages/riseup-vpn`,
`https://riseup.net/en/vpn/windows`, `https://riseup.net/en/vpn/android`,
`https://riseup.net/en/vpn/why-is-needed`, `https://riseup.net/en/tos`, and the
Bitmask/RiseupVPN 0.25.8 source (`pkg/backend`, `pkg/config`, `gui/main.cpp`).

## PrivadoVPN installed-app control (additional RC16 integration)

The additional RC16 requirement asked to investigate controlling the official
installed PrivadoVPN app when direct free configuration import is unavailable.
Investigation on 2026-12-28 found:

| Platform | Official PrivadoVPN app | Official third-party control | Aevora RC16 result |
| --- | --- | --- | --- |
| **Linux** | No official desktop app. Official support says Linux is not supported for Free accounts; Premium users get manual OpenVPN instructions only. | None. | **Not available.** Selecting the PrivadoVPN app method on Linux stops with a clear message and the official page; torrents do not start. Paid WireGuard config import remains available; OpenVPN stays unsupported. |
| **Windows** | Official Windows x64/ARM app (`https://privadovpn.com/software/windows`). | Official local MCP server embedded in the app (support article 1966): default `http://127.0.0.1:5801/mcp`, localhost only, opt-in in Settings > Application > MCP Server (app version 4.1+). Documented tools include `vpn_connect`, `vpn_disconnect`, `vpn_get_status`, `echo`, `vpn_list_servers`, `vpn_toggle_kill_switch`, `vpn_set_protocol`. | **Implemented** in `desktop/privado_app.py`, `desktop/vpn.py` and `desktop/transfers.py` using only the official local MCP HTTP API over standard MCP JSON-RPC. No UI automation, no credential extraction, no plan bypass. Live network/leak test pending. |
| **Android** | Official Android app `io.privado.android` (Google Play / official APK link). | No documented API or deep link for another app to connect/disconnect the VPN; only the app UI and Android's own Auto Connect/Always-on VPN settings. | **Not applicable:** Aevora Android has no torrent engine. No UI automation or control code was added; limitation documented below. |

### Windows app behavior in RC16

- **Detection and official download link.** `privado_app.py` checks standard
  Windows install paths and uninstall registry keys for `PrivadoVPN.exe`. If
  the app is missing, Aevora shows the official Windows download page and does
  not start torrents. The Downloads VPN panel has a "PrivadoVPN download /
  setup page…" button and an MCP port field (default 5801) for installs where
  PrivadoVPN shows a different port in Settings > Application > MCP Server.
- **Launch and connect.** In Protected mode with protection method "PrivadoVPN
  app", starting a torrent probes the official local MCP server. If it is not
  reachable, Aevora launches the installed PrivadoVPN app and waits for the
  server. It requires the official tools `vpn_connect`, `vpn_disconnect` and
  `vpn_get_status`. If the app is not connected, Aevora calls `vpn_connect`
  (no city argument: current/optimal location). If the user already connected
  PrivadoVPN independently, Aevora uses that session and records it as not
  owned by Aevora.
- **Verification before download.** Aevora requires `vpn_get_status` to report
  connected and a local Windows network adapter whose name contains "Privado"
  (or matches a reported local tunnel address) to have an active IPv4 address.
  It binds the libtorrent session only to that adapter IPv4
  (`listen_interfaces` and `outgoing_interfaces`); UPnP, NAT-PMP, local peer
  discovery and IPv6 listening are forced off for that session. If status is
  unknown/unparseable, connected is not reported, the adapter is missing, or
  control is not reachable, the torrent does not start.
- **Manual fallback.** If the MCP server is disabled/unreachable or automatic
  `vpn_connect` fails, Aevora prompts with instructions to enable Settings >
  Application > MCP Server (default port 5801) or connect manually in
  PrivadoVPN, with Retry/Cancel. Torrents remain paused/not started until
  status and adapter are verified. No keyboard/mouse/UI automation is used.
- **Fail-closed monitoring, pause and reconnect.** While app protection is
  active, Aevora polls `vpn_get_status`. On disconnect, MCP loss or a missing
  adapter it marks protection not ready and pauses active torrents; resume is
  refused while protection is not ready. It calls `vpn_connect` again
  automatically with backoff (5–30 s). If the PrivadoVPN adapter IPv4 address
  changes, active torrents are stopped to prevent traffic on a stale binding;
  start them again after protection is stable.
- **Ownership and optional disconnect.** Aevora calls `vpn_disconnect` only
  when Aevora itself started the current PrivadoVPN session. A session the
  user started independently is never disconnected by disabling protection,
  changing method, auto-disconnect, or quitting Aevora. The existing
  "Disconnect VPN after the last torrent finishes" option applies to
  Aevora-owned sessions. Linux helper behavior is unchanged.
- **User enable/disable.** Existing Protected/Unprotected mode controls whether
  protection is required. The protection-method selector chooses WireGuard
  helper vs PrivadoVPN app; switching method stops active protection only after
  confirmation, and leaves a user-started PrivadoVPN session connected.
- **P2P policy.** PrivadoVPN's official support article "Can I use torrents
  safely and anonymously?" says the service supports torrents and does not list
  P2P as a Premium-only feature; the official Free/Premium plan page does not
  explicitly mention P2P. Aevora does not bypass any plan limit: the official
  PrivadoVPN app enforces the account and plan. Follow PrivadoVPN's terms.

### Verification status for Windows app control (important)

**The Windows PrivadoVPN app path is implemented but has NOT been live-verified
with a real PrivadoVPN installation, real VPN connection, or live network/leak
test in RC16.** The build host is Linux and has no PrivadoVPN Windows app or
account. Automated tests (`rc16_privado_app_test.py`) pass through a fake local
MCP HTTP server, fake adapter lookup and injected launcher. They verify
detection, official links, launch, automatic connect, manual fallback,
ownership, fail-closed start, pause/resume, reconnect, adapter checks and
Windows torrent session binding options. They do not prove real network
isolation. Final 2027-01-01 status: the rebuilt installer contains this source;
the Windows label/failure-mode assertions pass (pause only, no continue option,
summary says `not an OS kill switch`); no live PrivadoVPN network/leak test was
performed.

Before relying on the Windows app path, perform this manual live test on
Windows:

1. Install the official PrivadoVPN Windows app from
   `https://privadovpn.com/software/windows` (version 4.1+), log in, open
   Settings > Application, enable MCP Server (port 5801), Save.
2. In Aevora Downloads > VPN protection choose protection method "PrivadoVPN
   app" and Protected mode. Confirm the panel shows the app as installed.
3. Start a test torrent. Confirm Aevora launches/connects PrivadoVPN, status
   reports connected, and a PrivadoVPN adapter is active. Record the adapter IP.
4. While torrenting, check with Windows networking tools (for example
   `Get-NetTCPConnection`/Resource Monitor/firewall capture) that torrent
   connections use only the PrivadoVPN adapter address and that your public IP
   is the PrivadoVPN server IP.
5. Force a disconnect in PrivadoVPN or stop the app. Confirm torrents pause
   within about one second, no torrent traffic uses the physical adapter, and
   no real-IP peer connection occurs.
6. Reconnect (or let Aevora call `vpn_connect`). Confirm torrents resume only
   after status and adapter are verified.
7. Connect PrivadoVPN manually before starting a torrent, then disable
   protection/finish torrents/quit Aevora. Confirm Aevora does not call
   `vpn_disconnect` and your session stays connected.
8. Let Aevora start the connection, then finish the last torrent with
   auto-disconnect on. Confirm Aevora disconnects it; repeat with auto-disconnect
   off.
9. Disable the MCP Server and/or make automatic connect fail. Confirm Aevora
   prompts for manual connect and torrents stay paused.
10. Force a different adapter address (for example reconnect to a server that
    assigns a new adapter IP). Confirm torrents stop instead of using a stale
    binding.

Record the observed results in `RC16-TEST-REPORT.md` and this file before
describing the Windows app path as verified.

### Security boundary and limits of the Windows app path

- Windows has no per-process Linux-style network namespace. Aevora's protection
  here is libtorrent IPv4 binding to the PrivadoVPN adapter plus continuous
  status/adapter verification, fail-closed pause/stop, and the provider app's
  own VPN. It is not isolation or a kernel firewall kill switch like the Linux
  helper. The final RC16 UI summary says `torrents bound to its adapter (not an
  OS kill switch)`, and Windows failure mode is pause/reconnect only;
  continue-without-VPN is hidden/rejected on Windows and remains limited to the
  isolated Linux RiseupVPN worker.
- The browser and other apps are not controlled by Aevora. PrivadoVPN applies
  its own system tunnel/kill-switch settings; Aevora does not change them and
  does not claim your browser IP is hidden.
- BitTorrent tracker hostnames are resolved by the system resolver. With a full
  tunnel and DNS through PrivadoVPN this uses the VPN; split tunneling or custom
  DNS could resolve outside the tunnel. The live test above is required.
- Live DNS leak, IPv6 leak and firewall capture checks are still required.
- The local MCP HTTP API is localhost-only per PrivadoVPN documentation; Aevora
  enforces `127.0.0.1` and a valid port and sends no request to remote hosts.
- The client uses the standard MCP Streamable HTTP JSON-RPC handshake
  (`initialize`, `notifications/initialized`, `tools/list`, `tools/call`) at
  the documented `/mcp` endpoint. The exact PrivadoVPN response fields were not
  observed live; the status parser accepts common JSON and text forms and fails
  closed when connected state is unknown. Verify with the live test.

### Android investigation

Aevora Android (`Main.java`) is a WebView browser with no BitTorrent engine and
no torrent UI. It therefore has no torrent VPN request path. The official
PrivadoVPN Android app (`io.privado.android`, Google Play and official APK
links) can be launched manually or through Android's own Auto Connect/Always-on
VPN settings, but PrivadoVPN documents no official external control API or deep
link for another app to connect/disconnect its VPN. Aevora did not add UI
automation, ADB/accessibility hacks or VPN credential extraction. If torrent
support is added to Android later, the safe automatic approach would require
an official PrivadoVPN Android control interface; otherwise Aevora must prompt
for manual connect and keep torrents paused after verifying the Android VPN
transport.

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
helper/firewall approval was not granted for the WireGuard helper. Automated
helper/controller tests use fake helpers; live WireGuard activation,
disconnect/reconnect and IPv4 forwarding restoration remain for manual
administrator-approved testing.

`rc16_privado_app_test.py` (2026-12-28) passed detection/link checks, MCP
JSON/SSE/session tests, automatic launch/connect/verification, manual fallback,
owned-only disconnect, fail-closed adapter/status/tool checks, auto-reconnect,
adapter-change stop, controller Protected/Unprotected behavior and Transfers
session binding/pause/resume checks using a fake local MCP server and fake
adapter. **This is not a live Windows PrivadoVPN network or leak test**; the
Windows app path remains unverified live (see the manual checklist above).

`rc16_riseup_app_test.py` (2026-12-28) passed fake local web API/token tests
for RiseupVPN detection and official links, token-file safety, API endpoint
restrictions, startup readiness gating, automatic launch/connect/tunnel
verification, manual fallback, never disconnecting a user-started session,
fail-closed missing app/API/token/route/conflict/platform paths, automatic
reconnect of an owned session, shutdown/auto-disconnect options, controller
defaults and Transfers fail-closed pause/resume/session options. **The live
RiseupVPN/EndeavourOS firewall and leak test of the production isolated path
was completed on 2026-12-30 (113/113 checks) and the smart-VPN follow-up on
2026-12-31 (91/91 checks)**; see the live sections below. The legacy
host-wide path is now retained only for these injected tests.

The isolated namespace prototype in `.rc16-live/proto/` was live-tested on
2026-12-29 with the real RiseupVPN package, OpenVPN and the libtorrent worker
inside its own `aevora-riseup-proto` namespace: all 115 checks passed for
tunnel routing, host isolation, DNS locking, IPv6/leak blocking, graceful
reconnect, crash recovery (`SIGKILL` OpenVPN; daemon watchdog removed stale
DOWN `tun0`), torrent traffic and tagged cleanup. Host `wlan0`, firewalld and
the Proton VPN daemon stayed unchanged.

### Production isolated RiseupVPN integration (2026-12-29)

The prototype design is now the production Linux RiseupVPN backend.
`desktop/vpn.py` defaults to `RiseupIsolatedController`; it does not silently
fall back to host-wide VPN protection. New files:

- `vpn/aevora-riseup-helper.py`: root helper using fixed tagged resources
  (`aevora-riseup` netns, `aevrh0`/`aevrns0` veth, `aevora_riseup` host table,
  `aevora_riseup_guard`, `10.213.254.1`/`10.213.254.2`, state dir
  `/run/aevora-riseup`, control socket `/run/aevora-riseup/control.sock`).
  It drops privileges with `enter`, hides the host systemd-resolved socket and
  nsswitch in the namespace, validates `PKEXEC_UID`, env-file owner/mode/
  parent, owner PID/starttime and peer UID, uses tagged cleanup and restores
  `ip_forward`. Commands: `status`, `relay-start`, `launch-vpn`, `lock-dns`,
  `start-worker`, `cleanup-stale-tun`, `quit`, `down` CLI.
- `vpn/install-aevora-riseup.sh` / `uninstall-aevora-riseup.sh`: install the
  helper and shared `/usr/local/libexec/aevora-vpn-worker.py`; uninstaller
  keeps the shared worker when the WireGuard helper remains.
- `desktop/riseup_app.py`: `RiseupIsolatedController` uses the helper state
  machine and real local API relay; exposes worker socket readiness; fails
  closed on missing helper/app/host session/API/tunnel/worker/DNS lock; has an
  automatic recovery thread and treats worker failure as fatal `ERROR`.
- `vpn/aevora-vpn-worker.py`: added a `rebind` RPC with `bind_address`
  validation and peer UID check so reconnect preserves torrents when the
  tunnel IP changes.
- `desktop/transfers.py`: protected RiseupVPN torrents use the remote
  `WorkerSession` when `VpnController.uses_worker_session()` is true; the
  legacy host-wide path remains for injected tests only.

`rc16_isolated_riseup_test.py` passes all 8 groups: static helper/installer
safety; launch/API/tunnel/worker readiness; fail-closed missing helper/app/
host session and launch/API/tunnel/worker/DNS failures; reconnect/rebind/
helper exit; disconnect/runtime cleanup; `VpnController` default isolated and
`worker_ready`; and `Transfers` isolated remote worker session.

### Production helper installation and live test (2026-12-30)

The helper installation button was exercised through the real Downloads → VPN
settings UI with the desktop polkit prompt. The installer stages the helper,
worker and installer in a private temporary directory, runs with an absolute
interpreter path, captures stdout/stderr, verifies installed files and reports
cancellation separately from execution failures (fixing the code-126 UI
failure). Root-owned files installed:

- `/usr/local/libexec/aevora-riseup-helper` — SHA-256
  `c90d66dc6fd37b8bb0945bc7c76446ebfd909693a953819d7e88799a99af60b2`
- `/usr/local/libexec/aevora-vpn-worker.py` — SHA-256
  `ad8f1dedd99f4f603b63adaa709a2949f617751d2498bbf967e10328910c5de3`

Helper detection reports installed. A live production test
(`.rc16-live/acceptance/live_prod_riseup_test.py`, run `163000`) passed
**113/113 checks** with the installed helper, `RiseupIsolatedController`, real
RiseupVPN, OpenVPN and libtorrent worker. It found and fixed a startup race
where RiseupVPN refused `/vpn/start` before backend initialization; `ensure()`
now retries start with a bounded delay. Checks covered:

- automatic isolated connection; VPN IPv4 `199.58.83.12` vs host baseline
  `75.91.157.54`, DNS via tunnel, IPv6 blocked, guard table active, tunnel only
  inside the namespace and no host tunnel/bitmask;
- torrent worker bound to the tunnel IP with real Debian torrent traffic and
  presented in the namespace;
- graceful API disconnect: leak probes (IPv4, IPv6, default/external DNS,
  tracker TCP, peer TCP, DHT UDP) blocked, worker survived, controller
  reconnected automatically to a new tunnel IP and rebound the worker with
  peer traffic;
- OpenVPN `SIGKILL`: stale tunnel removed, leak probes blocked, worker
  survived, controller reconnected automatically (`10.42.0.161`) and rebound
  the worker with peer traffic;
- host public IP, `wlan0` default route, firewalld and Proton VPN daemon stayed
  unchanged throughout; cleanup removed namespace/veth/nftables/state and
  restored `ip_forward=0` (`sha256sum -c` verified the new AppImage digest).

Evidence: `.rc16-live/acceptance/riseup-live-163000/`. The legacy host-wide
`RiseupAppController` is still tested by `rc16_riseup_app_test.py` for injected
compatibility only.

### Packaged AppImage worker-runtime fix (2026-12-30)

Manual testing of the rebuilt AppImage failed with
`RuntimeError('Worker Python runtime is missing or not executable.')`. The
worker Python path was the user-owned, temporary AppImage mount
`/tmp/.mount_Aevora.../usr/bin/python3.12`. It expires when Aevora closes and
cannot be used by the root helper.

The helper now installs and uses a root-owned runtime at
`/usr/local/libexec/aevora-worker-runtime/` with `bin/python3.12`,
`lib/libpython3.12.so.1.0`, the standard library and `app/libtorrent`. The
helper checks root ownership, no group/world write, no symlinks and libtorrent
before it starts the worker as the unprivileged user with `-u -I -S -B`.
Both VPN installers install or upgrade the runtime atomically. The controller
uses fixed installed paths and fails with a clear upgrade message when the
runtime is missing.

The final packaged AppImage (SHA-256
`170bde25c23c5f4820ea8e57c3311d7a4c839a20ddc8cb42d86c8d42e3e239c4`) passed
`.rc16-live/acceptance/pkg_live_test.py` with 131/131 checks in run
`.rc16-live/acceptance/pkg-live-203414`. It verified real torrent download
through the UI, installed-runtime worker arguments with no mount path,
held-down full leak probes, graceful and crash reconnect, crash-down guard and
no-route snapshot, close cleanup, runtime use after mount removal, app restart
and protected download again, and host IP, route, firewalld and Proton VPN
preserved. The earlier packaged UI upgrade run `.rc16-live/acceptance/pkg-live-173335`
upgraded the old helper to an earlier helper and installed the runtime; the
final package verified helper `c90d66dc...` against the final AppImage. An
actual Linux reboot was not performed.

### Final performance, torrent controls and YouTube readiness (2026-12-30)

- **Protected benchmark:** the legal Debian 13.8.0 amd64 netinst ISO torrent
  was tested in the same isolated RiseupVPN namespace with the real Aevora
  worker and qBittorrent v5.3.2 (libtorrent 2.1.3.0), 3 × 30 s each
  (`.rc16-live/bench/protected-200526`). Aevora trial medians were 16.93,
  17.57 and 15.37 MB/s (peaks to 21.71 MB/s, 24–25 peers, worker CPU
  3.2–3.6%, RSS 59–68 MB). qBittorrent trial medians were 14.51, 16.31 and
  15.14 MB/s (peaks to 18.45 MB/s). The median of trial medians was
  16.93 MB/s for Aevora vs 15.14 MB/s for qBittorrent (about 12% higher for
  Aevora). Direct unprotected comparison: Aevora 36.38 MiB/s median vs
  qBittorrent 35.93 MiB/s median. The free RiseupVPN gateway/tunnel is the
  main protected-speed limit, not worker CPU or memory. The provider API
  showed transient HTTP 502 responses and gateway retries during testing;
  every run cleaned up (`FINAL_CLEANUP_OK True`) and preserved host routing,
  firewalld and Proton VPN.
- **Torrent management:** Pause, Resume, Stop and Delete are visible buttons
  and right-click actions. Pause and Stop preserve partial downloads; Stop
  saves the source for Resume. Delete offers torrent-only or torrent and
  downloaded files, requires confirmation before deleting files, and refuses
  symlinks, special files and folders outside the Aevora-created safe
  pattern. VPN lifecycle was verified across pause, stop, resume, completion,
  seeding and provider reconnect.
- **Speed units:** decimal `MB/s` with two decimals and `KB/s` for very low
  speeds are used consistently in the transfer table, speed graph and
  summaries.
- **RiseupVPN recovery/helper robustness:** Aevora no longer stops/restarts
  RiseupVPN while it reports `on` before a slow tunnel is ready. The helper
  now returns an already-running worker bound to the current tunnel instead
  of spawning duplicate workers. Final installed helper SHA-256
  `c90d66dc6fd37b8bb0945bc7c76446ebfd909693a953819d7e88799a99af60b2` and
  worker `ad8f1dedd99f4f603b63adaa709a2949f617751d2498bbf967e10328910c5de3`
  match the final AppImage. Final packaged AppImage passed 131/131 live checks
  in `.rc16-live/acceptance/pkg-live-203414`; packaged homepage checks passed
  9/9 in `.rc16-live/acceptance/homepage-live-203644`.
- **Limits:** actual Linux reboot was not performed; signed-in YouTube ads
  were not tested because no account/cookies were available; Windows,
  Android and Source.zip artifacts were not rebuilt at that time (the final
  2027-01-01 builds are recorded in the update above and in
  `RC16-TEST-REPORT.md`); RC15 was not overwritten and RC16 was not published.

### Smart server selection and live gateway checks (2026-12-31)

- **Selection:** `RiseupIsolatedController` discovers RiseupVPN gateways from
  the official public endpoint (`/vpn/gw/list`, `/vpn/gw/get`, `/vpn/gw/set`
  are then used through the isolated app API), builds a local profile stored in
  QSettings (`vpn/preferredLocations`, `vpn/excludedLocations`,
  `vpn/pinnedLocation`), and remembers reliable/failed servers in
  `$XDG_DATA_HOME/aevora/vpn_servers.json` (`AEVORA_VPN_MEMORY` override).
  Default profile: preferred **Miami, Montreal**; excluded **California**
  (browser city aliases are matched too). Excluded or unverified gateways are
  stopped and never reported protected; excluded location requests are
  rejected. Manual server switching pauses torrents, keeps partial files,
  rebinds the existing worker when possible, and tries allowed fallbacks.
  Poor-server health reports trigger automatic recovery only after dwell,
  grace, cooldown and switch-count limits; repeated switches are bounded.
- **Helper firewall:** the root helper receives repeated `--exclude-location`
  arguments, filters excluded OpenVPN gateways **before** building both host
  and namespace `gw_v4` nftables allowlists, and fails closed if no allowed
  gateway remains. The namespace kill switch and host-route isolation are
  unchanged.
- **Packaged UI upgrade:** packaged builds compare installed helper and worker
  SHA-256 with the AppImage copies. An older helper is blocked and the VPN
  settings dialog offers **Upgrade Riseup helper…**; the old helper
  `c90d66dc…` and worker `ad8f1ded…` were upgraded through the packaged UI
  (`pkg-live-172152`) to helper `5f2f0946…` and worker `16190f81…`. The
  installed root-owned runtime also matched the packaged files.
- **Live smart-VPN test (`smart-vpn-live-183853`, 91/91 checks passed):**
  real discovery returned 16 gateways in Amsterdam, Miami, Montreal and Paris;
  the allowed order was Miami, Montreal, Amsterdam, Paris. The live feed had
  **no California gateway**, so live exclusion was verified by the configured
  profile, rejection of `request_switch('California')`, the helper
  `--exclude-location California` argument on both first and restarted
  sessions, and both nftables `gw_v4` allowlists containing all 16 allowed
  IPs and zero excluded IPs; fake-gateway tests cover filtering a present
  California gateway. The real Ubuntu 24.04.4 desktop 6.66 GB torrent was
  measured for 45 s per allowed gateway:

  | Gateway | Location | Average | Median | Peak | Bytes delta |
  | --- | --- | ---: | ---: | ---: | ---: |
  | vpn23-mia.riseup.net (89.187.173.174) | Miami | 1533.2 KiB/s | 1332.7 KiB/s | 3204.4 KiB/s | 70,713,344 |
  | vpn10-mtl.riseup.net (199.58.83.11) | Montreal | 1196.5 KiB/s | 1192.7 KiB/s | 2032.4 KiB/s | 55,181,312 |

  The initial connection preferred Miami; a manual switch to Montreal showed
  `SWITCHING`, kept the worker socket and partial progress (71,024,640 bytes
  before to 72,482,816 after), and then downloaded at the measured Montreal
  rate. Two torrents (Ubuntu and Debian) were active at the same time
  (snapshot rates 1,589,714 B/s and 19,887 B/s). A graceful stop auto-reconnected
  to an allowed Montreal gateway; a fresh controller with the persisted
  profile honored the manual pin, rejected California again, launched the
  helper with `--exclude-location California`, and resumed the existing
  partial file. Cleanup removed the namespace, veth, nftables tables and host
  RiseupVPN processes. Speeds vary with time, peers and the free gateway; they
  are measurements, not a claim about California law or any provider policy.
- **Limits:** actual Linux reboot was not performed; the restart checks used
  closed/reopened controllers and app restarts. Automatic poor-server recovery,
  cooldown and switch limits are covered by `rc16_isolated_riseup_test.py`
  with injected health reports and real switches were exercised manually with
  the live API.

## External-app control safety gates

Aevora does not require a formal partnership and does not bundle RiseupVPN or
PrivadoVPN. External-app methods are accepted only when they use an official
API, CLI or control interface; do not use UI automation, credential extraction
or plan bypass; fail closed when the app/status/tunnel cannot be verified; do
not stop or disconnect a user-started session; and document platform limits and
provider terms. Bundling any app would require separate review and permission.

## Limits and manual checks

- Owner-reported manual acceptance on Windows passed 14/14 on 2027-01-01 with
  automatic VPN protection disabled. Windows RiseupVPN automatic protection
  remains **unsupported**: the official Windows app has no kill switch or
  Linux-style local API, so RiseupVPN on Windows detects/links only and fails
  closed. The Windows VPN error popup also truncates its message; both limits
  are documented for future correction. No verified Windows kill switch is
  claimed.
- Linux protected torrents use either the preferred separately installed
  RiseupVPN isolated namespace helper (installed through the UI and live-tested
  2026-12-30, 113/113 checks) or the isolated WireGuard helper (root approval
  needed). Windows protected torrents use the installed PrivadoVPN app through
  its official local MCP control; the final Windows installer includes this
  path, but it is adapter binding only (not isolation/OS kill switch) and **not
  live-verified** with real network/leak tests (see checklist above). Windows
  failure mode is pause/reconnect only; continue-without-VPN is hidden and
  rejected there. Windows RiseupVPN has no kill switch and fails closed. Windows
  users can instead use explicit Unprotected mode. Android has no torrent
  engine. Linux has no official PrivadoVPN app, so that app method is
  unavailable there.
- Aevora cannot verify a provider account's plan; provider servers enforce
  it. The Proton paid checkbox is a user confirmation, not an account check.
  Aevora does not bypass PrivadoVPN Free/Premium limits or RiseupVPN limits;
  the official apps enforce their own service terms.
- The helper needs `wireguard-tools`, `iproute2` and `nftables` on the host.
  Root helper installation and firewall changes require user approval.
  RiseupVPN needs its official package and polkit approval for its firewall.
- No free-provider WireGuard config auto-setup; no native OpenVPN support.
  The production RiseupVPN isolated path is live-tested on this host, but the
  Windows PrivadoVPN live network/leak test remains pending. No formal
  partnership exists and neither provider bundles or endorses Aevora;
  RiseupVPN is controlled only through its official local API after the user
  installs it.
- The helper allows only the endpoint IP resolved at activation; if a provider
  rotates the endpoint address, protection reconnects and re-resolves only
  through the helper's fixed flow. DNS changes require stopping/restarting.
- Same-user malware or a compromised user account can read the worker socket
  or OS credential store while the user is logged in; this protects against
  traffic leaks and copied vault/config files, not a fully compromised desktop.
