# RC16 development

Automated RC16 testing on 2026-12-28 (Linux x86-64, packaged Python 3.12.10 runtime, offscreen Qt): all RC15 regression suites passed after explicit-Unprotected fixture updates for four low-level torrent tests, the Android session fixture pause-hook stub update, and isolated-HOME execution of `private_test.py`. New suites `rc16_password_test.py`, `rc16_printing_test.py`, `rc16_vpn_test.py`, `rc16_privado_app_test.py` and `rc16_riseup_app_test.py` passed, including all 10 unprivileged netns WireGuard/nftables leak and kill-switch checks, worker RPC, fake-MCP/fake-adapter PrivadoVPN app checks and fake local API/token/route RiseupVPN app checks (live Windows PrivadoVPN network/leak testing and live EndeavourOS RiseupVPN package/polkit/firewall/leak testing were not performed; the RiseupVPN live test requires owner approval before installing packages or changing networking). Android JVM tests `AiSitesTest`, `LoginTest`, `PasswordDataTest`, `TrackerTest` and `android_session_test.py` passed. The Linux AppImage built and its packaged offscreen self-test passed. The Windows installer passed Wine silent install (RC15), upgrade to RC16 with profile preservation, and uninstall with profile preservation. The Android unsigned aligned APK compiled and badged as `org.aevora.browser` versionCode 35/versionName 1.0.0-rc16, label Aevora. Android production signing, Android device printing/PIN tests, physical printer/CUPS testing, native Windows testing, live root VPN helper/firewall activation and live RiseupVPN/EndeavourOS testing were not performed; see RC16-TEST-REPORT.md and VPN.md.

2026-12-31 follow-up superseding those limits: approved live freshclam updated the ClamAV database to 2026-12-31 (28227), shared `clamav-daemon` clean/EICAR scans passed, the Linux RiseupVPN isolated helper and smart-selection live checks passed (113/113 on 2026-12-30 and 91/91 on 2026-12-31), the final packaged AppImage passed 116/117 checks with only a cancelled restart prompt, and the focused same-image restart recheck passed 10/10. Full suite passed 53 test scripts plus `sync_sources.py --check` (0 failures). Actual Linux reboot, real signed-in YouTube ads, Windows PrivadoVPN live test and Windows/Android runtime tests remain unperformed; Windows/Android/Source.zip artifacts were not rebuilt at that time. See RC16-TEST-REPORT.md and RC16.md.

2027-01-01 final Linux approval, Windows/Android builds and release preparation: owner-reported Linux manual acceptance passed 13/13 and automated live VPN/failure-mode checks passed 117/117; approved Linux AppImage SHA-256 `d2043f01c64df3a6e30c6f0b8d5a5d99b69b8ff1e4be2d1a9c4400c068681087` is frozen and preserved byte-identically. The final Windows x64 installer (SHA-256 `3e20d01dd8bb041cc6f902cb62d06e7910f4908fa20e0295d233077618361609`) passed Wine RC15 install, RC16 upgrade with file/marker/shortcut/ARP checks and uninstall; Windows Python under Wine passed pypdf/pypdfium2 PDF render, DPAPI and PyQt6/printing import smoke; ten Windows-source feature suites plus focused Defender fixture checks passed (`WINDOWS_FINAL_FAILURES=0`). Android RC16 compiled unsigned/aligned (`org.aevora.browser`, versionCode 35, versionName 1.0.0-rc16, label Aevora); badging and YouTube/consent assets matched; `AiSitesTest`, `LoginTest`, `PasswordDataTest`, `QuickTest`, `ResumeTest`, `ShelfTest`, `TrackerTest`, `VideoLinkTest`, `android_session_test.py`, `tab-test.py`, `video-test.cjs` and `mobile_filter_test.py` passed. Android production signing is still blocked on the local keystore password; Android device/printing/PIN/background tests, native Windows manual/Defender/PrivadoVPN live tests, physical printer/CUPS testing and real signed-in YouTube ads remain unperformed. No publication, stable release or RC15 overwrite. See `RC16-TEST-REPORT.md`, `RC16-LINUX-ACCEPTANCE.md`, `WINDOWS-RC16.md` and `ANDROID.md`.

# RC15 development

Owner manual Linux desktop testing on EndeavourOS passed all 14 checks, including Cloudflare, Google reCAPTCHA, hCaptcha, YouTube ad blocking, ChatGPT authentication, Gmail, YouTube login, bookmarks, passwords, torrent downloads, homepage startup, browser responsiveness and Claude Google sign-in using the scoped `Reset Claude sign-in` action. The underlying cause of the missing authentication cookie was not conclusively established; see RC15-TEST-REPORT.md for the investigation. The reCAPTCHA v3 demo showed a quota warning and the Turnstile demo used a public testing key.

