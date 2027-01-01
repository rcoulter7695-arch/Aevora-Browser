# Aevora 1.0.0 RC16 — Test report

Date: 2026-12-28
Branch: `rc16` (from RC15 commit `425e43e`)
Host: Linux x86-64 (EndeavourOS/Arch family), offscreen Qt for UI fixtures.

This report records what was actually run and observed. The owner's RC15
manual acceptance is preserved in `RC15-TEST-REPORT.md`. Final owner-reported
manual acceptance for RC16 completed on all three platforms on 2027-01-01 and
is recorded below.

## 2027-01-01 final manual acceptance, signature verification and release

- **Linux:** owner-reported manual acceptance passed **13/13**; automated live
  VPN/failure-mode acceptance passed **117/117**.
- **Windows:** owner-reported manual acceptance passed **14/14** with automatic
  VPN protection disabled. Windows RiseupVPN automatic protection remains
  unsupported. The Windows VPN error popup truncates its message. Both are
  recorded as limitations for future correction; the approved installer was
  not modified.
- **Android:** owner-reported manual acceptance passed **11/11**.
- **Android-to-Linux Wi-Fi sync:** passed after a manual firewalld adjustment
  on the Linux host (TCP 46318; see `LOCAL-SYNC.md`).
- **Android production signature matches RC15:**
  `android-15/apksigner verify --verbose --print-certs` passed with APK
  Signature Scheme v3. RC16 signer certificate SHA-256
  `7bb5e99047346d2a436c0bd12b8bc8a798283981a73540bbc20441a7de22035d` and DN
  `CN=Randall Coulter, O=Aevora Browser` are identical to RC15. RC16 is
  package `org.aevora.browser`, versionCode 35, versionName `1.0.0-rc16`,
  label `Aevora`; RC15 was versionCode 34, versionName `1.0.0-rc15`. APK
  assets `youtube.js` and `consent.js` match `desktop/` byte-for-byte.
  Signed APK SHA-256:
  `6c620e5dcb6dc6bfc6f30c0d1aabbd50d3cf7ba7abd4a09b9cf9d6ce4096ae7e`.
- **Preservation:** approved AppImage
  `d2043f01c64df3a6e30c6f0b8d5a5d99b69b8ff1e4be2d1a9c4400c068681087`, Windows
  installer `3e20d01dd8bb041cc6f902cb62d06e7910f4908fa20e0295d233077618361609`
  and the rollback AppImage (`170bde25…`) were not rebuilt or changed. RC15
  artifacts still verify against `../v130/SHA256SUMS-rc15`.
- **Release artifacts:** all four artifacts verified; `../v130/SHA256SUMS` now
  lists the AppImage, Windows x64 installer, Android APK and Source.zip. The
  Source.zip SHA-256 is in `../v130/SHA256SUMS`; no digest of Source.zip is
  written inside the archive itself.
- **Publication:** GitHub RC16 release notes and the five-asset list are
  prepared; nothing was published or pushed and no stable release was made.

## 2027-01-01 Linux approval and freeze

- Owner-reported latest Linux manual acceptance: all 13 checks passed.
- Automated live VPN/failure-mode acceptance
  (`.rc16-live/acceptance/failure-modes-live-100729/result.json`):
  **117/117 checks passed, 0 failures**. It covered protected two-torrent
  download, pause/reconnect with the kill switch, consented
  continue-without-VPN mode, unprotected download, automatic restore to the
  isolated worker, leak probes and host cleanup.
- Approved Linux AppImage SHA-256:
  `d2043f01c64df3a6e30c6f0b8d5a5d99b69b8ff1e4be2d1a9c4400c068681087`.
  A byte-identical copy is preserved in
  `.rc16-linux-approved-20270101/`. The rollback AppImage
  `170bde25c23c5f4820ea8e57c3311d7a4c839a20ddc8cb42d86c8d42e3e239c4`
  remains preserved. See `RC16-LINUX-ACCEPTANCE.md`.

## Automated suites run

| Area | Command/test | Result |
| --- | --- | --- |
| Source synchronization | `source_sync_test.py`; `sync_sources.py --check` | Pass — desktop, win and AppDir copies match |
| RC15 regression | `rc15_test.py`, `desktop/test.py`, `cookie_test.py`, `trusted_test.py`, `session_test.py`, `popup_test.py`, `github_test.py`, `claude_auth_test.py`, `claude_live_test.py`, `rc14_test.py`, `address`, `compact`, `default`, `download`, `features`, `gmail`, `navigation`, `password`, `quick`, `rc8`, `scroll_windows`, `shield_logo`, `startup`, `uninstall`, `vendor`, `youtube`, `local`, `sync`, `bookmark`, `import`, `import_ui`, `pair`, `video`, `player` | Pass after fixture updates described below |
| RC15 regression fixes | `private_test.py` with isolated HOME; `android_session_test.py` fixture updated for RC16 pause hooks | Pass |
| Torrent fixtures | `torrent`, `recall`, `resume`, `ssd` with explicit `protected_mode=lambda:False` fixture opt-out | Pass |
| RC16 passwords | `rc16_password_test.py` | Pass (3.1 s) |
| RC16 printing | `rc16_printing_test.py` | Pass (13.6 s) |
| RC16 VPN | `rc16_vpn_test.py` (unit, controller/fake helper, worker RPC, unprivileged netns WireGuard/nftables leak tests) | Pass (3.6 s) |
| RC16 PrivadoVPN app | `rc16_privado_app_test.py` (fake local MCP server, fake adapter, injected launcher, Windows controller/Transfers paths) | Pass |
| RC16 RiseupVPN app | `rc16_riseup_app_test.py` (fake local web API/token, fake process/route probes, injected launcher, legacy controller/Transfers paths) | Pass (2026-12-28; rerun pass 2026-12-29) |
| RC16 production isolated RiseupVPN | `rc16_isolated_riseup_test.py` (helper/installer safety, isolated controller, fail-closed, recovery, worker rebind, VpnController default, Transfers remote worker) | Pass — 8/8 groups (2026-12-29) |
| RC16 Phase 2 | `rc16_phase2_test.py` (conditional filter refresh, Guard decision cache, scriptlets, embedded YouTube fixture) | Pass (2026-12-29) |
| Download Shield (2026-12-31) | `download_shield_test.py`, `download_test.py` (real ClamAV EICAR/clean/archive scans, fake-scanner failure/timeout/UI cases, WebEngine staging, ClamAV install/age) | Pass |
| Torrent recovery (2026-12-31) | `torrent_recovery_test.py` (stall/slow grace, pause/resume, progress reset, cooldowns, DHT nudge, tracker interval respect, worker maintenance) | Pass |
| Final verification (2026-12-31) | 53 test scripts + `sync_sources.py --check` = 54/54 checks, final `build-linux.sh` packaged verification and offscreen self-test | Pass |
| Multimedia/browser/scan measurements (2026-12-31) | `.rc16-live/phase4` matrix, startup/page-load benchmarks, ClamAV scan-cost benchmark | Measured; see final section |
| RC16 isolated RiseupVPN prototype | `.rc16-live/proto/proto_test.py` via `local-test-runner.sh` (real RiseupVPN 0.26.12rc3, OpenVPN, libtorrent worker, owned test namespace) | Pass — 115/115 checks (2026-12-29) |
| Android session | `android_session_test.py` | Pass |
| Android JVM | `AiSitesTest`, `LoginTest`, `PasswordDataTest`, `TrackerTest` | Pass |
| Desktop packaging | `bash build-linux.sh` (AppImage build, file verification, packaged offscreen self-test) | Pass |
| Windows packaging | NSIS build, 7-Zip listing, Wine install/upgrade/uninstall | Pass |
| Android packaging | `javac`, `d8`, `aapt2`, `zipalign`, badging check; signed APK `apksigner` verification | Pass; production signature matches RC15 |

### Fixture updates required by RC16 behavior

- RC16 protected torrents are the default and require an original magnet or
  `.torrent` source. Four low-level legacy fixtures (`torrent_test.py`,
  `recall_test.py`, `resume_test.py`, `ssd_test.py`) call `Transfers.start`
  directly without a source. They now explicitly opt out with
  `w.vpn_controller.protected_mode = lambda: False` (documented in each file).
  No production fail-closed check was weakened.
- `android_session_test.py` extracts `Main.onPause()` and compiles it against
  a stub. Its `Passwords` stub now provides `pauseNow()` and
  `onActivityPause(Object)` to match the RC16 `Main.java` pause hooks.
- `private_test.py` assumes a fresh profile without saved cookies; it passes
  with an isolated temporary HOME/XDG config, matching the RC15 test-report
  isolation procedure.

## RC16 VPN leak and kill-switch results

`vpn/netns_leak_test.py` (unprivileged `unshare -Urn`, WireGuard peer, nftables):

| Check | Result |
| --- | --- |
| `wireguard_tunnel_works` | PASS |
| `direct_physical_blocked` | PASS |
| `direct_dns_blocked` | PASS |
| `tunnel_dns_works` | PASS |
| `ipv6_blocked` | PASS |
| `ipv6_no_global_addresses` | PASS |
| `killswitch_direct_blocked_when_down` | PASS |
| `tunnel_unavailable_when_down` | PASS |
| `killswitch_dns_blocked_when_down` | PASS |
| `tunnel_dns_unavailable_when_down` | PASS |

`vpn/worker_test.py` under unprivileged netns:

`WORKER_OK add/status/pause/resume/limits/files/prioritize/remove/shutdown`

`rc16_vpn_test.py` additionally passed: strict WireGuard validation (hooks,
unknown options, malformed keys/endpoints rejected), provider classification
for hide.me/PrivadoVPN/Windscribe/Mullvad/IVPN, OpenVPN `.ovpn` rejection
message, Proton Free block, generic provider acceptance, activation approval,
timeout and auth failure paths, protected start fail-closed, pause on
protection loss and resume only when restored, explicit Unprotected path,
worker RPC, and the 10 real netns checks above.

