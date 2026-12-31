# Aevora 1.0.0 RC16 — Test report

Date: 2026-12-28
Branch: `rc16` (from RC15 commit `425e43e`)
Host: Linux x86-64 (EndeavourOS/Arch family), offscreen Qt for UI fixtures.

This report records what was actually run and observed. Manual Linux desktop,
Android device and native Windows checks were not performed in this session;
the owner's RC15 manual acceptance is preserved in `RC15-TEST-REPORT.md`.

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
| RC16 isolated RiseupVPN prototype | `.rc16-live/proto/proto_test.py` via `local-test-runner.sh` (real RiseupVPN 0.26.12rc3, OpenVPN, libtorrent worker, owned test namespace) | Pass — 115/115 checks (2026-12-29) |
| Android session | `android_session_test.py` | Pass |
| Android JVM | `AiSitesTest`, `LoginTest`, `PasswordDataTest`, `TrackerTest` | Pass |
| Desktop packaging | `bash build-linux.sh` (AppImage build, file verification, packaged offscreen self-test) | Pass |
| Windows packaging | NSIS build, 7-Zip listing, Wine install/upgrade/uninstall | Pass |
| Android packaging | `javac`, `d8`, `aapt2`, `zipalign`, badging check of unsigned aligned APK | Pass; production signing blocked (password unavailable) |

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
- Android production-signed APK upgrade from RC15 was not performed because
  signing is blocked on the keystore password. The unsigned aligned APK
  reports `package: name='org.aevora.browser' versionCode='35'
  versionName='1.0.0-rc16'`, `application-label:'Aevora'`, minSdk 28,
  targetSdk 35.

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
  Android fail closed. Live root/polkit production helper activation remains
  pending owner approval (pkexec authentication was unavailable).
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
  behavior on a multi-user machine needs manual validation; Android build is
  unsigned pending terminal signing; Windows installer is unsigned and
  native Windows/printing not manually tested; no independent audit.

## Artifact verification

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

## Limits, blocked and skipped items

- Android production signing/APK and device tests are blocked on the local
  keystore password prompt; no signed Android artifact was produced here.
- The RiseupVPN isolated helper was installed through the browser UI and
  live-tested on 2026-12-30 (113/113 checks); the final packaged AppImage
  runtime test passed 131/131 checks. An actual Linux reboot was not run. WireGuard helper live activation
  was not run (requires separate approval); only unprivileged netns tests
  passed for WireGuard.
- PrivadoVPN Windows app path was not live-tested with real PrivadoVPN,
  network or leak checks; only fake-MCP/fake-adapter tests passed. Linux has
  no official PrivadoVPN app; Android has no torrent engine.
- The isolated RiseupVPN namespace prototype was live-tested with the real
  package, tunnel, leak, crash-recovery and cleanup checks (115/115 passed).
  The production isolated RiseupVPN Linux path was installed through the UI
  and live-tested with real polkit approval on 2026-12-30 (113/113 checks;
  final packaged AppImage test 131/131 checks);
  the legacy host-wide path is retained for injected tests only. Windows
  RiseupVPN fails closed (no kill switch/API); Android has no torrent engine.
- Signed-in YouTube ad behavior was not tested (no account/cookies supplied);
  actual ad inventory and unskippable ad behavior depend on YouTube and were
  covered with fixtures only. Direct top-level `/embed/` navigation remains a
  documented browser/CDP limitation; embedded iframe playback passed.
- No free VPN provider WireGuard config integration; limitation documented in
  `VPN.md`.
- No native OpenVPN support in RC16; documented and rejected with a clear
  error.
- Physical printer/CUPS hardware tests, native Windows tests, and Android
  device print/password tests were not performed.
- No GitHub publish, no stable release, no overwrite of installed RC15.
