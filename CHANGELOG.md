- **Packaged AppImage worker-runtime fix (2026-12-30):** fixed `RuntimeError('Worker Python runtime is missing or not executable.')` by installing a root-owned Python 3.12/libtorrent runtime at `/usr/local/libexec/aevora-worker-runtime/`, validating root ownership/no write/no symlinks, running the worker unprivileged with `-u -I -S -B`, upgrading the runtime atomically from both VPN installers, and ignoring isolated-namespace RiseupVPN processes in host-session detection. The final packaged AppImage passed 131/131 live checks with real torrent download, leak probes, graceful/crash reconnect, restart and mount removal; actual Linux reboot not run. Final AppImage SHA-256 `170bde25c23c5f4820ea8e57c3311d7a4c839a20ddc8cb42d86c8d42e3e239c4`; RC15 not overwritten and RC16 not published.
# RC16

- **Final RC16 performance and usability corrections (2026-12-30):** fixed homepage startup for existing profiles with a one-time `startupHomeRC16` migration (clean profile, migrated RC15 profile, restart and explicit `startup=false` verified; 9/9 packaged homepage checks); changed torrent speed display to `MB/s` with two decimals and `KB/s` for very low speeds across table, graph and summaries; added visible Pause/Resume/Stop/Delete controls and matching right-click actions with partial-file preservation, source-based stopped resume, delete-only/delete-files choices and confirmation plus safe Aevora-folder deletion; hardened YouTube first-video filtering for `ytInitialData` property replacement, XHR player/next responses and early readiness while keeping Skip Ad, seeking, fullscreen and playback; fixed slow RiseupVPN recovery so it no longer stop/starts the provider while a tunnel is forming, and made helper `start-worker` idempotent to prevent duplicate workers. Final installed helper SHA-256 `c90d66dc6fd37b8bb0945bc7c76446ebfd909693a953819d7e88799a99af60b2` and worker `ad8f1dedd99f4f603b63adaa709a2949f617751d2498bbf967e10328910c5de3` match the final packaged AppImage. Final packaged AppImage passed 131/131 live checks in `.rc16-live/acceptance/pkg-live-203414`; packaged verification and offscreen self-test passed. Protected legal Debian ISO benchmark in the same isolated RiseupVPN namespace: Aevora 3×30 s medians 16.93/17.57/15.37 MB/s (peak 21.71) vs qBittorrent v5.3.2/libtorrent 2.1.3.0 medians 14.51/16.31/15.14 MB/s (peak 18.45); direct medians 36.38 vs 35.93 MiB/s; protected speed is mainly limited by the free RiseupVPN gateway/tunnel. Final AppImage SHA-256 `170bde25c23c5f4820ea8e57c3311d7a4c839a20ddc8cb42d86c8d42e3e239c4`; RC15 not overwritten and RC16 not published. Actual Linux reboot not performed; signed-in YouTube ads not tested; Windows/Android/Source.zip artifacts predate these final sources.