**Not verified live:** root helper installation, `pkexec` approval UI, host
firewall/netns activation as root, UDP forwarding/NAT on a real WireGuard
peer, live Proton paid or free provider integration, auto-reconnect against a
real provider, and disconnect/restore of `net.ipv4.ip_forward` on the host.
These need administrator approval and manual testing. No free provider
WireGuard config integration was claimed or tested (see `VPN.md`).

## PrivadoVPN installed-app tests (additional RC16 integration)

`rc16_privado_app_test.py` passed on 2026-12-28 using a fake local HTTP MCP
server (JSON and SSE responses, session header and expiry handling), fake
adapter lookup and an injected launcher. Checks passed:

- Windows detection from candidate paths and missing-app detection; Linux
  detection reports no official desktop app and an official link; official
  Windows/Android download URLs; no UI-automation APIs in the source; MCP
  client rejects non-localhost hosts, invalid ports and undocumented tool names.
- MCP client `initialize` / `notifications/initialized` / `tools/list` /
  `tools/call` for the documented tools; session re-initialization after HTTP
  404; JSON and SSE response parsing.
- `vpn_get_status` parsing from JSON, human-readable text and nested fields;
  unknown/unparseable status fails closed (manual prompt, no torrent start).
- Automatic launch when the MCP server was unreachable, automatic `vpn_connect`,
  active adapter verification, repeated ensure without duplicate connect, and
  Aevora-owned disconnect through `vpn_disconnect`.
- A user-started PrivadoVPN session (`connected=True` before ensure) causes no
  `vpn_connect` and no `vpn_disconnect`; disabling protection leaves it
  connected. The same holds for a manual connect after automatic-connect
  failure.
- Missing app shows the official Windows download page and starts no torrent;
  unreachable MCP prompts manual/enable-MCP instructions and starts no torrent;
  missing required official tools fail closed; missing adapter fails closed
  (and restores an Aevora-owned connection, never a user session).
- Loss of connection marks protection `RECONNECTING`, triggers automatic
  `vpn_connect` retry and returns to `PROTECTED`; MCP control loss reports
  paused protection; adapter IP change stops protection (`ERROR`).
- `VpnController` Windows default backend, Protected/Unprotected switch,
  backend selection, missing-app download prompt and Linux app-method refusal.
- `Transfers` app-protected session options: `interface=<PrivadoVPN adapter IP>`,
  `upnp=False`, `natpmp=False`, `lsd=False`, `ipv6=False`; fail-closed start;
  pause on `RECONNECTING`; refused resume while not protected; resume on
  restoration; error stop on adapter change; auto-disconnect on/off.

**NOT verified live (important):** no real Windows PrivadoVPN installation,
MCP server response, VPN adapter, live connection, DNS/IPv6 leak test,
firewall capture, auto-reconnect against PrivadoVPN, or native Windows run was
performed. The build host is Linux without PrivadoVPN. The Windows app path is
implemented and fake-MCP tested only; do not describe automatic protection as
live-verified until the manual checklist in `VPN.md` is completed. Linux has
no official PrivadoVPN desktop app; Android Aevora has no torrent engine and
PrivadoVPN Android has no official third-party connect API (documented, no UI
automation).

## RiseupVPN installed-app tests (preferred free external app)

`rc16_riseup_app_test.py` passed on 2026-12-28 using a fake local HTTP server
implementing RiseupVPN's official Linux web API, a fake user-owned 0600 token,
fake process/route/tunnel probes and an injected launcher. Checks passed:

- Linux/Windows/Android detection and official download links; source contains
  no UI-automation APIs and only official `/vpn/status|start|stop|quit` routes;
  token reader rejects missing, non-regular, wrong-owner, group/world-readable,
  short and malformed tokens; API client connects only to `127.0.0.1` with a
  valid port and sends the `X-Auth-Token` header.
- Startup readiness gate ignores stale log markers, waits for the new
  `Updating status in context` marker (or fails closed on timeout/init error),
  and prevents `/vpn/start` before backend initialization.
- Automatic launch with `--web-api --web-port <random port>` (not
  `--start-vpn`), automatic `/vpn/start`, verification of `on` status plus an
  active VPN route, repeated ensure without duplicate connect, and owned
  disconnect via `/vpn/quit` (with stop fallback).
- User-started connected session is reused with no start/quit/stop; disconnect
  leaves it connected. Running app without API, missing app, failed launch,
  bad token, missing VPN route, conflicting VPN route and Windows/Android
  platform limits all fail closed without starting torrents; prompts retain
  manual Retry/Cancel behavior.
- Automatic reconnect relaunches only an Aevora-launched/owned app with
  readiness gating and backoff; a user-started session loss is not restarted or
  disconnected. Shutdown/auto-disconnect option leaves an owned session when
  auto-disconnect is off.
- Linux default backend `riseup-app` only when no WireGuard config exists;
  existing WireGuard config still defaults to `wireguard`; Windows default
  remains `privado-app`; missing-app and Unprotected behavior.
- `Transfers` Riseup-protected session uses `upnp=False`, `natpmp=False`,
  `lsd=False`, `ipv6=False`, `interface=''` (system default route), fails closed
  before start, pauses on `RECONNECTING`, refuses resume while unprotected,
  resumes after restoration and honors auto-disconnect on/off.

**NOT verified live (important):** no real RiseupVPN gateway connection,
tunnel route, firewall/leak capture, DNS/IPv6 leak check or actual EndeavourOS
auto-reconnect was completed. The Linux app path is implemented and fake-API
tested only; do not describe it as live-verified until the manual checklist in
`VPN.md` completes. Windows RiseupVPN has no kill switch/Linux API and fails
closed; Aevora Android has no torrent engine (detection/link helpers only).

### Live EndeavourOS RiseupVPN test attempt (2026-12-29)

After owner-approved privileged setup (`riseup-vpn 0.25.8-2` installed from
the official-source local package, `bitmask-root` helper and polkit action
present, firewalld restarted with unchanged config, Proton VPN packages/daemon
preserved), `live_check.py` was run with the bundled Python 3.12 runtime and
the fixed-function root monitor restarted without repeating installs.

Runs `160243` and `163702` launched `/usr/bin/riseup-vpn --web-api`,
authenticated to the local API, reached Riseup status `starting`, and Riseup
launched its firewall and OpenVPN. OpenVPN failed TLS against all whitelisted
Riseup gateways (`RECONNECTING: tls-error`), `/vpn/status` never became `on`,
and the protected torrent stayed paused. No tunnel route or torrent traffic
was observed.

Cause: the installed 0.25.8 binary embeds a Riseup/LEAP CA certificate that
expired 2026-11-02 19:10 UTC, while `api.black.riseup.net:9001` and the
gateways now present a certificate chain from a new LEAP Root CA created
2026-11-03. The app logs `x509: certificate signed by unknown authority` for
the geolocation API and OpenVPN reports TLS errors. The AUR `riseup-vpn`
package is still 0.25.8-2.

Cleanup ran `bitmask-root firewall stop`; post-run snapshots show only the
original firewalld ruleset, empty iptables tables, normal routing/public IP,
unchanged firewalld public zone, and the Proton VPN daemon still running. No
tunnel was established, so leak/DNS/IPv6/forced-disconnect checks were not
reached. Evidence is in `.rc16-live/evidence/run-163702/` and
`.rc16-live/evidence/run-160243/`. RiseupVPN live protection remains NOT
live-verified in RC16 until a build with the rotated LEAP Root CA is tested.

### Isolated RiseupVPN namespace prototype (2026-12-29)

The `.rc16-live/proto/` prototype ran the real RiseupVPN package, its OpenVPN
processes and the libtorrent worker inside a dedicated `aevora-riseup-proto`
network namespace. Host `wlan0` routing and firewalld were left alone; only
running traffic was allowed to the gateway/DNS/API endpoints through the
protected veth pair. Run `202833` (evidence `.rc16-live/evidence/proto-202840/`)
passed **115 of 115 checks** and finished with `ALL_PROTO_CHECKS_PASSED`:

- Baseline and final host checks: public IP unchanged (`75.91.157.54`), default
  route `dev wlan0`, firewalld active, Proton VPN daemon alive, IPv4 forwarding
  restored to `0`.
- Connected and DNS-locked phases: VPN public IPv4 (`199.58.83.12`), IPv6
  blocked, DNS through the tunnel, namespace-only tunnel route and `bitmask`
  rules, no host `bitmask` rules, host guard table, namespace `nsswitch.conf`
  and hidden systemd-resolved socket, non-root namespace user processes.
- Torrent phase: worker socket ready, bound to the tunnel IPv4, inside the
  namespace, and peer/tracker traffic observed while the host stayed on its
  normal route.
- Graceful stop/reconnect: tunnel removed, all leak probes blocked (IPv4, IPv6,
  default/external DNS, tracker TCP, peer TCP, DHT UDP), kill-switch guard
  present, no active tunnel route or global IPv6, worker survived, reconnect
  rebound the worker and torrent traffic resumed.
- Unexpected `SIGKILL` crash: the daemon watchdog detected that no OpenVPN
  process was alive, removed the stale DOWN `tun0` interface and its local
  route, and logged `WATCHDOG removed stale tun0 (OpenVPN not running)`. All
  leak probes remained blocked, the kill-switch guard was present, no active
  tunnel route remained, the worker survived, and supervisor recovery called
  `/vpn/start` to reconnect; torrent traffic resumed.
- Cleanup: removed only run-tagged resources (namespace processes, host nft
  table `aevora_riseup_proto`, netns `aevora-riseup-proto`, `aevrh0` veth,
  `/etc/netns/aevora-riseup-proto`), restored `ip_forward=0`, and left
  firewalld and the Proton VPN daemon running.

This verifies the isolated prototype with the real package. The production
`RiseupIsolatedController` uses the same design; its unit/integration suite
passed, and on 2026-12-30 the production helper was installed through the
browser UI and live-tested as root with polkit approval (see below). The
legacy host-wide controller is retained for injected tests only.

## RC16 desktop acceptance corrections (2026-12-30)

