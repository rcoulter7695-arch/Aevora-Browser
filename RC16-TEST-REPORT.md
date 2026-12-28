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
integration was claimed or tested (see `VPN.md`).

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

**Not verified:** native OS keyring/DPAPI/Android Keystore UI flows with real
hardware/desktop sessions; UI-driven migration from a copied RC15 profile
during this session (the migration logic and atomic failure path are unit
tested).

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

Five isolated-HOME offscreen runs of `benchmark.py` with the packaged Python
3.12.10 runtime (`desktop` and `.linux-build/AppDir/usr/app` on PYTHONPATH):

| Run | Window ready (ms) | Local 500-paragraph page load (ms) | Peak parent RSS (KiB) |
| ---: | ---: | ---: | ---: |
| 1 (cold-ish) | 716 | 29 | 448,124 |
| 2 | 449 | 30 | 446,184 |
| 3 | 447 | 30 | 445,976 |
| 4 | 452 | 28 | 445,612 |
| 5 | 444 | 28 | 446,180 |
| Median | **449** | **29** | **446,184 (~436 MiB)** |

These figures describe only this build host and offscreen mode; they are not a
comparison against RC15 or a real GPU/desktop session. No speedup claim is
made. Test-wall durations: password suite 3.1 s, printing suite 13.6 s,
VPN suite 3.6 s.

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

Final checksums are recorded in `../v130/SHA256SUMS` after all artifacts are
rebuilt. At the time of writing:

- `Aevora-1.0.0-rc16-x86_64.AppImage`: built by `build-linux.sh`, packaged
  verification and offscreen self-test passed. Rebuilt after the final source
  review changes; final digest in `SHA256SUMS`.
- `Aevora-1.0.0-rc16-Windows-x64.exe`: NSIS build from final synced sources;
  Wine install/upgrade/uninstall checks passed. Final digest in `SHA256SUMS`.
- `Aevora-1.0.0-rc16-Android.apk`: **blocked** — requires
  `bash sign-android-release.sh` in a local terminal to enter the keystore
  password for `~/.local/share/aevora-signing/android-release.p12`; expected
  signer SHA-256
  `7bb5e99047346d2a436c0bd12b8bc8a798283981a73540bbc20441a7de22035d`.
  Unsigned aligned APK verified at `aligned.apk` (not a release artifact).
- `Aevora-1.0.0-rc16-Source.zip`: created from the final tree after docs;
  includes nested source checksums and matches `SHA256SUMS`.

## Limits, blocked and skipped items

- Android production signing/APK and device tests are blocked on the local
  keystore password prompt; no signed Android artifact was produced here.
- Root VPN helper installation/live activation and firewall changes were not
  run (requires user approval); only unprivileged netns tests passed.
- No free VPN provider is integrated; limitation documented in `VPN.md`.
- No OpenVPN support in RC16; documented and rejected with a clear error.
- Physical printer/CUPS hardware tests, native Windows tests, and Android
  device print/password tests were not performed.
- No GitHub publish, no stable release, no overwrite of installed RC15.
