# Aevora Browser 1.0.0 RC16 release notes

Status: **release candidate on branch `rc16`; not published**. RC15 remains
the latest public prerelease. No stable release, GitHub release or upload was
made. Aevora Browser rides on Qt WebEngine and libtorrent; see `NOTICE.txt`
and `COPYRIGHT.txt`.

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

- Automated RC15 regression suites, RC16 password/printing/VPN suites, Android
  JVM tests and session fixture passed on 2026-12-28.
- Unprivileged netns WireGuard/nftables leak tests passed all 10 checks;
  worker RPC passed.
- Linux AppImage packaged file verification and offscreen self-test passed.
- Windows installer passed Wine silent install (RC15) → upgrade (RC16) with
  profile preservation → uninstall (profile preserved).
- Android unsigned aligned APK compiled and badged correctly.
- Performance (build host, offscreen, 5 runs): median 449 ms window ready,
  29 ms local page load, 436 MiB peak parent RSS; PIN KDF ~101 ms. No speedup
  claim and not an RC15 comparison.

## Known limits and blockers

- **Android production APK is not yet signed** because the keystore password
  was unavailable. Run `bash sign-android-release.sh` in a local terminal to
  sign and verify `../v130/Aevora-1.0.0-rc16-Android.apk`. Android device
  tests (including printing and PIN UI) are pending.
- Root VPN helper installation/live firewall activation was not run without
  user approval; only unprivileged netns and fake-helper tests were run. Live
  provider P2P testing was not performed.
- Protected torrents with VPN are Linux-only in RC16; Windows has explicit
  Unprotected mode only.
- Physical printer/CUPS hardware output and native Windows manual testing were
  not performed. Windows installer is unsigned.
- No free VPN provider is bundled/auto-configured; no OpenVPN support.
- Copying a vault without the OS pepper prevents PIN unlock, and losing the
  OS credential store removes PIN unlock. Keep a master password backup. A
  same-user compromised desktop can access unlocked memory/OS secrets while
  logged in. Aevora has no independent security audit.

See `RC16.md`, `RC16-TEST-REPORT.md`, `VPN.md`, `PRINTING.md`,
`PASSWORDS-RC16.md` and `WINDOWS-RC16.md`.