- **Automated acceptance:** `rc16_acceptance_test.py` passed: Downloads/VPN
  layout and provider-group separation, installer staging/error classification
  and detection, PIN create/unlock/master backup/existing-vault upgrade and
  unavailable-keyring safety.
- **Downloads/VPN screenshots:** real xcb captures at 100%, 125%, 150% and
  200% scaling, narrow widths and error text are in
  `.rc16-live/acceptance/screens/` (`downloads-*.png`, `vpn-settings-*.png`,
  `vpn-settings-error-*.png`). The main Downloads panel has a compact status
  and separate scrollable `VPN settings…` dialog; only selected provider
  settings show and the MCP port is hidden for RiseupVPN. Text, wrapping,
  scrolling and buttons were visually inspected.
- **RiseupVPN helper install through UI:** `.rc16-live/acceptance/install_via_ui.py`
  drove the real Downloads → VPN settings → Install button with the desktop
  polkit prompt. Root-owned files verified: `/usr/local/libexec/aevora-riseup-helper`
  SHA-256 `7bacb870bc1b287efc2fbc12b149930849fd4954bf5a54cc0906de3814adb395` and
  `/usr/local/libexec/aevora-vpn-worker.py` SHA-256
  `ad8f1dedd99f4f603b63adaa709a2949f617751d2498bbf967e10328910c5de3`; helper
  detection reports installed. Install errors now capture stdout/stderr,
  distinguish cancellation codes 126/127 from execution failures, and show
  plain detailed messages.
- **Production isolated RiseupVPN live test:** `.rc16-live/acceptance/live_prod_riseup_test.py`
  run `163000` passed **113/113 checks** using the installed helper,
  `RiseupIsolatedController`, real RiseupVPN/OpenVPN and the libtorrent worker.
  The test found and fixed a startup race where RiseupVPN refused `/vpn/start`
  before backend initialization; `ensure()` now retries start with a bounded
  delay. Results: public VPN IPv4 `199.58.83.12` vs host `75.91.157.54`, DNS
  via tunnel, IPv6 blocked, guard table and namespace-only tunnel, no host
  tunnel/bitmask, leak probes all blocked during graceful stop and OpenVPN
  `SIGKILL` (IPv4, IPv6, DNS, tracker TCP, peer TCP, DHT UDP), automatic
  reconnect after stop (new tunnel IP `10.42.0.218`) and after crash
  (`10.42.0.161`), worker rebind with peer traffic after each reconnect,
  non-root namespace processes, unchanged firewalld and Proton daemon, and
  clean tagged cleanup with host IP/route unchanged and `ip_forward=0`.
  Evidence: `.rc16-live/acceptance/riseup-live-163000/`.
- **YouTube graphical verification:** `desktop/youtube.js` changes preserve
  Skip Ad controls and player overlays, improve pre-roll/mid-roll/unskippable
  and embedded fixtures, restore playback rate/mute and handle ended ads.
  `video-test.cjs`, `youtube_test.py`, `rc16_phase2_test.py` and
  `desktop/video_test.py` passed. Real xcb watch test
  (`jNQXAC9IVRw`, `.rc16-live/acceptance/youtube-live.json`) reached ready 4,
  played/seeked/fullscreen with 0 dropped frames and rate 1; embedded iframe
  fixture (`.rc16-live/acceptance/embed-check.out`) played with 95→156 frames
  and 0 dropped. Signed-in YouTube ad behavior was not tested because no
  account/cookies were supplied; direct top-level embed navigation did not
  load media in CDP, while the embedded iframe passed.
- **Password PIN graphical workflow:** `.rc16-live/acceptance/pin_capture.py`
  on real xcb with live `secret-service` keyring created a 4-digit PIN vault,
  saved a login, unlocked with PIN, rejected a wrong PIN and cleaned test data.
  Screenshots are in `.rc16-live/acceptance/screens/` (`vault-new.png`,
  `pin-create-100.png`, `pin-unlock-100.png`, `pin-unlocked-100.png`,
  `pin-unlocked-pin-100.png`). The production dialog offers explicit PIN and
  master-password choices plus an existing-vault protection group; when the
  keyring is unavailable the PIN option is disabled and master-password rules
  remain.
- **Regression:** `rc16_acceptance_test.py`, `rc16_isolated_riseup_test.py`,
  `rc16_riseup_app_test.py`, `rc16_vpn_test.py`, `rc16_phase2_test.py`,
  `youtube_test.py`, `rc16_password_test.py`, `desktop/video_test.py`,
  `desktop/test.py`, `video-test.cjs` and `sync_sources.py --check` passed.
  Two full bundled-suite runs (50 test files each) were made: the first
  exposed a login-prompt probe throttle across same-URL reloads in
  `password_test.py`; `desktop/aegis.py` now resets the probe key on `sync()`
  and `password_test.py` passed standalone. The second full run passed 49/50
  plus `sync_sources.py`; the one failure was network-dependent
  `claude_live_test.py` (Google sign-in page behavior), which passed on a
  standalone rerun. No project logic failure remains. Logs:
  `.rc16-live/logs/full-suite-bundled.log`, `.rc16-live/logs/full-suite-console.log`.

## Password security checks

`rc16_password_test.py` passed:
- RC15 v1 vault unlock and atomic migration to v2; failed migration keeps the
  original v1 bytes.
- Master-password change preserves logins and both wrappers.
- PIN wrapper uses PBKDF2-HMAC-SHA256 600,000 iterations plus an HMAC mix with
  a random 32-byte OS pepper; wrong PIN fails; a copied v2 vault with the
  pepper missing cannot PIN-unlock (master password still works).
- PIN change rotates the pepper and removes the old entry; PIN removal
  requires a master password; adding/removing protection requires current
  re-authentication.
- Attempt throttling: 5 failures then 30/60/120/300 s delays and lockout.
- Auto-lock helper and `lock_all()` session clearing.

Benchmark of the unlock KDF (3 samples, packaged Python 3.12.10 runtime):
101.1 ms, 101.7 ms, 101.7 ms per PBKDF2 derivation (600,000 iterations,
PIN “1234” with a random salt).

**Verified on desktop 2026-12-30:** a real xcb UI run with the live GNOME
Secret Service keyring covered 4-digit PIN creation, saving a login, PIN
unlock and wrong-PIN rejection (`.rc16-live/acceptance/pin_capture.py`).
**Not verified:** Windows DPAPI or Android Keystore physical-device flows;
UI-driven migration from a copied RC15 profile during this session (migration
logic and atomic failure path are unit tested).

## Printing checks

`rc16_printing_test.py` passed: validation, preview, page ranges, PDF output,
orientation, paper sizes, scale, backgrounds on/off, grayscale, headers and
footers, cancel/cleanup, main menu entry, Ctrl+P shortcut, `window.print()`
and right-click menu wiring. Packaged AppImage self-test passed. On this
offscreen host no physical printers were reported; physical printing,
CUPS spooler behavior, duplex hardware output and copies on real printers
were not tested. Android print code compiled and badging passed; device
printing/preview/Save as PDF are pending.

## Migration and profile checks

- Password vault migration is covered by unit tests (see above).
- Wine Windows upgrade installed RC16 over RC15 in the same
  `%LOCALAPPDATA%\Programs\AegisPreview`, matched updated sources (`aegis.py`,
  `vpn.py`, `printing.py`), and preserved a profile marker file under
  `AppData/Roaming/Aegis/Browser/`. Uninstall kept the profile marker.
- Linux AppImage was built and its packaged offscreen self-test passed.
  The existing installed RC15 package was not overwritten; no package was
  published.
- Android production-signed APK verification: the signed APK reports
  `package: name='org.aevora.browser' versionCode='35'
  versionName='1.0.0-rc16'`, `application-label:'Aevora'`, minSdk 28,
  targetSdk 35; its signer certificate matches RC15. Owner-reported manual
  acceptance passed 11/11.

## Performance measurements on the build host

On 2026-12-29, five isolated-HOME offscreen runs of `benchmark.py` with the
packaged Python 3.12.10 runtime (`desktop` and
`.linux-build/AppDir/usr/app` on PYTHONPATH) were run before and after the
compiled-filter cache change. The cache lives in the profile
(`~/.local/share/aegis/engine.bin` with `engine.json`), keyed by filter-list
SHA-256 and `adblock` version.

| Set | Run | Window ready (ms) | Local 500-paragraph page load (ms) | Peak parent RSS (KiB) |
| --- | ---: | ---: | ---: | ---: |
| Before cache | 1 | 479 | 31 | 439,140 |
| Before cache | 2 | 466 | 32 | 438,320 |
| Before cache | 3 | 465 | 29 | 438,676 |
| Before cache | 4 | 467 | 29 | 439,388 |
| Before cache | 5 | 467 | 32 | 439,432 |
| After cache | 1 (cold, writes cache) | 525 | 29 | 444,636 |
| After cache | 2 (warm) | 335 | 30 | 412,356 |
| After cache | 3 (warm) | 346 | 29 | 411,908 |
| After cache | 4 (warm) | 338 | 30 | 411,756 |
| After cache | 5 (warm) | 335 | 30 | 411,168 |

Before-cache median: **467 ms** window ready, 29–32 ms local page load,
438,676 KiB peak RSS. After-cache all-five median: **338 ms** (warm runs
2–5 median 336.5 ms), 29–30 ms local page load, 411,908 KiB all-five median.
The first run after the change is one-time slower because it compiles and
writes the 7.2 MB serialized engine. These figures describe only this build
host and offscreen mode; they are not a comparison against RC15 or a real
GPU/desktop session. Earlier 2026-12-28 runs measured median 449 ms window
ready and ~436 MiB. Test-wall durations: password suite 3.1 s, printing suite
13.6 s, VPN suite 3.6 s. RiseupVPN app suite passed on 2026-12-28 (fake local
API/token and route probes). Isolated prototype passed 115/115 checks on
2026-12-29 (real package in a test namespace).

## RC16 Phase 2 measurements (build host, 2026-12-29)

The Phase 2 checks ran on the EndeavourOS host with RTX 4070 driver 620.85.02
and the bundled Python 3.12.10 runtime. Graphical checks used `xcb` on
`DISPLAY=:0`; no artifacts were published.