Automated regression suites passed on 2026-12-24 with PyQt6/PyQt6-WebEngine and the packaged Python 3.12.10 runtime: rc15_test.py, desktop/test.py, cookie_test.py, trusted_test.py, session_test.py, popup_test.py, github_test.py, claude_auth_test.py, claude_live_test.py, source_sync_test.py, rc14_test.py and the additional fixture suites listed in RC15-TEST-REPORT.md. JVM checks AiSitesTest.java, LoginTest.java and android_session_test.py passed. Windows installer, Android production signing/device tests remain open. See RC15-TEST-REPORT.md for exact results and limits.

# RC13

Local fixtures exercise separate desktop profiles, host boundaries, Google popup POST preservation, tabs, YouTube and signed update verification. Live sign-in and native Windows and Android tests pending.

# RC12 testing

Offscreen desktop, tab lifecycle, Android host and tracker fixtures, Node response filtering, consecutive ad buttons, playback restoration and desktop/Android update verifier fixtures passed. Test APK signature verified. Live sign-ins, real ads, resource benchmarks, Android device tests and Windows execution pending.

# RC11 local checks

Linux self-test and 20 offscreen suites passed. github_test.py uses local fixtures to verify window.opener messaging and captures a POST before blocking the network request. Windows archive and packaged script checks passed. APK certificate matches RC10. Android tab lifecycle and sign-in origin tests used local fixtures. Live accounts, Android rendering and native Windows testing remain pending.

# RC10 · Aevora

Linux AppImage self-test and 19 offscreen suites passed, including simulated YouTube, Gmail, VendorSuite, downloads, password, cookie, upgrade notification and uninstall checks. A separate temporary HOME installation replaced the old executable and preserved a settings marker. Windows archive integrity and staged source comparison passed. Android certificate matched RC9. Node video and simulated tab tests passed. Live account, real profile migration, native Windows and Android testing remain outstanding.

# RC9 local checks

Run node video-test.cjs and python3 tab-test.py with a JDK. Run youtube_test.py with the desktop runtime and desktop on PYTHONPATH. These fixtures simulate player metadata, ad state and tab changes. They do not verify signed-in YouTube or physical Android or Windows devices.

# RC8 validation

Linux offscreen AppImage self-test passed. The following 17 desktop suites passed against the staged runtime using isolated settings where supported.

Gmail, VendorSuite, popup, features, download, compact, quick, cookie, private, password, navigation, address, torrent, recall, startup, shield logo and uninstall. Keyring tests used a simulation. Site fixtures do not establish live compatibility. rc8_test.py checked URL boundaries, tracker matching and mocked GitHub replies.

Five offscreen benchmark.py launches measured a median 969 ms to window creation and 54 ms to load a local 500-paragraph document. Median parent peak RSS was 310,988 KiB, excluding child processes. These figures only describe the build host.

Windows NSIS archive passed 7-Zip testing. Extracted browser script, update module and channel matched staging. APK signature verified with the RC7 certificate. JVM TrackerTest, QuickTest and ShelfTest passed. Disposable RSA fixtures passed desktop and Android verification including expiry, corruption and rollback. No production signing key was used for the feed.

Before stable, test Windows install, upgrade and removal, Android device upgrade and resume, Linux graphical use, actual GitHub notifications, Gmail CSV, VendorSuite PDFs, OAuth, and large downloads. Benchmark real workloads and review engine patch levels, licensing and signing custody. No independent audit was performed.

# Android RC7

QuickTest and ShelfTest passed on the JVM. The APK signature was verified and matched RC2. Native testing remains pending.

# Desktop RC7

Run gmail_test.py with the desktop modules on PYTHONPATH. The synthetic CSV test creates an iframe and draws sample text, then checks canvas readback before, during and after preview. RC6 returned SecurityError in preview. RC7 passed including same-document history changes, alternate origins and tab isolation. No mailbox or actual attachment was accessed. Linux self-test and regression checks for VendorSuite, popup handling, Shield, downloads, compact layout, Quick access and cookies passed. Native Windows UI testing remains pending.

# Desktop RC6

Run quick_test.py with desktop on PYTHONPATH in a temporary profile. Linux offscreen checks covered the 21st shortcut, menu overflow, toolbar population, current tab pinning, moving, renaming, removal and restoration with 35 original bookmarks preserved. The AppImage self-test, compact layout, bookmark manager and synthetic VendorSuite tests passed. Native Windows UI testing pending.

