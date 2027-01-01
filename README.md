<p align="center"><img src="desktop/aegis.png" width="84" alt="Aevora logo"></p>
<h1 align="center">Aevora Browser</h1>
<p align="center"><strong>A New Era of Privacy</strong><br>Private sessions, a compact toolbar and protection you can adjust for each site.</p>

**RC16 is a local release candidate on branch `rc16`; final acceptance passed and it is prepared for approval, not published.** [RC16 guide](RC16.md) · [RC16 test report](RC16-TEST-REPORT.md) · [RC16 release notes](RELEASE-1.0.0-rc16.md) · [VPN guide](VPN.md) · [Printing guide](PRINTING.md) · [Password vault guide](PASSWORDS-RC16.md). Manual acceptance passed on all three platforms: Linux 13/13 plus 117/117 automated live VPN checks, Windows 14/14 with automatic VPN protection disabled, and Android 11/11. Android-to-Linux Wi-Fi sync passed after a manual firewalld adjustment. Approved installers were preserved without rebuilding: Linux AppImage SHA-256 `d2043f01c64df3a6e30c6f0b8d5a5d99b69b8ff1e4be2d1a9c4400c068681087`, Windows x64 installer SHA-256 `3e20d01dd8bb041cc6f902cb62d06e7910f4908fa20e0295d233077618361609`, and production-signed Android APK SHA-256 `6c620e5dcb6dc6bfc6f30c0d1aabbd50d3cf7ba7abd4a09b9cf9d6ce4096ae7e`. The Android APK signature certificate matches RC15. Source.zip and `SHA256SUMS` are finalized in `../v130/`. Windows RiseupVPN automatic protection is unsupported on Windows, and the Windows VPN error popup truncates its message. Nothing was published; 1.0 Stable was not released.

**RC15 is the latest published public prerelease.** All 14 Linux desktop acceptance checks and all 13 Android acceptance checks passed. The Windows installer was built and passed automated packaging checks, but it was not manually tested on Windows (waived by the owner). [RC15 release guide](RC15.md) · [RC15 test report](RC15-TEST-REPORT.md) · [RC15 release notes](RELEASE-1.0.0-rc15.md) · [RC14 guide](RC14.md) · [RC13 trusted sites guide](RC13.md)

<p align="center"><strong>Public prerelease · 1.0.0 RC15</strong></p>
<p align="center">
<a href="https://github.com/rcoulter7695-arch/Aevora-Browser/releases/download/v1.0.0-rc15/Aevora-1.0.0-rc15-Windows-x64.exe"><img src="docs/windows.svg" alt="Download Windows x64"></a>
<a href="https://github.com/rcoulter7695-arch/Aevora-Browser/releases/download/v1.0.0-rc15/Aevora-1.0.0-rc15-x86_64.AppImage"><img src="docs/linux.svg" alt="Download Linux x86-64"></a>
<a href="https://github.com/rcoulter7695-arch/Aevora-Browser/releases/download/v1.0.0-rc15/Aevora-1.0.0-rc15-Android.apk"><img src="docs/android.svg" alt="Download Android APK"></a>
</p>
<p align="center"><a href="https://github.com/rcoulter7695-arch/Aevora-Browser/releases">All releases and checksums</a> · <a href="SECURITY.md">Security</a> · <a href="TESTING.md">Testing</a></p>

**Testing builds.** Windows Setup is unsigned. Check the SHA-256 digest against the file on the same release page. Claude Google sign-in may need the scoped `Reset Claude sign-in` action in the Sign-in check window.

![Aevora desktop showing a local sample travel journal](docs/browser.png)

## What stays on your device?

Private sessions keep browsing data temporary. Bookmarks, settings, saved passwords and downloaded files can remain on your device. Private browsing does not hide your IP address.

## Make the toolbar yours

Pin everyday bookmarks, rearrange shortcuts and keep the rest in the bookmark manager. On desktop, Aevora handles magnet links and torrent files without a separate torrent client. Regular downloads show progress in the desktop toolbar. Torrent transfers open their own window.

<img src="docs/quick.png" width="540" alt="Aevora desktop Quick access editor with example bookmarks">

## RC16