### Optimizations and targeted tests

- `rc16_phase2_test.py` passed: HTTP ETag 304 refresh, Guard decision cache,
  scriptlet injection fixture, embedded YouTube fixture.
- Guard `denies()` microbenchmark (3,600 repeated URL/source/type calls):
  10.63 µs before cache, 0.79 µs after cache (~13x). Cache limit 8,192;
  engine swap clears it; key includes guard flags/exceptions.
- Login prompt probe: same active page/URL JS probe throttled from 1.2 s to
  4.0 s; URL changes still probe immediately.
- Filter refresh: conditional ETag GET with `--compressed`, cached list files,
  no compile/write when both lists are 304 unchanged. Scriptlet cache cold
  parse 21.37 ms; warm reload 4.61 ms (includes SHA-256 of 3.6 MB filter text).
  Filter engine compile remains ~205 ms cold.
- HTTP cache bounds: 64 MiB for private/trusted memory caches; 256 MiB for
  saved disk profile cache.
- Scriptlets: 45 `##+js(...)` rules parsed from shipped filters; safe subset
  implemented; unsupported entries ignored; fixture verified GPC false,
  localStorage value, matching script removal, and no effect on another host.

### Graphical startup and website loading

| Measurement | Result |
| --- | ---: |
| Cold filter cache window exposed (`xcb`) | 832 ms |
| Warm filter cache window exposed (`xcb`) | 563 ms |
| Import Python/Qt modules | ~70 ms |
| Window construction + show, warm | 476 ms total / 402 ms window |
| Cold-profile startup to loaded DuckDuckGo homepage | 1,570 ms |

Fresh-profile CDP site loads (Aevora QtWebEngine 6.140.0 / Chromium 140 vs
installed Brave 159.1.101.68 / Chromium 159; default privacy settings, no
extensions, same four sites, single run):

| Site | Aevora (ms) | Brave (ms) |
| --- | ---: | ---: |
| example.com (first load) | 219 | 247 |
| example.com (second load) | 13.7 | 10.7 |
| en.wikipedia.org/wiki/Web_browser | 855 | 462 |
| duckduckgo.com | 591 | 298 |
| github.com | 1,164 | 709 |
| youtube.com | 1,980 | 2,336 |

These are single-run network-dependent values, not a statistically controlled
comparison. Only Brave was installed as a competitor.

### GPU, video decode and playback

- Actual `xcb` WebGL: `ANGLE (NVIDIA Corporation, NVIDIA GeForce RTX
  4070/PCIe/SSE2, OpenGL 4.5.0)`, WebGL2 enabled; Brave reports the same
  renderer. `nvidia-smi`: RTX 4070, driver 620.85.02, 12,282 MiB.
- `vainfo` reports NVDEC H.264, HEVC, VP9 and AV1 VLD profiles; FFmpeg VA-API
  decoded the 720p H.264 fixture (120 frames).
- QtWebEngine bundled Chromium 140: `canPlayType` for H.264/AVC is empty
  (Brave reports `probably`); VA-API warning says `Should skip nVidia device
  named: nvidia-drm`. Hardware video decode inside QtWebEngine is not active.
  WebM VP9 played 640×360 at 30 fps: 90 frames, 0 dropped, software decode.
- Real YouTube watch (`https://www.youtube.com/watch?v=jNQXAC9IVRw`) loaded
  and played (320×240 source, 19.021 s): frame count advanced, seek to ~9.46 s,
  fullscreen entered and exited, 0 dropped frames, no ad-showing class.
- Real embedded YouTube iframe (`/embed/jNQXAC9IVRw`) in a synthetic host page
  reached readyState 4, advanced 158 → 218 frames, 2 dropped frames, muted
  autoplay, script active, no ad-showing class. Direct top-level navigation to
  `/embed/` did not load media (expected YouTube embed behavior); iframe works.
- Login pages loaded without Guard error pages: GitHub (1 password input),
  Google Accounts (1), Proton Account, DuckDuckGo. No credentials submitted;
  signed-in YouTube/mid-roll/actual ad inventory was not available for test.
- Synthetic fixtures cover pre-roll, mid-roll `.ad-interrupting`, unskippable
  short-ad acceleration/restore, skip buttons, embedded ID parsing, ad renderer
  pruning and player/next response cleaning.

### Tabs (RAM and CPU)

Local isolated 120-paragraph fixture tabs, `xcb`, 1220×780, private profile;
PSS/RSS sum over the app process tree; idle CPU sampled over 4 s:

| Tabs | Processes | PSS (MiB) | RSS (MiB) | Idle CPU |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 5 | 573.9 | 813.5 | 0.50% |
| 5 | 9 | 622.3 | 1,195.1 | 0.75% |
| 10 | 14 | 653.6 | 1,647.8 | 0.75% |
| 20 | 24 | 705.4 | 2,531.5 | 1.00% |

RSS double-counts shared Chromium memory; PSS is the comparable figure. The
pages are local fixtures, not real sites, and the parent Qt/Python baseline is
large (~476 MiB PSS with one tab in this profile).

### PIN and printing status

- `rc16_password_test.py` passed again: v2 AES-256-GCM + PBKDF2 600,000 and
  OS pepper (32 random bytes) for 4+ character PIN; wrong PIN rejected;
  copied vault without pepper cannot PIN-unlock; throttling; PIN change rotates
  pepper; removal; password change/migration. PIN is never the sole secret;
  losing the OS credential store removes PIN unlock, so keep a master password.
- `rc16_printing_test.py` passed again: validation, preview, PDF, page ranges,
  paper sizes/orientation, margins/scale, backgrounds/grayscale, headers/
  footers, cancel cleanup, menu, Ctrl+P, right-click and `window.print()`.
  No physical printer was present in the offscreen host; physical CUPS print,
  duplex/copies on hardware, Windows and Android device printing were not
  tested.

## Security review findings (RC16 changes)

- VPN helper: strict single-peer parser rejects hooks/unknown keys, runs no
  shell, uses fixed interface/table names, verifies client PID/start time,
  drops worker to the calling user (refuses root), uses a local UNIX socket,
  and exposes only status/down/reconnect on its root control socket. Full
  live root daemon activation was not tested (approval not granted).
- Fixed during review: uninstaller referenced `aevveth0` instead of the
  helper's `aevvh0` veth name; corrected to `aevvh0` (the peer veth is also
  removed when the namespace is deleted). Removed one dead no-op line in the
  helper's WireGuard setup.
- Provider policy: Proton Free blocked; Proton paid requires explicit user
  confirmation; no subscription bypass; no untrusted public VPN servers; no
  free provider silently selected; OpenVPN rejected clearly rather than
  partially supported.
- PrivadoVPN app integration: only official local MCP HTTP controls; client
  hard-codes 127.0.0.1 and validates the port, sends no remote requests and
  restricts tool names to the documented set; no UI automation or credential
  access. Fail-closed on unknown status, missing tools/adapter or unreachable
  control. Ownership tracking guarantees `vpn_disconnect` is only called for
  sessions Aevora started. Windows torrent isolation uses adapter IPv4 binding
  plus status monitoring, not a kernel namespace; live network/leak test is
  still pending.
- RiseupVPN app integration: production Linux default is the isolated
  namespace helper/controller (fixed tagged resources, local API relay,
  privilege drop, DNS lock, tagged cleanup, fail-closed, no silent host-wide
  fallback); the legacy host-wide controller is kept only for injected tests.
  Only official localhost web API endpoints and a user-owned `0600` token file
  are used; no UI automation, bundled app, account or plan bypass. Windows/
  Android fail closed. Live root/polkit production helper activation passed on
  2026-12-30 (113/113 checks) and in the 2026-12-31 follow-up (91/91 smart-VPN
  checks plus the 10/10 packaged restart recheck); the earlier pending statement
  is superseded by those results.
- VPN config storage: OS credential store only; session-only fallback never
  writes config to QSettings/disk; logs/errors avoid private keys.
- Password vault: short PIN never sole secret; OS pepper HMAC; GCM AAD binds
  wraps/data to vault ID; PBKDF2 iteration bounds; atomic writes; throttling;
  auto-lock; re-auth for protection changes.
- Printing: URL schemes restricted to printable page schemes; temp overlay
  files cleaned on finish/error/cancel; no silent print; Android print
  errors caught; duplicate JS print requests throttled.
- Remaining limits: same-user malware can access unlocked memory, worker
  socket or OS credential store while logged in; helper lock file/root daemon
  behavior on a multi-user machine needs manual validation; Windows installer
  is unsigned; no independent audit.

## Artifact verification

> Historical 2026-12-30 snapshot. Final RC16 artifacts and verification are in
> the "2027-01-01 Windows, Android and release verification" section above and
> in `../v130/SHA256SUMS`.

The Linux AppImage was rebuilt on 2026-12-30 from final synced sources; the
Windows installer, Android APK and source archive were not rebuilt in this turn
and must be rebuilt before publishing. Nothing was published; RC15 was not
overwritten.

- `Aevora-1.0.0-rc16-x86_64.AppImage`: rebuilt by `bash build-linux.sh` on
  2026-12-30; packaged file verification and packaged offscreen self-test
  passed (`Passed`); SHA-256
  `170bde25c23c5f4820ea8e57c3311d7a4c839a20ddc8cb42d86c8d42e3e239c4`.
  `../v130/SHA256SUMS` AppImage line updated and verified with `sha256sum -c`.
- `Aevora-1.0.0-rc16-Windows-x64.exe`: older NSIS build; Wine checks passed
  earlier, but not rebuilt after Phase 2 sources.
- `Aevora-1.0.0-rc16-Android.apk`: **blocked** — requires
  `bash sign-android-release.sh` in a local terminal to enter the keystore
  password for `~/.local/share/aevora-signing/android-release.p12`; expected
  signer SHA-256
  `7bb5e99047346d2a436c0bd12b8bc8a798283981a73540bbc20441a7de22035d`.
  Unsigned aligned APK verified at `aligned.apk` (not a release artifact).
