# Aevora Browser 1.0.0 RC16 release notes

Status: **release candidate on branch `rc16`; not published**. RC15 remains
the latest public prerelease. No stable release, GitHub release or upload was
made. Aevora Browser rides on Qt WebEngine and libtorrent; see `NOTICE.txt`
and `COPYRIGHT.txt`.

## 2026-12-31 follow-up

This follow-up supersedes earlier statements that freshclam and protected VPN
trials were not run, that the Linux RiseupVPN path was not live-verified, and
that the packaged test lacked smart server selection.

- **Smart RiseupVPN selection:** dynamic gateway discovery, local profile
  (`Miami, Montreal` preferred; `California` excluded), reliability memory and
  saved manual pin, manual switching with partial-file preservation, automatic
  poor-server recovery, helper `--exclude-location` filtering before building
  the `gw_v4` allowlists, and packaged **Upgrade Riseup helper…** detection.
  Live check `smart-vpn-live-183853` passed 91/91: Miami averaged 1533.2 KiB/s
  and Montreal 1196.5 KiB/s on a 45 s protected Ubuntu torrent; restart kept
  the profile and pin and passed `--exclude-location California`.
- **YouTube ads:** packaged `usr/app/youtube.js` matched source (`985b8f…`) and
  passed 41/41 fixture checks (black-screen/muted fallback, overlay and manual
  skip, companion pruning, normal video/audio/rate restoration and restart).
  Real signed-in accounts/cookies and real remote ad inventory were not
  available.
- **Download Shield:** local-only staging, URL/redirect/blocklist and known-hash
  checks, ClamAV (Linux) and Microsoft Defender (Windows) scanning, archive and
  disguised-file heuristics, quarantine/rescan/restore/delete, completed-torrent
  scanning, signature-update status and explicit confirmed ClamAV install.
  Approved live `freshclam` updated the database to 2026-12-31 (28227);
  `clamav-daemon` was enabled and clean/EICAR shared-service scans passed.
  See `DOWNLOAD-SHIELD.md` and `RC16-TEST-REPORT.md`.
- **Final verification:** full suite passed 53 test scripts plus
  `sync_sources.py --check` (0 failures). Final Linux AppImage SHA-256
  `37a586be95fff89173570d63ed14a3799a3173ac82283cd39b9792597b38c4d0` passed
  the packaged offscreen self-test. `pkg-live-185226` passed 116/117 checks
  with only the restart administrator prompt cancelled; the focused same-image
  restart recheck `pkg-live-192545` passed 10/10. Rollback AppImage SHA-256
  `170bde25…` is preserved. Windows, Android and Source.zip artifacts were not
  rebuilt; nothing was published and RC15 was not overwritten.

## Highlights

- **Passwords:** master-password or 4+ character PIN unlock on desktop and
  Android with OS-backed pepper protection (PIN is never the only secret),
  attempt throttling, auto-lock, re-authentication for protection changes,
  master-password change and atomic RC15→RC16 vault migration.
- **Printing:** desktop print dialog reachable from the browser menu, Ctrl+P,
  page context menu and website print requests, with preview, printers,
  physical print, Save as PDF, copies, ranges, orientation, paper size,
  margins, scale, background, grayscale, duplex where available, headers and
  footers and safe cancel. Android Print menu uses the native print framework
  for preview, printers, Save as PDF and top-frame `window.print()`.
- **Torrent VPN protection:** provider-independent, strictly validated
  WireGuard configs; Proton VPN Free P2P blocked and unverified Proton configs
  require paid-plan confirmation; kill-switched torrent-only network namespace,
  unprivileged worker, IPv6 disabled, auto-connect, loss pause/resume,
  auto-disconnect and explicit opt-in Unprotected mode. No interference with
  an existing Proton VPN app.
- **Free P2P provider investigation:** hide.me, PrivadoVPN, Windscribe, Proton
  and other providers were checked on 2026-12-28. No free provider offers an
  official free static WireGuard/OpenVPN config (or supported API) that permits
  P2P and fits the isolated design; free options are app-managed dynamic
  tunnels or block P2P. No restriction bypass or untrusted server was used;
  the limitation is documented in `VPN.md`. OpenVPN was investigated and is
  not supported in RC16 (`.ovpn` imports are rejected with an explanation).
  A second review covered FreePN, Freelan, Muddog, Anywherelan, juist,
  RiseupVPN, CalyxVPN, VPN Gate, SoftEther VPN, hide.me, and other nonprofit
  and community services. No service offers a free static WireGuard/OpenVPN
  profile for the isolated namespace today. No formal partnership is pursued
  and no app is bundled.