- **Desktop acceptance corrections (2026-12-30):** reset the login-prompt JS probe throttle on page sync/navigation so same-URL reloads show autofill/save prompts immediately (`desktop/aegis.py`, fixes the `password_test.py` regression). Fix overlapping/clipped Downloads and VPN UI with wrapping `FlowLayout`, vertical scrolling, a separate scrollable `VPN settings…` dialog, provider-specific settings groups (MCP port hidden for RiseupVPN), readable status/errors, and 100/125/150/200% + narrow screenshots. Fix Riseup helper install code 126 by staging helper/worker/installer in a short private temp directory, using an absolute interpreter, capturing stdout/stderr, verifying installed files, and distinguishing cancellation from execution failures; installed through the browser UI and verified root-owned SHA-256. Connect the password PIN feature to the production UI with explicit PIN/master-password choices and existing-vault enable/change/remove PIN, tested with live xcb + Secret Service keyring. Preserve YouTube Skip Ad controls and player overlays, improve pre-roll/mid-roll/unskippable/embedded handling, restore rate/mute and ended handling; real watch/iframe playback passed, signed-in ads remain untested. Fixed RiseupVPN startup race by retrying `/vpn/start` after backend readiness; live production isolated helper test passed 113/113 checks (VPN/tunnel/DNS, leak blocking, kill switch, graceful and crash reconnect, worker rebind, torrent traffic, cleanup) with host route, firewalld, Proton VPN and public IP preserved. Rebuilt Linux AppImage SHA-256 `170bde25c23c5f4820ea8e57c3311d7a4c839a20ddc8cb42d86c8d42e3e239c4`; `rc16_acceptance_test.py` passes; RC15 not overwritten and RC16 not published.
- Integrate the isolated RiseupVPN namespace design into production Linux Aevora (`vpn/aevora-riseup-helper.py`, `vpn/install-aevora-riseup.sh`, `vpn/uninstall-aevora-riseup.sh`, `RiseupIsolatedController`, `VpnController` default, `Transfers` remote worker session, worker `rebind`). Fixed tagged netns/veth/nftables/DNS resources, API relay, privilege drop, peer/PID/starttime validation and tagged cleanup; no silent fallback to host-wide VPN. `rc16_isolated_riseup_test.py` passes 8/8 groups; live root/polkit activation was not run because pkexec authentication was unavailable.
- Performance Phase 2: bounded Guard request-decision cache (10.63 → 0.79 µs per repeated-URL `denies()` call in a 3,600-call microbenchmark); login prompt JS probe throttled from 1.2 s to 4 s per unchanged active page; conditional ETag filter-list refresh with `curl --compressed` and unchanged-list compile skip; bounded HTTP caches (64 MiB private/trusted, 256 MiB saved); limited uBlock-style scriptlet filtering for the 45 shipped `##+js(...)` rules (unsupported scriptlets ignored safely). `rc16_phase2_test.py` passes.
- YouTube filter additions: prune more promoted/ad renderer keys, hide more overlay/search/brand promo selectors, and use the embedded `/embed/ID` path for short-ad acceleration. Actual xcb desktop startup: 832 ms cold / 563 ms warm window-exposed; DuckDuckGo homepage loaded at 1,570 ms on a cold profile. Real YouTube watch playback/seeking/fullscreen and embedded iframe playback passed; H.264 is unavailable in bundled QtWebEngine Chromium 140 and VA-API skips NVIDIA (VP9 software decode works), documented as a limitation. Signed-in YouTube ad behavior was not tested.
- Rebuild Linux RC16 AppImage from the final Phase 2 sources with `bash build-linux.sh`; packaged verification and offscreen self-test passed (`/home/randallc/Documents/v130/Aevora-1.0.0-rc16-x86_64.AppImage`, SHA-256 `b0d265e800958730d8ba56179a654ffd5796ffa3dfa7bdb69fcdf8652ca0d589`). RC15 was not overwritten; RC16 was not published. Windows installer and source archive were not rebuilt in this turn.
- Cache the compiled EasyList/EasyPrivacy ad filter engine in the profile and key it by filter content hash and adblock version (`desktop/update.py`); corrupt or stale caches fall back to a normal compile. Warm offscreen startup median dropped from 467 ms to 338 ms on the build host, with the first run slower by one compile.
- Extend the shared YouTube video ad filter (`desktop/youtube.js`, `assets/youtube.js`): prune promoted/ad renderer entries from `ytInitialData` and `/youtubei/v1/next` responses, clean top-level `player` metadata, hide more video overlay/promo elements (including YouTube Music promos), close eligible overlay ads, and ignore unrelated DOM mutations. Same-method tests (`video-test.cjs`, `youtube_test.py`, `mobile_filter_test.py`, `desktop/video_test.py`) pass; no remote requests, account access or media-file rewriting were added.
- Add and pass an isolated RiseupVPN namespace prototype test (real package, OpenVPN and libtorrent worker in `.rc16-live/proto/`): 115/115 checks for VPN/leak isolation, DNS lock, graceful and crash reconnect, torrent traffic and cleanup. A daemon watchdog removes stale DOWN `tun0` after an OpenVPN `SIGKILL`. Host `wlan0`, firewalld and Proton VPN were unchanged. Shipped RiseupVPN app integration remains separately live-test pending.
- Add desktop and Android password vault v2 with AES-256-GCM data/wrap encryption, PBKDF2-HMAC-SHA256 (600,000 iterations), a random vault key, and 4+ character PIN/local unlock protected by a random 32-byte pepper in the OS credential store (Linux Secret Service/KWallet, Windows DPAPI, Android Keystore). The PIN is never the sole secret; copied vaults cannot be offline brute-forced with a short PIN without the OS pepper.
- Add attempt throttling (5 failures then 30/60/120/300 s lockouts), auto-lock (desktop default 2 min with 1/2/5/10/30 min choices; Android screen-leave default plus timers), re-authentication for protection changes, master-password change/add, PIN change/remove with pepper rotation/deletion, and atomic migration of RC15 v1 vaults preserving autofill/import/export and failed-write safety.
- Add desktop printing: main menu Print, Ctrl+P, page right-click Print, website Print/`window.print()`, preview, printer list, physical print, Save as PDF, copies, page ranges, orientation, paper sizes (A4/Letter/Legal/A3/A5/B5/Tabloid), margins, scaling, background on/off, color/grayscale, duplex where supported, headers/footers, safe cancel and temp cleanup (`desktop/printing.py`).
- Add Android printing: native Print menu via `PrintManager`/`createPrintDocumentAdapter`, Android print preview/printers/Save as PDF, top-frame `window.print()` JS hook and duplicate-request throttle.
- Add Proton VPN-aware torrent protection on Linux with a separate isolated unprivileged libtorrent worker in a kill-switched `aevora-torrents` network namespace, dedicated WireGuard interface, nftables host/namespace rules, IPv6 disabled, namespaced DNS override, auto-connect, loss pause/resume, auto-reconnect, optional auto-disconnect and fail-closed protected mode. Proton Free is always blocked for P2P; unverified Proton configs require explicit paid-P2P-plan confirmation.
- Implement provider-independent strict WireGuard config support (Proton, hide.me, PrivadoVPN, Windscribe, Mullvad, IVPN, AirVPN and generic) with provider labels/notes, OS credential-store config storage and session-only fallback. Normal torrents require explicit confirmed Unprotected mode; no silent fallback. No interference with an existing Proton VPN app.
- Investigate a legitimate free P2P VPN provider on 2026-12-28: hide.me, PrivadoVPN, Windscribe, Proton and others. No free provider currently offers an official free static WireGuard/OpenVPN config (or supported API) that permits P2P and fits the isolated design (free options are app-managed dynamic tunnels or block P2P); the limitation is documented in `VPN.md`. No subscription restriction bypass, no untrusted public VPN server, no silent real-IP exposure. OpenVPN was investigated and deferred; `.ovpn` imports are rejected with a clear message.
- Add RiseupVPN external-app torrent protection as the preferred free option on Linux (`desktop/riseup_app.py`, `desktop/vpn.py`, `desktop/transfers.py`): detect the separately installed official app, show the official download page when missing, launch it with `--web-api --web-port <random port>`, require the safe user-owned 0600 token file and localhost-only official API, wait for backend readiness, connect automatically, verify `on` status plus an active VPN route, use RiseupVPN's built-in host firewall as the OS-level kill switch, keep torrents blocked until verified, pause on loss, reconnect Aevora-owned launched sessions, optionally disconnect, and never stop/disconnect a user-started session. Linux defaults to `riseup-app` when no WireGuard config exists; existing WireGuard configs still default to `wireguard`. Windows/Android detect RiseupVPN and provide official links but fail closed (Windows app has no kill switch/Linux-style API; Aevora Android has no torrent engine). No bundling or formal partnership; Riseup terms/P2P findings and pending live EndeavourOS test checklist are in `VPN.md`. Automated fake-API/token tests pass; live package/polkit/network/firewall verification remains pending owner approval. Existing PrivadoVPN, custom WireGuard, Proton safeguards, and fail-closed protections are unchanged.
- Add optional PrivadoVPN installed-app torrent protection on Windows using the app's official local MCP control server (`desktop/privado_app.py`): app detection, official download link, automatic launch when a torrent is requested, official `vpn_connect`/`vpn_disconnect`/`vpn_get_status` controls, PrivadoVPN adapter verification and IPv4-only torrent binding, fail-closed pause on VPN loss, automatic reconnect, optional auto-disconnect only for sessions Aevora started (never a user-started session), manual-connect prompt when automatic control is unavailable/disabled, and explicit Protected/Unprotected plus protection-method selection. Linux has no official PrivadoVPN desktop app and Android has no torrent engine; both are documented and fail closed. Automated tests use a fake local MCP server; live Windows network/leak verification with real PrivadoVPN is still pending and not claimed.
- Update version metadata to `1.0.0-rc16`, desktop/Android BUILD/versionCode 35; Android keeps package `org.aevora.browser` and label `Aevora`; testing manifest uses `org.aevora.rc16test`.
- Automated RC15 regression suites, RC16 password/printing/VPN/PrivadoVPN-app/RiseupVPN-app suites, Android JVM tests, packaged AppImage self-test, and Wine Windows install/upgrade/uninstall verification passed. Android production signing was blocked on the local keystore password prompt; root VPN helper live activation/firewall tests and the live RiseupVPN EndeavourOS/package/firewall test require approval and were not run (unprivileged netns leak checks all passed); physical printer, native Windows and Android device tests were not run.