- `Aevora-1.0.0-rc16-Source.zip`: older source archive; not rebuilt after
  Phase 2 sources and docs.

## Packaged AppImage worker-runtime correction (2026-12-30)

Manual testing of the rebuilt AppImage failed with
`RuntimeError('Worker Python runtime is missing or not executable.')`. The
worker Python path was the transient AppImage mount path
`/tmp/.mount_Aevora.../usr/bin/python3.12`. The mount is owned by the user and
is not usable by the root helper after dropping privileges; the path also
expires when Aevora closes.

The fix installs a root-owned runtime at
`/usr/local/libexec/aevora-worker-runtime/` containing `bin/python3.12`,
`lib/libpython3.12.so.1.0`, the Python 3.12 standard library and
`app/libtorrent`. The helper checks root ownership, no group/world write, no
symlinks and libtorrent before starting the worker as the unprivileged user
with `-u -I -S -B`. The helper validates the fixed installed paths. Both VPN
installers install or upgrade the runtime atomically, and uninstallers remove
it only when both helpers are absent. The controller uses the fixed installed
paths and fails with a reinstall/upgrade message when the runtime is missing.
Host-session detection now ignores RiseupVPN processes in another network
namespace.

Evidence from the final packaged AppImage
(`Aevora-1.0.0-rc16-x86_64.AppImage`, SHA-256
`170bde25c23c5f4820ea8e57c3311d7a4c839a20ddc8cb42d86c8d42e3e239c4`):

- `build-linux.sh` passed package verification and packaged self-test.
- `.rc16-live/acceptance/pkg-live-203414` passed 131/131 checks with 0
  failures. Checks covered installed helper/runtime SHA-256 matches and
  root-owned runtime checks, real torrent download through the packaged UI,
  worker running under the installed runtime with no mount path, graceful
  stop with held-down leak probes (IPv4, IPv6, DNS, tracker TCP, peer TCP and
  DHT UDP), automatic reconnect after graceful stop, OpenVPN SIGKILL crash
  recovery, crash-down guard/no-route snapshot, clean close and mount removal,
  installed runtime import after mount removal, app restart and protected
  download again, and host public IP, default route, firewalld and Proton VPN
  preserved.
- `.rc16-live/acceptance/pkg-live-173335` recorded the packaged UI upgrade
  from helper `7bacb870bc1b287efc2fbc12b149930849fd4954bf5a54cc0906de3814adb395`
  to `c90d66dc6fd37b8bb0945bc7c76446ebfd909693a953819d7e88799a99af60b2` and
  runtime installation.
- After OpenVPN SIGKILL, the tunnel was restored in under one second, faster
  than outbound leak probes could start. The down snapshot confirmed the guard
  table and no active tunnel route. Full outbound leak probes passed during
  the held graceful-down test.
- An actual Linux reboot was not performed. Runtime independence from the
  AppImage mount was verified after closing and restarting Aevora and after
  removing the mount.

### Final performance and usability corrections (2026-12-30)

- `.rc16-live/acceptance/pkg-live-203414` on the final AppImage
  (`170bde25...`) passed **131/131 checks** with 0 failures. Helper and
  worker installed at `/usr/local/libexec/` match the packaged AppImage
  (`c90d66dc...` and `ad8f1ded...`); host IP, route, firewalld and Proton VPN
  remained unchanged. Crash-reconnected evidence shows one worker process
  and the normal OpenVPN root/child pair.
- `.rc16-live/acceptance/homepage-live-203644` passed **9/9 packaged
  homepage checks**: clean profile default homepage, stale RC15 profile
  migration and saved homepage, restart loaded the saved homepage again, and
  an explicit `startup=false` was respected. Source regression
  `rc16_final_usability_test.py` covers clean/existing profiles, restart,
  optional session restore, speed formatting, visible/right-click controls,
  pause/resume/stop, partial preservation, stopped resume, delete-only and
  delete-files confirmation, safe deletion and VPN lifecycle.
- `youtube_test.py`, `desktop/video_test.py` and `video-test.cjs` passed
  first-navigation filtering cases for `ytInitialData`, XHR player/next
  responses, property replacement and normal playback controls. A live probe
  played normally with no initial ads served in that network/account.
- Protected benchmark `.rc16-live/bench/protected-200526`: real Aevora worker
  and qBittorrent v5.3.2/libtorrent 2.1.3.0 ran sequentially in the same
  isolated RiseupVPN namespace with the legal Debian 13.8.0 amd64 netinst
  torrent, 3 × 30 s trials each. Aevora medians 16.93, 17.57 and 15.37 MB/s
  (peak 21.71 MB/s, 24–25 peers, CPU 3.2–3.6%, RSS 59–68 MB); qBittorrent
  medians 14.51, 16.31 and 15.14 MB/s (peak 18.45 MB/s). Median of trial
  medians: Aevora 16.93 MB/s vs qBittorrent 15.14 MB/s (+11.8%). Direct
  unprotected comparison: Aevora 36.38 MiB/s median vs qBittorrent 35.93
  MiB/s median. The free RiseupVPN gateway/tunnel is the main protected-speed
  limit. The provider API returned transient HTTP 502s and gateway connection
  retries during testing; cleanup passed (`FINAL_CLEANUP_OK True`) after each
  run.
- Final AppImage `build-linux.sh` package verification and offscreen
  self-test passed; SHA-256
  `170bde25c23c5f4820ea8e57c3311d7a4c839a20ddc8cb42d86c8d42e3e239c4`.

## Download Shield checks (2026-12-31)

Download Shield was integrated in `desktop/download_shield.py`,
`desktop/transfers.py`, `desktop/aegis.py`, `sync_sources.py` and
`build-linux.sh`, with local `malware_hashes.txt` and `download_blocklist.txt`.
No system packages were installed. Host facts: `clamav 1.5.5-1`,
`GPL-2.0-only`, installed size 172.56 MiB; `/var/lib/clamav` 108 MiB dated
2026-09-17; `clamav-freshclam` inactive and disabled.

`download_shield_test.py` passed (fake scanner plus real system ClamAV):

- URL checks: HTTP/insecure scheme rejected, credential-bearing URLs rejected,
  blocklist host rejected, redirect chain downgrade rejected, punycode and
  double-extension warnings; safe filename sanitisation.
- Known malicious SHA-256 list blocks delivery; bundled EICAR hash catches EICAR
  even when scanner is unavailable.
- Real ClamAV with bundled-hash matching disabled: EICAR text detected and
  quarantined; clean text delivered; ZIP containing EICAR detected and
  quarantined; clean ZIP delivered; scanner unavailable host branch handled.
- Heuristics: PE in `.png` flagged; shell script in `.pdf`, ELF in `.bin`,
  executable extension and ransomware-note filename/content flagged; ZIP path
  traversal, symlink entry, compression-ratio bomb, encrypted archive, nested
  hazards and target directory extraction check (nothing extracted).
- Failure paths: scanner exception -> `Scan Unavailable`; timeout ->
  `Suspicious`; explicit restore after failure; quarantine persisted across
  restart; rescan-to-clean delivers file; delete removes held bytes; rescan of
  restored files finds `restored_to`.
- Torrent folders: completed threat file moved to quarantine while clean
  sibling remains; restore returns original file; clean folder passes;
  suspicious `.exe` quarantined while clean sibling remains.
- Signature updates: construction does not spawn an update; injected manual and
  automatic update runners run asynchronously; failure resets update state.
- UI/integration: Downloads window has 10 columns including `Shield`; staged
  WebEngine EICAR download quarantined with destination absent and row status
  `Threat Detected`; clean download delivered with status `No Threats Detected`;
  opening blocked item warns and opens manager; Shield manager filters, blocks
  opening, explicitly restores, rescans, deletes with confirmation; Settings
  dialog contains both Download Shield checkboxes and both buttons and saves
  `shieldEnabled`/`shieldAutoUpdate`; Guard records mainframe redirect trail.

Regression rerun on 2026-12-31 (each in an isolated HOME): `source_sync_test.py`,
`desktop/test.py`, `download_test.py`, `rc15_test.py`, `features_test.py`,
`session_test.py`, `trusted_test.py`, `rc14_test.py`, `rc16_password_test.py`,
`rc16_printing_test.py`, `rc16_vpn_test.py`, `rc16_phase2_test.py`,
`youtube_test.py`, `mobile_filter_test.py`, `desktop/video_test.py`,
`desktop/player_test.py`, `torrent_test.py`, `resume_test.py`,
`recall_test.py`, `rc16_acceptance_test.py`, `rc16_final_usability_test.py`,
`rc16_isolated_riseup_test.py`, `rc16_riseup_app_test.py`,
`rc16_privado_app_test.py` and `startup_test.py` — all passed. `download_test.py`
was updated to wait for asynchronous staging/scanning instead of the old 5 s
immediate completion. The Utilities context menu and visible footer buttons
were restored to the original RC16 acceptance set; Shield access is through
the Download Shield group, manager and Settings.

Linux AppImage `bash build-linux.sh` (2026-12-31) passed packaged file
verification (including `download_shield.py`, `malware_hashes.txt` and
`download_blocklist.txt`) and the packaged offscreen self-test. The earlier
Download Shield build `9381d30d…` was superseded by the final rebuild below
(SHA-256 `32dbdc4b0cc36376fe3e42fd438e3e0b9ce9680d7672d35729f8e941859082f1`).
The previous accepted AppImage remains in `.rc16-rollback-203644/` with SHA-256
`170bde25c23c5f4820ea8e57c3311d7a4c839a20ddc8cb42d86c8d42e3e239c4`.
Windows Defender and Android behavior were not runtime-tested at that time;
Windows and Android artifacts were not rebuilt then (final 2027-01-01 builds
and checks are in the section above).

## RC16 final security and performance checks (2026-12-31)

### Download Shield install support, status and visual checks

- Added ClamAV installation support: `clamav_install_info()`, asynchronous
  `install_clamav()`/`install_running()`, `install_status` signal, and
  **Install ClamAV…** buttons/confirmation dialogs in Transfers, Shield manager
  and Settings. Supported package managers are pacman, apt-get, dnf, zypper and
  apk; commands are fixed and run through `pkexec` without a shell, only after
  explicit confirmation. No password is read or stored. When ClamAV is already
  installed the button is hidden; without `pkexec`, the exact terminal command
  is shown. No package was installed during this work (ClamAV 1.5.5-1 was
  already present).