- **RiseupVPN installed-app control (preferred free Linux option):** detect
  the separately installed official RiseupVPN app, show its official download
  page when missing, launch it with the official local control API
  (`riseup-vpn --web-api --web-port <random high port>`), read only a
  user-owned `0600` token file, connect only to `127.0.0.1`, wait for backend
  readiness, call `/vpn/start` automatically, verify `on` status plus an active
  VPN route, use RiseupVPN's built-in host firewall (gateway/local traffic
  only, IPv4 default device and IPv6 rejected) as the OS-level kill switch,
  pause torrents on loss, reconnect Aevora-owned sessions, optionally
  disconnect, and never stop a user-started session. Linux defaults to the
  RiseupVPN method when no WireGuard config exists. Windows/Android detect it
  and show official links but fail closed for torrents (Windows app has no
  kill switch or Linux-style API; Aevora Android has no torrent engine).
  No bundling, UI automation, credential extraction or formal partnership;
  Riseup terms/P2P findings and the live EndeavourOS firewall/leak results
  are in `VPN.md`. Automated fake-API/token tests pass; live Linux
  package/polkit/network/firewall verification passed on 2026-12-30 and the
  smart-selection follow-up passed on 2026-12-31 (see the follow-up above).
- **PrivadoVPN installed-app control (Windows option):** detect the official
  PrivadoVPN Windows app, show the official download page when missing, launch
  it on a torrent request, connect with the official local MCP controls
  (`vpn_connect`/`vpn_disconnect`/`vpn_get_status`), verify status and a
  PrivadoVPN adapter, bind torrent traffic only to that adapter IPv4 with IPv6
  and discovery off, pause torrents on VPN loss, reconnect automatically, and
  optionally disconnect after the last torrent only when Aevora started the
  session (user-started sessions are never disconnected). No UI automation or
  credential extraction. Linux has no official PrivadoVPN app and Android has
  no torrent engine; documented and fail-closed. Automated fake-MCP tests pass;
  **live Windows PrivadoVPN network/leak verification is pending and not
  claimed.**

- **Browser performance:** the compiled ad-filter engine is cached in the
  profile, keyed by filter-list hash and adblock version, with atomic writes
  and fallback on stale/corrupt cache. Build-host warm offscreen startup
  median improved from 467 ms to 338 ms (first run slower by one compile).
- **Advanced video ad filtering:** shared YouTube filter now prunes promoted
  and ad renderer entries from initial page data and `/youtubei/v1/next` feed
  responses, cleans top-level player metadata, hides more overlay/promo
  elements (including YouTube Music), closes eligible overlay ads, and skips
  unrelated DOM mutation work. Same-method tests pass; no remote requests or
  media rewriting were added.
- **Production isolated RiseupVPN (2026-12-30):** production Linux default is
  `RiseupIsolatedController` with `vpn/aevora-riseup-helper.py`, tagged
  netns/veth/nftables/DNS resources, local API relay, worker `rebind`, and
  fail-closed errors. No silent host-wide fallback; the legacy host-wide
  controller remains only for injected tests. `rc16_isolated_riseup_test.py`
  passes 8/8 groups. The helper was installed through the browser UI with
  polkit approval and the production isolated live test passed 113/113 checks
  (including startup-race retry, leak blocking, kill switch, graceful/crash
  reconnect, worker rebind, torrent traffic and clean cleanup). See `VPN.md`.
- **Performance Phase 2 (2026-12-29):** Guard decision cache (10.63 → 0.79 µs
  per repeated call), login probe throttle (1.2 s → 4 s per unchanged page),
  ETag conditional filter refresh with unchanged-list compile skip, bounded
  HTTP caches, limited scriptlet filtering for 45 `##+js` rules, and expanded
  YouTube ad-renderer pruning/embed acceleration. `rc16_phase2_test.py` passes.
  Actual xcb startup: 832 ms cold / 563 ms warm window exposed; DuckDuckGo
  homepage 1,570 ms cold profile; tab PSS 573.9 / 622.3 / 653.6 / 705.4 MiB
  for 1/5/10/20 local fixture tabs; idle CPU 0.50 / 0.75 / 0.75 / 1.00%.
  Brave 159 comparison single-run site loads: see `RC16-TEST-REPORT.md`.
- **Hardware/GPU and video status:** WebGL uses ANGLE NVIDIA RTX 4070 and
  WebGL2; `vainfo`/FFmpeg show NVDEC H.264/HEVC/VP9/AV1 profiles. Bundled
  QtWebEngine Chromium 140 lacks H.264/AVC and skips NVIDIA VA-API (`nvidia-drm`),
  so video decode inside Aevora is software VP9 (90 frames/30 fps/0 dropped);
  YouTube watch playback, seeking, fullscreen and embedded iframe playback
  worked. Signed-in YouTube ads, actual login submission and H.264-only sites
  remain untested/limited.

## Desktop acceptance corrections (2026-12-30)