RC16 adds password-manager PIN/local unlock with OS-backed pepper protection (PIN never the only secret), throttling, auto-lock and atomic RC15 vault migration; desktop and Android printing through the native print framework/Qt PrintSupport with preview and Save as PDF; and Proton VPN-aware, provider-independent WireGuard torrent protection in an isolated kill-switched network namespace. Proton Free P2P is always blocked, generic compatible WireGuard configs are accepted, and normal torrents require explicit Unprotected mode. The free-provider investigation found no legitimate free provider with an official free static WireGuard/OpenVPN config that permits P2P and fits the isolation model; the limitation is documented and no subscription restriction was bypassed. On Linux, the preferred free method controls the separately installed official RiseupVPN app through its official local API, requires its safe token file, verifies status and VPN route, uses RiseupVPN's built-in firewall as the OS-level kill switch, pauses on loss, reconnects owned sessions and never stops a user-started session; no app is bundled and no partnership is pursued. RiseupVPN on Windows/Android detects and links only (fail-closed). On Windows, an optional PrivadoVPN app protection method uses the official installed app's local MCP control server (launch, connect, verify, bind torrents to the PrivadoVPN adapter, pause on loss, reconnect, owned-only disconnect). The Linux RiseupVPN isolated path is live-verified (2026-12-30, 113/113 checks; 2026-12-31 smart-VPN 91/91 checks and packaged restart 10/10); the Windows PrivadoVPN path is fake-server tested only. On Windows, PrivadoVPN traffic is bound to its adapter only (not an OS kill switch or isolation), Windows failure mode is pause/reconnect only, and live network/leak verification is not claimed. Windows RiseupVPN automatic protection remains unsupported, and the Windows VPN error popup truncates its message. Linux has no official PrivadoVPN app and Android has no torrent engine. The Windows RC16 installer (SHA-256 `3e20d01dd8bb041cc6f902cb62d06e7910f4908fa20e0295d233077618361609`) includes Download Shield, Microsoft Defender integration, printing/PDF libraries, RiseupVPN source and the Windows VPN fixes. Download Shield is local-only (staging, local ClamAV/Defender scanning, quarantine and completed-torrent scanning; see [DOWNLOAD-SHIELD.md](DOWNLOAD-SHIELD.md)); it is not implemented on Android. The Android RC16 APK (`org.aevora.browser`, versionCode 35) is production-signed with the original key; its certificate matches RC15. See [RC16.md](RC16.md), [RC16-TEST-REPORT.md](RC16-TEST-REPORT.md), [WINDOWS-RC16.md](WINDOWS-RC16.md), [ANDROID.md](ANDROID.md), [VPN.md](VPN.md), [PRINTING.md](PRINTING.md), and [PASSWORDS-RC16.md](PASSWORDS-RC16.md).

## RC15

RC15 adds narrowly scoped CAPTCHA and Cloudflare verification compatibility on desktop and Android: third-party cookies for known verification providers (Turnstile, Google reCAPTCHA, hCaptcha), request-guard exceptions for the same endpoints and first-party `/cdn-cgi/challenge-platform/` paths, and a reversible per-site verification helper setting. "Block all cookies" still takes priority. Certificate validation, HTTPS-only navigation and user-agent behavior are unchanged. RC15 also adds scoped Claude sign-in diagnostics and `Reset Claude sign-in`, plus a Secure/HttpOnly-aware cookie deletion fix. The owner's manual Linux desktop testing passed all 14 checks, including Claude Google sign-in with the reset action. Android acceptance passed all 13 checks on the production-signed APK, including installation, upgrade without data loss, CAPTCHA, authentication, background stability and YouTube ad blocking. The Windows installer passed automated packaging checks but was not manually tested on Windows (owner waived manual Windows acceptance). See [RC15-TEST-REPORT.md](RC15-TEST-REPORT.md).

## RC13 testing

Save selected sites in separate profiles. Use Android’s Google sign-in menu to continue in an external browser. YouTube filtering covers more player responses and skip controls. Some ads may still play.

## Upgrading from Aegis

Aegis is now Aevora. The new name appears on desktop and Android. Existing users keep their local profile and pairing identifiers.

## Browser features

- Filter additional YouTube ad placements and skip eligible video ads, including ad/promoted entries in page and feed data and video overlay ads.
- Manage multiple tabs on Android.

- Get a notification when a stable version appears on GitHub. Turn off launch checks in desktop Settings or Android About → Updates.
- Filter additional third-party tracking requests while retaining site controls.
- Allow canvas reading on selected Google Docs, Sheets, Slides and Drive pages on desktop. Test results cover local examples.

[RC13 installation](INSTALL.md) · [Build from source](BUILD.md) · [Release signing](RELEASING.md) · [Contribute](CONTRIBUTING.md)

Created by Randall Coulter · © 2026 Randall Coulter