- Database age and status now show in Transfers and Settings (`Scanner: …`)
  as well as the Shield manager. The installed database (2026-09-17) is shown
  as `105 days old, outdated — update signatures` with automatic updates on.
- Screenshots in `.rc16-live/phase4/shots/` were captured with real xcb
  rendering, inspected, and used to fix a clipped Date column in the Shield
  manager (Details column now stretches; Date is fixed-width) and to add the
  visible scanner-status lines. Captures cover the Shield manager (normal,
  quarantined-only and simulated missing-ClamAV/install state), Transfers
  Shield section, Settings Download Shield section, and Restore/Delete/
  Install-ClamAV confirmation dialogs at 100/125/150/200% (Settings 200% used
  a forced scale on the already 250%-scaled host virtual screen; 100/125/150%
  fit without clipping). Sample records were local fixtures; restore/delete/
  install confirmations were cancelled without changing files or installing
  packages.
- Measured scan cost: ClamAV 1.5.5/28126 with the 2026-09-17 database: clean
  1 MiB 5.47 s, clean 100 MiB 6.84 s, 68-byte EICAR 5.43 s (detected as
  `Eicar-Test-Signature`), peak 149% CPU and 975–1047 MiB RSS. With a
  concurrent 100 MiB scan, offscreen `benchmark.py` median window-ready was
  371 → 387 ms (+16 ms) and local page load 31 → 31 ms over 3 runs each. Scans
  stay asynchronous in one background worker; `.rc16-live/phase4/scan/`.
- `download_shield_test.py` passed with the new ClamAV install/age/async tests.

### Torrent discovery and auto-recovery

- Implemented automatic recovery in `desktop/transfers.py` and the standalone
  worker: four DHT bootstrap routers, an initial DHT announce after add, a
  zero-peer discovery retry after 1 s and every 2 s while still peerless,
  slow/stalled recovery after 12 s of no progress with a 30 s cooldown, DHT
  nudge (`force_dht_announce`) and tracker force-reannounce only when not
  announcing and without a valid announce-interval schedule (libtorrent's own
  minimum interval is still enforced; tracker retries are limited to 30 s).
  Paused, seeding, completed and progress-reset states are handled without
  stopping/restarting the VPN or dropping partial files. Worker has equivalent
  `recover` RPC/maintenance. `torrent_recovery_test.py` passed (stall/slow
  grace, pause/resume, progress reset, cooldowns, DHT nudge, tracker interval
  respect, worker maintenance).
- Benchmark: same legal torrent
  (`debian-13.8.0-amd64-netinst.iso.no-webseed.torrent`, same info hash as the
  official ISO torrent, web-seed URLs removed), 15 s trials, direct host
  network. **New trials were not under VPN** because live helper activation
  needs administrator/polkit approval unavailable to the agent. The earlier
  protected 3-trial benchmark in `.rc16-live/bench/protected-200526` (Aevora
  medians 16.93/17.57/15.37 MB/s vs qBittorrent 14.51/16.31/15.14 MB/s in the
  same isolated RiseupVPN namespace) is preserved; isolation/kill-switch code
  was not changed and regression/leak tests passed. Full per-trial JSON is in
  `.rc16-live/phase4/trials/summary-final.json`.

| Mode (5 trials; trial-median values) | Median MB/s | Peak MB/s | Seeds median/max | Peers median/max | First peer s | First data s | 1/5/10 MB/s s | Completed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| Aevora fresh | 69.45 | 92.00 | 28/32 | 32.5/35 | 1.80 | 2.30 | 3.56/4.56/5.56 | not in 15 s (784–793 MB) |
| Aevora restart | 35.84 | 60.19 | 30.5/31 | 31/31 | 0.80 | 0.05 | 2.55/3.56/3.56 | median 10.44 s (2 of 5) |
| qBittorrent 5.3.2 (libtorrent 2.1.3.0) | 43.80 | 52.35 | 23/33 | 1/3 | 1.81 | 2.31 | 3.82/4.32/6.83 | not in 15 s |

Fresh trials: first peer 1.30–1.80 s, max seeds 21–40, 61.7–79.9 MB/s median.
Before the fast zero-peer recovery, a fresh probe waited 12.08 s for its first
peer; final recovery finds peers in 1.3–1.8 s and reaches 10 MB/s in 4.56–5.56 s.
Restart trials started from 107–383 MB already downloaded after 10 s and found
peers in 0.55–0.80 s. qBittorrent was run with a fresh isolated profile per
trial (BT_backup cleared) using the same torrent and host network. Speeds are
host/network-dependent and restart/qBittorrent windows include startup ramp.

### Multimedia and codec matrix

Tested all 3 codecs × 1080p/1440p/4K plus AAC/Opus audio fixtures with the
bundled PyQt6 QtWebEngine (Chromium 140) and system PySide6 6.12.1/QtWebEngine
6.140.1 on xcb; `.rc16-live/phase4/mm_matrix.py`, results in
`.rc16-live/phase4/mm/`. Added `av1_1440p.webm` (2560×1440, 30 fps,
SVT-AV1 4.3.0, video-only). CPU is process-tree CPU as percent of one core;
GPU is `nvidia-smi` decoder utilization sampled during playback. Every playable
run produced 150/150 video frames with 0 dropped frames.

| Backend | Codec | 1080p CPU / GPU | 1440p CPU / GPU | 4K CPU / GPU | Result |
| --- | --- | --- | --- | --- | --- |
| Bundled Aevora | H.264/AVC | — | — | — | Not supported (`canPlayType` empty, error 4; 1080/1440/4K) |
| Bundled Aevora | AAC | — | — | — | Not supported (`audio/mp4` empty; `.m4a` error 4) |
| Bundled Aevora | VP9 | 17.8% / 0% | 29.0% / 0% | 58.9% / 0% | Played, 150 frames, 0 dropped, software |
| Bundled Aevora | AV1 | 17.3% / 0% | 22.5% / 0% | 35.1% / 0% | Played, 150 frames, 0 dropped, software |
| System PySide6 | H.264/AVC | 12.7% / 0% | 17.4% / 0% | 27.9% / 0% | Played, 150 frames, 0 dropped; AAC decoded (79,979 bytes) |
| System PySide6 | AAC audio | 1.0% / 0% | — | — | Played `.m4a` (79,979 audio bytes) |
| System PySide6 | VP9 | 17.6% / 0% | 28.5% / 0% | 58.8% / 0% | Played, 150 frames, 0 dropped |
| System PySide6 | AV1 | 16.6% / 0% | 22.7% / 0% | 36.1% / 0% | Played, 150 frames, 0 dropped |

- Verbose Chromium logs for both runtimes: `Should skip nVidia device named:
  nvidia-drm`, VA-API `GetHandle()` failed, and
  `Media.HasAcceleratedVideoDecode.H264` recorded 0.0 — browser playback is
  software decode in both builds. GPU decoder utilization was 0% for all 20
  browser runs.
- RTX 4070 (driver 620.85.02): `vainfo` reports NVDEC H.264, HEVC, VP9 and AV1
  VLD profiles (`VA-API NVDEC driver [direct backend]`). FFmpeg VA-API decoded
  all 9 codec/resolution files successfully; 4K CPU time dropped from 2.612 to
  1.023 CPU-s (H.264), 2.189 to 0.954 (VP9), 1.342 to 0.869 (AV1), with GPU
  decoder peaks of 100%/87%/57% vs 0% software in an idle-baseline 4K check.
  1080p/1440p VA-API includes initialization overhead (CPU-s: H.264
  0.651/0.755, 1.155/0.758; VP9 0.560/0.561, 0.952/0.654; AV1 0.423/0.497,
  0.722/0.570). So RTX 4070 hardware decode works in FFmpeg/NVDEC but is not
  wired into QtWebEngine playback.
- Codec licensing: H.264/AVC and AAC are proprietary standards with patent
  licensing pools; the bundled QtWebEngine build omits proprietary codecs.
  VP9 and AV1 are royalty-free AOMedia codecs, and Opus is open. The bundled
  browser retains the software fallback (VP9/AV1 WebM play everywhere tested);
  H.264/AAC require a licensed/system decoder and are not bundled by Aevora.

### Browser performance, repeated startup/page loads and scan impact

- Repeated startup to DuckDuckGo ready (CDP, 3 runs each, same host/network;
  `.rc16-live/phase4/bench/startup-*.json`):

| Browser | Cold ready median (runs) | Cold target median | Warm ready median (runs) | Warm target median |
| --- | ---: | ---: | ---: | ---: |
| Aevora | 1587 ms (1530/1587/1773) | 794 ms | 1533 ms (1511/1533/1731) | 792 ms |
| Brave 159.1 | 608 ms (591/608/636) | 222 ms | 504 ms (482/504/713) | 218 ms |

- Repeated real-site loads, 3 runs per site, fresh profile, same host/network
  (`.rc16-live/phase4/bench/pageload-*.json`):

| Site | Aevora median (runs ms) | Brave median (runs ms) |
| --- | ---: | ---: |
| example.com | 37 (185/37/37) | 49.6 (226/39.5/49.6) |
| en.wikipedia.org/wiki/Web_browser | 215 (571/215/185) | 141.7 (526/142/121) |
| duckduckgo.com | 101 (558/101/91.5) | 72.9 (297/72.9/65.9) |
| github.com | 404 (787/404/287) | 325 (733/325/265) |

- Existing browserbench results (2026-12-30, single runs, xcb): JetStream 3
  Aevora 185.04 vs Brave 255.17; Speedometer 3 Aevora 13.2±1.1 vs Brave
  26.3±2.1; MotionMark timed out on Aevora (not comparable). Existing multi-tab
  check (1/5/10/20 local tabs): PSS 573.9/622.3/653.6/705.4 MiB, RSS
  813.5/1195.1/1647.8/2531.5 MiB, processes 5/9/14/24, idle CPU
  0.50/0.75/0.75/1.00% (PSS is comparable; RSS double-counts shared memory).