- **Downloads/VPN UI:** wrapping `FlowLayout`, scrollable Downloads panel,
  separate scrollable `VPN settings…` dialog, provider-specific settings
  groups (MCP port hidden for RiseupVPN), readable status/errors. Screenshots
  at 100/125/150/200% and narrow widths: `.rc16-live/acceptance/screens/`.
- **RiseupVPN helper:** install through the browser UI now succeeds (root
  files verified by SHA-256), with cancel vs execution error reporting and
  stdout/stderr captured. Production isolated live test run `163000` passed
  113/113 checks: automatic connection, tunnel DNS/IPv4, IPv6 blocked, leak
  probes blocked with tunnel down, kill switch, graceful and crash reconnect,
  worker rebind, torrent traffic, and clean cleanup preserving host route,
  firewalld, Proton VPN and public IP. Evidence:
  `.rc16-live/acceptance/riseup-live-163000/`.
- **YouTube:** Skip Ad/overlay preservation, pre-roll/mid-roll/unskippable and
  embedded fixture handling, playback rate/mute restoration, ended handling.
  `video-test.cjs`, `youtube_test.py`, `rc16_phase2_test.py`, real watch
  playback and embedded iframe playback passed. Signed-in ads were not tested
  (no account/cookies).
- **Password PIN:** production UI now offers explicit 4-digit PIN and
  14+ character master-password choices plus existing-vault PIN enable/change.
  Live xcb + Secret Service keyring workflow passed (create, save login, PIN
  unlock, wrong-PIN rejection, cleanup). Screenshots in the same folder.
- `rc16_acceptance_test.py` passed; Linux AppImage rebuilt and packaged
  offscreen self-test passed. New AppImage SHA-256:
  `170bde25c23c5f4820ea8e57c3311d7a4c839a20ddc8cb42d86c8d42e3e239c4`.

- **Packaged worker runtime:** fixed the packaged AppImage worker failure
  `RuntimeError('Worker Python runtime is missing or not executable.')` by
  moving the worker runtime to root-owned
  `/usr/local/libexec/aevora-worker-runtime/` with Python 3.12, libpython and
  libtorrent. The helper validates ownership, permissions, symlinks and
  libtorrent, and the worker runs unprivileged with `-u -I -S -B`. Both VPN
  installers upgrade the runtime atomically. The final packaged AppImage
  passed 131/131 live checks, including real protected torrent download,
  graceful and crash reconnect, leak probes, restart and mount removal. An
  actual Linux reboot was not run. AppImage SHA-256:
  `170bde25c23c5f4820ea8e57c3311d7a4c839a20ddc8cb42d86c8d42e3e239c4`.

- **Final performance and usability corrections (2026-12-30):**
  - Homepage startup now opens the saved homepage by default for existing
    RC15/RC16 profiles through a one-time `startupHomeRC16` migration; optional
    session restoration remains. Packaged homepage checks passed 9/9 on the
    final AppImage (clean profile, migrated RC15 profile, restart and explicit
    `startup=false`).
  - Torrent speeds display in decimal `MB/s` (two decimals) and `KB/s` for
    very low speeds, consistently in the table, graph and summaries.
  - Downloads show visible Pause, Resume, Stop and Delete buttons plus
    matching right-click actions. Pause/Stop keep partial files; Stop saves
    the source for later Resume. Delete offers torrent-only or torrent and
    files, requires confirmation before deleting files, and only deletes an
    Aevora-created safe folder.
  - YouTube first-navigation filtering was hardened for `ytInitialData`
    property replacement, XHR player/next responses and early readiness,
    while preserving Skip Ad, seeking, fullscreen and normal playback.
  - Slow-provider recovery no longer stops/restarts RiseupVPN while it is
    still establishing a tunnel, and helper `start-worker` is idempotent so
    reconnect leaves one worker. Final installed helper SHA-256
    `c90d66dc6fd37b8bb0945bc7c76446ebfd909693a953819d7e88799a99af60b2` and
    worker `ad8f1dedd99f4f603b63adaa709a2949f617751d2498bbf967e10328910c5de3`
    match the final AppImage. Packaged live suite passed **131/131 checks**
    (`.rc16-live/acceptance/pkg-live-203414`).
  - Protected legal Debian ISO benchmark with real Aevora worker vs
    qBittorrent v5.3.2 (libtorrent 2.1.3.0) in the same isolated RiseupVPN
    namespace (30 s trials): Aevora medians 16.93/17.57/15.37 MB/s, peak
    21.71 MB/s; qBittorrent medians 14.51/16.31/15.14 MB/s, peak 18.45 MB/s.
    Aevora median of medians was 16.93 vs 15.14 MB/s (about 12% higher).
    Direct unprotected medians: Aevora 36.38 MiB/s vs qBittorrent 35.93 MiB/s.
    Protected speed is mainly limited by the free RiseupVPN gateway/tunnel.
    Provider API/gateway transient failures occurred during testing and are
    documented in `RC16-TEST-REPORT.md`.
  - Final AppImage passed package verification and offscreen self-test;
    `/home/randallc/Documents/v130/SHA256SUMS` updated. RC15 was not
    overwritten and RC16 was not published. Windows, Android and Source.zip
    artifacts were not rebuilt for these final corrections.