# RC15

- Add narrowly scoped CAPTCHA and Cloudflare verification compatibility on desktop and Android: third-party cookies for `challenges.cloudflare.com`, Google reCAPTCHA (`google.com`/`gstatic.com` `/recaptcha/`), and `*.hcaptcha.com` on plain HTTPS first parties; request-guard exceptions for those exact endpoints and first-party `/cdn-cgi/challenge-platform/` paths.
- Add reversible per-site `verifySites` setting on desktop (Shield and Settings/backups) and `verifySite:<host>` on Android. Android temporarily enables DOM storage and third-party cookie state for a tab only after it loads a verification provider; "Block all cookies" still wins and nothing is persisted.
- Android default Strict mode and desktop verification pages can now complete CAPTCHA storage needs without globally disabling privacy protections. No user-agent spoofing or certificate-validation bypass was added.
- Add documented Claude sign-in hosts (`claude.com`, `www.claude.com`, `sso.claude.com`, `assets-proxy.anthropic.com`) and Google `/v3/signin/` to the existing ChatGPT/Claude compatibility scope, with desktop and Android tests. No change when the option is off.
- Owner manual Linux desktop testing on EndeavourOS passed all 14 checks (CAPTCHA/Cloudflare, YouTube ads, ChatGPT, Gmail, YouTube, bookmarks, passwords, torrents, homepage, responsiveness, and Claude Google sign-in using the scoped `Reset Claude sign-in` action). The underlying cause of the missing authentication cookie was not conclusively established. See RC15-TEST-REPORT.md.
- Second Claude sign-in investigation: add popup load trace (host and fixed sign-in path plus error code/domain/string, no query or tokens), popup profile, effective Claude cookie rule, `__Host-google-start` presence and trusted-host lines to Sign-in check; include `sso.claude.com` and `platform.claude.com` in trusted Claude profiles and record trust refusals. No change to blocking, CAPTCHA or cookie rules.
- Third Claude sign-in investigation: reproduce the missing-`__Host-google-start` HTTP 204 callback condition; add `Popup request` flow label, Claude sign-in cookie added/removed counts (no values) and callback key-name diagnostics (`code,state|error|none`) to Sign-in check. Add safe `Reset Claude sign-in` (Claude cookies and Claude site storage only; keeps other sessions, bookmarks and passwords) and fix Secure/HttpOnly-aware cookie deletion. No change to blocking, CAPTCHA, cookie policy, user agent or Google verification.
- Update version metadata to 1.0.0-rc15, build 34 / versionCode 34. Testing manifest uses `org.aevora.rc15test`.
- Recovered the original Android release keystore (`~/.local/share/aevora-signing/android-release.p12`); its certificate matches published RC13. Prepared SDK 35 inputs, added `sign-android-release.sh` for secure local terminal password input, and built and verified the production-signed Android APK with the original RC13 certificate (APK SHA-256 `d1a64c6d8b719d997f7209250212147c64c2aa7d0bac59cc760a69fc372a9c3a`).
- Owner Android acceptance passed all 13 checks on the production APK, including installation, upgrade without data loss, CAPTCHA compatibility, authentication, background stability and YouTube ad blocking.
- Built the Windows x64 NSIS installer from the final RC15 source with the staged embeddable Python 3.12.10 runtime and pinned `win_amd64` wheels (installer SHA-256 `4671d5c50bd53156960a036f8d459410dc2516c901da773b8014f51b8f8597a2`). Automated silent install, version and import checks passed under Wine. Manual Windows acceptance testing was waived by the owner; Windows has not been manually tested.
- Final release preparation: verified the final Linux AppImage, rebuilt the source archive with final documentation, ran the automated regression suites, updated `README.md`, `CHANGELOG.md`, `RC15-TEST-REPORT.md` and `RELEASE-1.0.0-rc15.md`, regenerated checksums, and published the public GitHub prerelease `v1.0.0-rc15` with all five release assets.