- Antivirus impact measured above: scan is asynchronous; browser window-ready
  changed +16 ms median while scanning a 100 MiB file (371 → 387 ms), local
  page load unchanged at 31 ms; ClamAV itself takes ~5.5–6.8 s and ~1 GiB RSS
  per invocation. Existing optimizations remain: filter-engine serialization
  cache, Guard decision cache (~13x fewer µs/call), conditional ETag filter
  refresh, bounded 64 MiB/256 MiB HTTP caches, scriptlet cache, throttled login
  probes and privacy/security defaults unchanged. No privacy or security
  protection was removed for speed.

### Full regression and packaged verification

- Full Python suite: 53 test scripts plus `sync_sources.py --check` passed
  (54/54 checks, 0 failures) using the bundled Python 3.12 runtime in isolated
  HOME/XDG profiles (`.rc16-live/logs/full-suite-final.out`),
  including all prior RC16 password/printing/VPN/PrivadoVPN/RiseupVPN/
  acceptance/usability/download/player/video/torrent suites plus new
  `download_shield_test.py` and `torrent_recovery_test.py`, and
  `sync_sources.py --check` passed.
- All 13 owner manual RC16 acceptance results remain preserved; no acceptance
  feature (homepage, PIN, printing, YouTube blocking, Skip Ad, torrent controls)
  was removed or disabled. Automated acceptance/usability suites pass.
- `bash build-linux.sh` (2026-12-31) rebuilt the final Linux AppImage, passed
  packaged file verification and the packaged offscreen self-test. Final
  AppImage SHA-256 `32dbdc4b0cc36376fe3e42fd438e3e0b9ce9680d7672d35729f8e941859082f1`.
  The accepted rollback copy remains `.rc16-rollback-203644/Aevora-1.0.0-rc16-x86_64.AppImage`
  with SHA-256 `170bde25c23c5f4820ea8e57c3311d7a4c839a20ddc8cb42d86c8d42e3e239c4`.
  RC15 was not overwritten and RC16 was not published. Windows/Android were
  not rebuilt at that time; see the final 2027-01-01 section for the rebuilt
  Windows installer, unsigned Android build, simulated Defender checks and
  Android Download Shield status.

## 2026-12-31 follow-up verification (smart VPN, YouTube packaged, Download Shield, final AppImage)

This section supersedes earlier statements that freshclam was not run, that new
protected VPN trials were not run, and that the packaged live test did not
include smart server selection. All administrator actions below were explicitly
approved before running.

### Smart RiseupVPN server selection live check

`python3 .rc16-live/acceptance/smart_vpn_live_test.py` (run
`.rc16-live/acceptance/smart-vpn-live-183853`): **91/91 checks passed**.

- Discovery listed 16 real gateways in Amsterdam, Miami, Montreal and Paris.
  Preferred order `Miami, Montreal`; allowed order Miami, Montreal, Amsterdam,
  Paris. The live feed had **no California gateway**, so live exclusion was
  verified by the configured profile, rejected `request_switch('California')`,
  helper `--exclude-location California` on both sessions, and both host and
  namespace `gw_v4` allowlists containing all 16 allowed IPs and zero excluded
  IPs. Fake-gateway tests in `rc16_isolated_riseup_test.py` cover filtering a
  real California entry.
- Initial connection selected Miami (vpn23-mia.riseup.net, 89.187.173.174).
  Manual switch to Montreal showed `SWITCHING`, kept the worker socket and
  partial Ubuntu progress (71,024,640 → 72,482,816 bytes), and continued on
  vpn10-mtl.riseup.net (199.58.83.11).
- Protected 45 s Ubuntu 24.04.4 desktop 6.66 GB torrent measurements (not
  assumptions about provider policy or law): Miami average 1533.2 KiB/s,
  median 1332.7, peak 3204.4, 70,713,344 bytes delta; Montreal average 1196.5
  KiB/s, median 1192.7, peak 2032.4, 55,181,312 bytes delta.
- Ubuntu and Debian torrents ran together (snapshot 1,589,714 B/s and
  19,887 B/s). Graceful stop auto-reconnected to an allowed Montreal gateway
  (vpn18-mtl); a fresh controller with the persisted profile honored the manual
  Montreal pin, rejected California again, launched the helper with
  `--exclude-location California`, and resumed the existing partial file
  (142,163,968 bytes before restart, 138,674,176 after resume/hash check).
  Cleanup removed namespace, veth, nftables tables and host RiseupVPN processes.
- Poor-server recovery, dwell/grace/cooldown and maximum-switch limits are
  covered with injected health tests; manual switching used the live API.

### Packaged AppImage YouTube verification

- Extracted `usr/app/youtube.js` from the final AppImage matched source SHA-256
  `985b8facdcea33d67758ef888f0c08c4983d6ebf4e22a24f092a9634c4a99be3`;
  packaged `riseup_app.py`, `download_shield.py` and `vpn.py` also matched
  source. `.rc16-live/acceptance/packaged_youtube_test.py` ran QtWebEngine
  fixtures with the packaged script: **41/41 checks passed** across enabled and
  non-YouTube hosts, signed-out and synthetic signed-in pages, pre-roll and
  mid-roll ads, black-screen (`opacity:0`) plus mute, visible player overlay
  and manual Skip Ad, automatic skip, companion pruning, normal video/audio/
  playback-rate restoration, consecutive pages, and fresh-document restart.
- The preserved rollback AppImage `youtube.js` (`100fa56f…`) failed 9/41 of the
  same checks (black-screen/muted fallback on www/m.youtube and signed-out/
  signed-in pages, mid-roll restore, and restart late-video fallback).
- Limit: no real signed-in YouTube account/cookies or real remote ad inventory
  were available; signed-in behavior used in-memory fixtures. No claim is made
  about a live-unskippable remote ad.

### Download Shield live verification and measurements

- Approved `pkexec freshclam --quiet` returned 0 and updated
  `/var/lib/clamav/daily.cvd` from 2026-09-17 (28126) to 2026-12-31 (28227;
  ClamAV 1.5.5/28227). `pkexec systemctl enable --now clamav-daemon` enabled
  and started the shared service; `clamdscan --ping 1` returned `PONG`. The
  code was corrected to pass the required numeric argument to `--ping`.
- Live scanning through the shared service delivered a clean file as
  `No Threats Detected` and quarantined EICAR as `Threat Detected`
  (`Eicar-Test-Signature`) with scanner `ClamAV shared service`. Memory
  measured on this host: shared `clamd` ~984 MiB RSS once; standalone
  `clamscan` peak ~979 MiB per invocation; `clamdscan` client ~18.5 MiB. The
  shared service avoids repeated ~1 GiB scan processes but still holds one
  ~1 GiB database.
- Live admin-update path (`shield-live-184202`): automatic update without
  elevation recorded `needs_approval: true` and no `last_success`; manual
  elevated update ran `freshclam (administrator)`, returned `ok: true`, recorded
  `last_success`, persisted `signature_status.json`, and displayed `last
  successful update: 2026-12-31 18:42` with shared service active and
  `scan_limit: 1`. A fresh profile shows `none recorded` until Aevora records
  an update.

### Final regression, helper upgrade and packaged restart

- Full Python suite `bash .rc16-live/run-full-tests.sh`: 53 test scripts plus
  `sync_sources.py --check`, **0 failures** (`.rc16-live/logs/full-suite-bundled.log`).
- Packaged UI upgrade path verified in `pkg-live-172152`: old helper
  `c90d66dc…` and worker `ad8f1ded…` upgraded via **Upgrade Riseup helper…** to
  helper `5f2f0946…` and worker `16190f81…`, root-owned runtime match enforced.
- Final `bash build-linux.sh` passed packaged file verification and offscreen
  self-test. Final AppImage SHA-256
  `37a586be95fff89173570d63ed14a3799a3173ac82283cd39b9792597b38c4d0`.
- Final packaged `pkg_live_test.py` (`pkg-live-185226`) passed 116/117 checks;
  its only failure was the restart administrator dialog being cancelled. The
  same-image focused restart recheck (`pkg-live-192545`) passed **10/10**: app
  launch, worker socket ping, helper `--exclude-location California`, installed
  runtime, protected torrent download, host public IP unchanged, clean close,
  resources removed and AppImage mount removed. The earlier full packaged run
  `pkg-live-173453` passed 131/131 checks on the immediately preceding build.
- Limits: actual Linux reboot was not performed (controller and app restart
  were used); Windows/Android/Source.zip artifacts were not rebuilt at that
  time (final builds are in the 2027-01-01 section above); no publish and no
  RC15 overwrite.

## 2027-01-01 Windows, Android and release verification

### Windows final installer

- Built `../v130/Aevora-1.0.0-rc16-Windows-x64.exe` from `.rc16-live/win-stage`
  with the synced RC16 sources and `pypdf` 7.4.2 / `pypdfium2` 5.16.1
  (`pypdfium2_raw/pdfium.dll`). Regenerated `files.nsh` from the staging tree
  (5,785 entries) and ran NSIS (`makensis` RC=0; log
  `.rc16-live/logs/win-build-20270101-final.log`). Final SHA-256
  `3e20d01dd8bb041cc6f902cb62d06e7910f4908fa20e0295d233077618361609`, size
  245,825,948 bytes. 7-Zip listing confirmed the new modules
  (`.rc16-live/logs/win-archive-final-20270101.txt`).
- Wine final cycle in `.rc16-live/wine-prefix-rc16`: RC15 silent install RC=0;
  profile marker written; final RC16 silent upgrade RC=0, all checked files
  matched `win/` (`vpn.py`, `transfers.py`, `download_shield.py`, `aegis.py`,
  `printing.py`, `credential_store.py`, `privado_app.py`, `riseup_app.py`,
  `youtube.js`), `pdfium.dll` present, marker preserved, Start-menu shortcuts
  present; ARP showed `DisplayName=Aevora Browser`, `DisplayVersion=1.0.0-rc16`,
  Publisher `Randall Coulter`, correct install location. Silent uninstall RC=0:
  install folder, shortcuts and ARP key removed; profile marker preserved.
  Logs: `.rc16-live/logs/wine-final-*-20270101.log`.