## Version and packaging

- Desktop: `1.0.0-rc16`, BUILD 35.
- Android: `versionName 1.0.0-rc16`, `versionCode 35`, package
  `org.aevora.browser`, label `Aevora`; retains the original production signing
  identity when signed.
- Windows x64 installer: unsigned NSIS 3 build from the staged embedded Python
  3.12.10 runtime with updated RC16 sources and `pypdf`/`pypdfium2`.
- Preserve RC15 data and shortcuts; Windows installer installs to the same
  `%LOCALAPPDATA%\Programs\AegisPreview` folder.

## Verification summary

- Automated RC15 regression suites, RC16 password/printing/VPN suites,
  PrivadoVPN app fake-MCP/fake-adapter tests, RiseupVPN app fake-API/token
  tests, Android JVM tests and session fixture passed on 2026-12-28.
- Unprivileged netns WireGuard/nftables leak tests passed all 10 checks;
  worker RPC passed.
- Linux AppImage rebuilt on 2026-12-30 from the final acceptance sources via
  `bash build-linux.sh`; packaged file verification and packaged offscreen
  self-test passed. SHA-256
  `170bde25c23c5f4820ea8e57c3311d7a4c839a20ddc8cb42d86c8d42e3e239c4`;
  `../v130/SHA256SUMS` AppImage line updated and verified (the later
  2026-12-31 build `37a586be…` supersedes this digest; see the follow-up above).
  The Windows installer, Android APK and source archive were not rebuilt after
  acceptance changes and predate these sources; rebuild all before publishing.
  Nothing was published; RC15 was not overwritten.
- Android unsigned aligned APK compiled and badged correctly.
- Performance (build host, offscreen, 5 runs): before the filter cache,
  median 467 ms window ready and 29–32 ms local page load; after the cache,
  338 ms all-five median (335–346 ms warm, 525 ms cold), 29–30 ms local page
  load and ~402 MiB all-five median peak RSS; PIN KDF ~101 ms. Host-specific,
  not an RC15 comparison.
- Isolated RiseupVPN prototype passed 115/115 live checks (real package in a
  test namespace) for VPN/leak isolation, DNS lock, graceful/crash reconnect,
  torrent traffic and cleanup; host stay on `wlan0` with firewalld and Proton
  VPN preserved. Filter-cache/video-filter tests and the listed desktop
  regression checks passed on 2026-12-29.

## Known limits and blockers

- **Android production APK is not yet signed** because the keystore password
  was unavailable. Run `bash sign-android-release.sh` in a local terminal to
  sign and verify `../v130/Aevora-1.0.0-rc16-Android.apk`. Android device
  tests (including printing and PIN UI) are pending.
- Root VPN helper installation/live firewall activation was not run without
  user approval; only unprivileged netns and fake-helper tests were run. Live
  provider P2P testing was not performed. The Linux RiseupVPN isolated helper
  was live-tested on 2026-12-30 and 2026-12-31 with approval; see `VPN.md`.
- Linux protected torrents use the RiseupVPN app method (implemented and
  live-verified with the real package/polkit/network/firewall on 2026-12-30 and
  2026-12-31) or the approved root WireGuard helper. Windows protected
  torrents use the PrivadoVPN app method (implemented, fake-MCP tested, **not
  live-verified** with real PrivadoVPN/network/leak tests) or explicit
  Unprotected mode. RiseupVPN on Windows/Android fails closed; Linux has no
  official PrivadoVPN app; Android has no torrent engine.
- Physical printer/CUPS hardware output and native Windows manual testing were
  not performed. Windows installer is unsigned.
- No free VPN provider WireGuard config is bundled/auto-configured; no
  native OpenVPN support. The Windows PrivadoVPN app method and Linux
  RiseupVPN app method rely on the user's separately installed official app,
  account/terms and plan limits; neither app is bundled and no partnership is
  claimed.
- Copying a vault without the OS pepper prevents PIN unlock, and losing the
  OS credential store removes PIN unlock. Keep a master password backup. A
  same-user compromised desktop can access unlocked memory/OS secrets while
  logged in. Aevora has no independent security audit.

See `RC16.md`, `RC16-TEST-REPORT.md`, `VPN.md`, `PRINTING.md`,
`PASSWORDS-RC16.md` and `WINDOWS-RC16.md`.