# RC5 desktop tests

Run vendor_test.py with the desktop modules on PYTHONPATH. This local synthetic viewer invokes the HTTPS navigation callback and uses setHtml with a VendorSuite base URL. It draws a rectangle, reads a pixel, draws sample text in an iframe and opens a generated document on click. RC4 returned SecurityError. RC5 passed the fixture and scope checks. No real account, order data or live PDF was accessed. The Linux self-test, popup, Shield, file download, compact layout and cookie tests passed. Native Windows and authenticated site testing remain pending.

# Desktop RC4

Run download_test.py with the desktop modules on PYTHONPATH in an isolated profile. Linux tests include a WebEngine data URL with a mocked file picker, simulated known and unknown lengths, concurrent transfers, pause, cancel, completion and torrent routing. Local torrent and folder recall tests passed. Native Windows testing remains pending.

# RC3 desktop tests

A 1280 × 650 Linux offscreen window with two tabs gained 108 logical pixels of page height, from 465 with bookmarks visible in RC2 to 573 with the default RC3 layout. OS title bars are excluded. Run compact_test.py against the desktop modules. Add, move, select, close, overflow, status notifications, bookmark toggling and the Shield panel passed. Windows visual testing is pending.

# RC2 logo checks

Linux offscreen checks verified the logo, accessible name, blocked count, filters-off state and panel click. Run shield_logo_test.py with the desktop modules on PYTHONPATH. AppImage self-test and Android signature continuity passed. Windows and Android visual checks remain pending. Performance numbers below are from RC1.

# RC1 test report

## Results

Linux x86-64 used software rendering in an offscreen container. The packaged AppImage self-test passed. Additional passes covered navigation, tab search, Shield, address entry, private cookie restart, privacy settings, simulated-keyring autofill, local torrent transfers, recall and window startup. The final installer copied the AppImage byte-for-byte into a test home and created a custom XDG launcher. Uninstall tests mocked Trash and checked cancellation and unrelated launcher preservation. No real user profile was deleted.

The Windows NSIS archive passed 7-Zip integrity testing. Extracted updater and desktop modules were compared with staged source. The Android APK passed apksigner verification and matched the 0.9.3 signer. Neither platform had native device UI testing.

A disposable RSA-3072 key signed local fixtures. Desktop and Android JVM verification accepted valid metadata and rejected modified, expired and lower-build fixtures. Desktop also rejected malformed metadata and tampered package bytes. No production key or live GitHub feed was used.

## Performance

Five Linux runs measured time from Python entry in benchmark.py to the window show call. A separate Qt page using the same profile loaded 500 local paragraphs after a 750 ms settling interval. This avoids weakening top-level navigation restrictions. Peak memory was the parent process only.

| Run | Window ms | Local page ms | Peak parent KiB |
|---|---:|---:|---:|
| 1 | 1180 | 70 | 339076 |
| 2 | 851 | 41 | 338792 |
| 3 | 803 | 67 | 338912 |
| 4 | 811 | 36 | 338632 |
| 5 | 858 | 37 | 339152 |
| Median | 851 | 41 | 338912 |

These figures exclude AppImage mounting, network time and renderer memory. They do not measure first paint or demonstrate a speed advantage over other browsers.

## Repeat locally

Use the virtual environment in BUILD.md, an isolated test user and a disposable profile. Tests can change settings. From the project root run

~~~sh
export PYTHONPATH="$PWD/desktop"
export QT_QPA_PLATFORM=offscreen
sh test-signing.sh
python desktop/test.py
for test in navigation features address uninstall private cookie password torrent recall startup
do
    python "${test}_test.py" || exit 1
done
for i in 1 2 3 4 5
do
    python benchmark.py
done
~~~

## Stable release gates

- [ ] Review engine and third-party security patches and resolve high-impact findings.
- [ ] Verify clean build instructions and independently held signing keys.
- [ ] Test new install, 0.9.3 upgrade, profile retention, defaults, uninstall and rollback on Windows and EndeavourOS.
- [ ] Test Android upgrades, downloads, background recovery and private data removal on real devices.
- [ ] Exercise signed updates end to end against a staging repository and check opt-out behavior.
- [ ] Verify Claude, ChatGPT and YouTube sign-in with test accounts. Check site permissions and secure storage.
- [ ] Compare cold startup, process-tree memory, CPU, crashes and battery use on target hardware.