# RC14 development

- Allow essential third-party Google sign-in cookies on desktop (GSI, OAuth, sign-in and accounts.youtube.com) while keeping analytics and logging blocked. Block all cookies still takes priority. The first party must also be plain HTTPS.
- Allow Google Identity popups that open after an async sign-in step loses the user gesture; the opener must be plain HTTPS.
- Add Balanced, Strict and Maximum protection levels in Settings. Maximum turns JavaScript off.
- Split torrent discovery into separate UPnP, NAT-PMP, local peer discovery and IPv6 options. Add download/upload speed limits, network interface binding, per-file selection and a speed graph.
- Add `sync_sources.py` and `source_sync_test.py`: `desktop/` is the authoritative shared source for `win/` and `AppDir/usr/app/`.
- Add `benchmark_torrent.py` and RC14-AUTH.md / RC14-BENCHMARK.md notes.
- Update version metadata to 1.0.0-rc14, build 33 / versionCode 33.
- Packages, live sign-in tests and device tests for RC14 have not all been completed. See RC14-TEST-REPORT.md.

# RC13

Opt-in saved sites, Android Google sign-in browser chooser, desktop Claude popup handling, additional ad break filtering and Android signing changes.

# RC12 test build

Additional mobile skip buttons, independent skip timing for consecutive ads, fewer player scans, bounded tab preview cache and targeted Google sign-in resources.