- Windows Python 3.12.10 under Wine: `pypdf` imported 7.4.2; `pypdfium2`
  rendered a generated PDF to 200x200 with bundled `pdfium.dll`; DPAPI
  encrypt/decrypt round trip passed; PyQt6 + `printing.py` offscreen import and
  page-range parse passed. Logs: `wine-python-pdf-20270101.log`,
  `wine-python-dpapi-20270101.log`, `wine-python-printing-20270101.log`
  (all RC=0 after harness fixes noted below).
- Windows-source feature suites with `PYTHONPATH=win:AppDir/usr/app` and bundled
  Python/offscreen Qt: `rc16_printing_test.py`, `rc16_password_test.py`,
  `rc16_final_usability_test.py`, `youtube_test.py`, `torrent_recovery_test.py`,
  `download_shield_test.py`, `rc16_privado_app_test.py`,
  `rc16_riseup_app_test.py`, `rc16_vpn_test.py`, `source_sync_test.py` all RC=0;
  focused `rc16_windows_defender_test.py` RC=0. Log:
  `.rc16-live/logs/windows-feature-tests-final-20270101.log`
  (`WINDOWS_FINAL_FAILURES=0`). These are shared-source fixtures, not native
  Windows GUI acceptance.
- Windows failure-mode/label checks: `rc16_privado_app_test.py` now asserts
  `ctl.failure_mode() == 'pause'`, `set_failure_mode('continue', confirmed=True)`
  raises, the Windows VPN panel has no continue option, and the Transfers
  summary says `PrivadoVPN app connected` / `not an OS kill switch`.
  `rc16_isolated_riseup_test.py` and `rc16_acceptance_test.py` still pass on
  Linux; the Linux continue-without-VPN path was not removed.
- Intermediate failures during this verification, all fixed in test harness or
  test extraction without weakening production checks: (1) the Defender test
  first raised `NotImplementedError: cannot instantiate 'WindowsPath'` after
  monkeypatching `os.name='nt'`; fixed with `PosixPath` and restoring
  `ds.Path`, rerun RC=0; (2) Wine printing smoke first raised
  `QtWebEngineWidgets must be imported or Qt.AA_ShareOpenGLContexts must be set`;
  fixed by setting `AA_ShareOpenGLContexts` before `QApplication`, rerun RC=0;
  (3) an initial second build hash `4e89dbf0…` was superseded by the final
  build `3e20d01d…` after adding the Windows-only failure-mode guard, and the
  final installer was re-tested.

### Android RC16

- `javac`, `d8`, `aapt2 compile`, `aapt2 link`, `zip` and `zipalign` all RC=0
  (log `.rc16-live/logs/android-build-20270101.log`). Badging:
  `package: name='org.aevora.browser' versionCode='35' versionName='1.0.0-rc16'`,
  `sdkVersion:'28'`, `targetSdkVersion:'35'`, `application-label:'Aevora'`,
  launchable activity `org.aegis.preview.Main`; no debuggable flag. RC15
  badging was `org.aevora.browser` versionCode 34 / `1.0.0-rc15`, so versionCode
  increases and the application ID is preserved. APK `assets/youtube.js` and
  `assets/consent.js` match `desktop/` byte-for-byte.
- Unsigned aligned APK SHA-256
  `0394048b31b0f0783e6eb5cbe0c17843559ea0786d68e7a51bb9aee3775a9355`
  (`.rc16-live/Android-1.0.0-rc16-unsigned-aligned.apk`; not a release artifact).
- JVM tests RC=0: `AiSitesTest`, `LoginTest`, `PasswordDataTest`, `QuickTest`,
  `ResumeTest`, `ShelfTest`, `TrackerTest`, `VideoLinkTest`. `ReleaseTest`
  failed with `ArrayIndexOutOfBoundsException` at `desktop/channel.txt`
  `split(" ")[1]` because this local channel file has no public-key fixture and
  `aegis.feed`/`expired` are absent; it was not counted as a pass.
- Fixture tests RC=0: `android_session_test.py`, `tab-test.py`, `node
  video-test.cjs`, `mobile_filter_test.py` (log
  `.rc16-live/logs/android-tests-20270101.log`). `tab-test.py` first failed
  with 8 compile errors because its extracted method range now included the
  new Android print methods (`android.print.PrintManager` and WebView print
  adapter calls); the test now extracts through `closeTab` only (stops at
  `printFilter`), and reran RC=0. No production Java check was weakened.
- Android printing code compiles with the real Android SDK. Owner-reported
  Android manual acceptance passed 11/11 on 2027-01-01.
- Production signing completed with the original keystore. Signed APK
  `../v130/Aevora-1.0.0-rc16-Android.apk` verifies with `apksigner` (v3
  scheme); signer certificate SHA-256
  `7bb5e99047346d2a436c0bd12b8bc8a798283981a73540bbc20441a7de22035d` matches
  RC15. Signed APK SHA-256
  `6c620e5dcb6dc6bfc6f30c0d1aabbd50d3cf7ba7abd4a09b9cf9d6ce4096ae7e`;
  `.idsig` SHA-256
  `f2b8978290c0b3b14a559eef95231144740f0e5345e500166cda13b84ec1a60c`. No
  replacement key was created.

### Release preparation (final)

- Final Source.zip, root `SHA256SUMS` and `../v130/SHA256SUMS` were rebuilt
  from the final tree. The Source archive contains tracked source/docs/tests
  (no runtime, build directories, logs, APKs, EXEs, AppImages, screenshots,
  `.rc16*` folders or secrets); root `SHA256SUMS` covers the source files.
- `../v130/SHA256SUMS` lists all four final artifacts: approved Linux AppImage,
  Windows x64 installer, signed Android APK and Source.zip. Verification with
  `sha256sum -c` passed for all four. The Android `.idsig` is not listed, in
  line with the RC15 checksum file.
- Approved installers were not rebuilt: Linux AppImage SHA-256
  `d2043f01c64df3a6e30c6f0b8d5a5d99b69b8ff1e4be2d1a9c4400c068681087`,
  Windows installer SHA-256
  `3e20d01dd8bb041cc6f902cb62d06e7910f4908fa20e0295d233077618361609`,
  Android APK SHA-256
  `6c620e5dcb6dc6bfc6f30c0d1aabbd50d3cf7ba7abd4a09b9cf9d6ce4096ae7e`.
- No stable release, GitHub publish or RC15 overwrite. RC15 and approved Linux
  RC16 AppImage (`d2043f…`) remain preserved. GitHub release notes and the
  five-asset list (Windows installer, Linux AppImage, Android APK, Source.zip,
  `SHA256SUMS`) are prepared but not uploaded.

## Limits, blocked and skipped items

- Final owner-reported manual acceptance: Linux 13/13 (+117/117 automated live
  VPN checks), Windows 14/14 with automatic VPN protection disabled, Android
  11/11. Per-check logs for the owner manual runs are not stored here.
- Windows RiseupVPN automatic protection remains unsupported (detection/link
  only, fail-closed), and the Windows VPN error popup truncates its message.
  Both are documented for future correction; the approved Windows installer
  was not modified.
- The RiseupVPN isolated helper was installed through the browser UI and
  live-tested on 2026-12-30 (113/113 checks); the final packaged AppImage
  runtime test passed 131/131 checks. An actual Linux reboot was not run. WireGuard helper live activation
  was not run (requires separate approval); only unprivileged netns tests
  passed for WireGuard.
- PrivadoVPN Windows app path was not live-tested with real PrivadoVPN,
  network or leak checks; fake-MCP/fake-adapter tests passed and Windows manual
  acceptance ran with automatic VPN protection disabled. Linux has no official
  PrivadoVPN app; Android has no torrent engine.
- The isolated RiseupVPN namespace prototype was live-tested with the real
  package, tunnel, leak, crash-recovery and cleanup checks (115/115 passed).
  The production isolated RiseupVPN Linux path was installed through the UI
  and live-tested with real polkit approval on 2026-12-30 (113/113 checks;
  final packaged AppImage test 131/131 checks);
  the legacy host-wide path is retained for injected tests only. Windows
  RiseupVPN fails closed (no kill switch/API); Android has no torrent engine.
- Real signed-in YouTube account/cookie ad behavior was not tested (no
  account/cookies supplied); synthetic signed-in fixtures passed 41/41 packaged
  checks. Actual remote ad inventory and unskippable ad behavior depend on
  YouTube and were covered with fixtures only. Direct top-level `/embed/`
  navigation remains a documented browser/CDP limitation; embedded iframe
  playback passed.
- No free VPN provider WireGuard config integration; limitation documented in
  `VPN.md`.
- No native OpenVPN support in RC16; documented and rejected with a clear
  error.
- Physical printer/CUPS hardware tests were not part of this automated run.
  Owner-reported manual acceptance covered Linux 13/13, Windows 14/14 (automatic
  VPN protection disabled) and Android 11/11. The final Windows installer also
  passed Wine install/upgrade/uninstall and Windows-Python smoke tests; the
  signed Android APK also passed JVM/source fixture checks and signature
  verification.
- Download Shield: Windows Defender path is integrated in the final Windows
  installer and passed simulated fake-`MpCmdRun.exe` checks; per-check Windows
  Defender runtime output is not separately logged. Android Download Shield is
  not implemented (no supported local scanning API; Play Protect/third-party
  SDK options documented in `DOWNLOAD-SHIELD.md`); the Android RC16 APK is
  production-signed.
- Download Shield signature database was updated with approval to 2026-12-31
  (28227) in the follow-up above, and shared `clamav-daemon` was enabled and
  live-tested. The Windows Defender path remains runtime-untested (simulated
  checks only), Android Download Shield is not implemented, and automatic
  updates still require explicit approval when the system database directory is
  not user-writable.
- No GitHub publish, no stable release, no overwrite of installed RC15.