# RC11 test build

New Android navigation, searchable tab cards and sign-in controls. Desktop preserves opener and form submission context for more user-initiated pop-ups.

# RC10 · Aevora Browser

A New Era of Privacy. Updated app labels, installers, launchers, About screens and update channel. Retained the A logo, profile locations and sync identifiers. Older releases remain under their original filenames and tags.

# RC9 · Desktop and Android

Shared YouTube filtering covers nested player metadata, more eligible skip buttons and promoted cards. Android adds tabs and gesture-opened windows. Desktop retains its existing tabs. The Windows installer is unsigned. This is a test release.

# 1.0.0 RC8 · Testing only

Daily GitHub stable-release alerts, 13 additional third-party filter domains and desktop canvas access on selected Google document pages. Windows Setup is unsigned. Installation is manual. Read TESTING.md for limits.

# Android RC7

Package version 26. Pin or unpin bookmarks from the save dialog or bookmark menu. Hold the star to open Quick access. APK signing certificate matches RC2. Android device tests pending.

# Desktop RC7

Gmail attachment compatibility for CSV previews. The preview tab can read canvas pixels while the Gmail projector URL is active. Cookies, network filters and sign-in rules are unchanged. Close and reopen the attachment after updating. Android unchanged.

# Desktop RC6

Custom Quick access shortcuts in the Bookmarks menu and bar. Includes search, reordering, adding the current page, local shortcut labels and restoring automatic recent bookmarks. Android unchanged.

# Desktop RC5

VendorSuite compatibility for generated order previews. Allows canvas readback in the VendorSuite page and preserves user-initiated blank and same-origin document popups. Cookies, network filtering and page zoom are unchanged. Android remains RC2.

# Desktop RC4

After Save As, regular web downloads show progress on the download arrow. Hover for details or click it to manage downloads. Ctrl+J also opens the panel. Torrent files and magnet links still open the window. Android is unchanged.

# Desktop RC3

The new default uses two rows with tabs above a compact navigation bar. The first RC3 launch hides the bookmark shelf. Ctrl+Shift+B restores it. The status bar appears for messages, full screen exit and sign-in checks. Page zoom is unchanged. Android remains on RC2.

# 1.0.0-rc2

The Shield control uses the Aegis logo alongside its blocked count. Click or tap the logo to manage protections. Android version code 25.

# 1.0.0-rc1

- Added signed release metadata verification and automatic download support with user-approved installation. No feed is configured in this candidate.
- Added Linux --install, per-user launcher setup and matching icon cleanup.
- Updated Windows Start and desktop shortcuts, removal of old Preview shortcuts and a preflight file check before upgrading.
- Preserved the Android application ID and signing certificate. Raised the version code to 24.
- Added local signing tools, negative tests, Linux benchmarks and release documentation.

See HISTORY.md for earlier releases.
