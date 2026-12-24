# Aevora 1.0.0 RC14 — test report

Report date: 2026-12-24 (fifth pass: installed-window homepage migration fix and rebuilt artifacts)
Host: Windows 11 (Git Bash), Python 3.12.10, PyQt6 6.12.1 / Qt 6.12.0,
libtorrent 2.1.3, JDK 21, NSIS 3, qBittorrent 5.3.1, Android Platform 35
and Build Tools 35.0.0 (downloaded locally for the testing APK).

Tests below ran on this host with `QT_QPA_PLATFORM=offscreen` and
`PYTHONPATH=desktop`, unless noted. Results are PASS, FAIL, SKIP, PARTIAL
or NOT TESTED. A host limitation is not marked as a product pass.

## Automated tests

| Suite | Result | Note |
| --- | --- | --- |
| `desktop/test.py` | PASS | Settings dialog now includes backup buttons and JavaScript warning. |
| `session_test.py` | PASS | Homepage default/validation/persistence, legacy `startup=false` one-time migration, Home button, ad blocking without homepage exemption, saved-session restore and private-tab exclusion. |
| `android_session_test.py` | PASS | Android JVM fixture: private sessions never save `sessionPage`/`resumePage` and never restore; saved sessions save and restore when enabled; disabled clears data; legacy `startup=false` migration runs once and later user choice is kept. |
| `rc14_test.py` | PASS | Protection presets, auth scope, new torrent defaults (prefer TCP, 500 connections, uTP off, limits, `utp=True`), encrypted backup round-trip/merge/wrong-passphrase, consent script is CSS-only. |
| `torrent_test.py` | PASS | Both local loopback transfers completed. |
| `cookie_test.py` | PASS | Privacy dialog and cookie controls. |
| `popup_test.py` | PASS (rerun) | First run failed a late timing assertion in the POST-popup fixture after GPU "context lost" messages; rerun alone passed. Offscreen timing flake. |
| `source_sync_test.py` | PASS | `desktop/`, `win/`, `AppDir/usr/app/` shared files match, including `backup.py` and `consent.js`; `assets/consent.js` also matches `desktop/consent.js`. |
| Android testing APK build | PASS (compiled, packaged, signed) | Rebuilt 2026-12-24 after the homepage migration correction. JDK 21, Android Platform 35, Build Tools 35.0.0; javac and d8 succeeded; aapt2 linked resources/assets; zipalign; apksigner signed and verified (v3, test certificate `../aevora-rc14-testing-3.jks`); `aapt2 dump badging` shows `org.aevora.rc14test`, label `Aevora RC14 Testing`, version `1.0.0-rc14-testing`, build 33. |
| `tab-test.py` | PASS | Android tab lifecycle fixtures (extracted from updated `Main.java`). |
| `node video-test.cjs` | PASS | YouTube response filter fixtures unchanged. |
| Android JVM tests (`PasswordDataTest`, `ShelfTest`, `QuickTest`, `VideoLinkTest`, `TrackerTest`, `AiSitesTest`) | PASS | Compiled against `classes130` and Platform 35 jar; all six passed. |
| `test-signing.sh` | PASS | Desktop signed fixture, expiry, corruption, rollback and staging passed; Android `ReleaseTest` verified valid, rollback, expiry and tampering on JVM. |
| `password_test.py` | PASS | Now passes on Windows: test simulates DPAPI for device unlock instead of `secret-tool`; CSV fixture writes UTF-8. Vault, CSV import, UI import, remembered fill and revocation checks pass. |
| `uninstall_test.py` | PASS | Passes on Windows after Exec-line parser fix (no `shlex` backslash loss). |
| `features_test.py` | PASS | Shield, site isolation, block-all, URL cleaning, theme and tab checks. |
| `shield_logo_test.py` | PASS | Privacy dashboard title unchanged; count and off state pass. |
| `address_test.py`, `compact_test.py`, `download_test.py`, `gmail_test.py`, `github_test.py`, `mobile_filter_test.py`, `navigation_test.py`, `private_test.py`, `quick_test.py`, `rc8_test.py`, `recall_test.py`, `resume_test.py`, `scroll_windows_test.py`, `startup_test.py`, `trusted_test.py`, `vendor_test.py`, `youtube_test.py` | PASS | Local fixtures only. |
| `desktop/player_test.py` | PASS (static) / SKIP (playback) | Canonical links, extraction interface, stream validation and player arguments pass. Local playback prints SKIP: `ffmpeg` is not installed. |
| `default_test.py` | SKIP | Needs Linux and `xdg-mime`; host is win32 without `xdg-mime`. Exit 0 with a clear message. |
| `ssd_test.py` | SKIP | Needs a separate Linux mount; `/dev/shm` is absent on Windows. Exit 0 with a clear message. |
| `local_test.py` | SKIP | Needs Java plus `json.jar` and `javacheck`, which are not in the repository. Classpath now uses `os.pathsep`. |
| `sync_test.py` | SKIP | Needs Java, `keytool`, `json.jar` and `javacheck` (the last two are not in the repository). Classpath now uses `os.pathsep`. |
| `tab-test.py`, `node video-test.cjs` | NOT RERUN | Passed in the first pass. |
| `desktop/bookmark_test.py`, `desktop/import_test.py`, `desktop/import_ui_test.py`, `desktop/pair_test.py`, `desktop/video_test.py` | NOT RERUN | Passed in the first pass; no related code changed except shared `aegis.py`. |

## Windows test failure causes and fixes

| Test | Actual cause on Windows | Fix |
| --- | --- | --- |
| `password_test.py` | `device_unlock.py` uses DPAPI on Windows, but the test simulated the Linux `secret-tool` keyring and expected that store to fill. CSV fixture used default ANSI encoding and failed on the BOM. | Test patches `dev.dpapi` on Windows, checks the device file is removed on forget, and writes CSV as UTF-8. |
| `uninstall_test.py` | `shlex.split` (POSIX mode) removed backslashes from the Windows temp path in the `.desktop` Exec line, so the shortcut was not matched. | `uninstall_appimage()` parses quoted/unquoted Exec paths directly; no POSIX shell parsing. |
| `default_test.py` | Uses `xdg-mime` and desktop entries, which only exist on Linux. | Clear SKIP on non-Linux or missing `xdg-mime`. |
| `ssd_test.py` | Requires `/dev/shm` as a second mount. | Clear SKIP when `/dev/shm` is absent. |
| `local_test.py`, `sync_test.py` | Hard-coded `:` Java classpath separator; `json.jar` and `javacheck` test classes are not in the repository. | `os.pathsep`; clear SKIP naming the missing files. |
| `desktop/player_test.py` | Needs `ffmpeg` for the local video fixture; not installed. | Static checks still run; playback SKIPs with the reason. |

## Benchmark (measured)

| Test | Result | Note |
| --- | --- | --- |
| Torrent speed vs qBittorrent | PASS (measured) | Same host, same legal Ubuntu 24.04.4 torrent, 45 s alternating trials, both libtorrent 2.1.3.0. Aevora median-of-trials 101.23 MiB/s (99.53 / 101.72 / 101.23), qBittorrent 102.32 MiB/s (77.56 / 117.11 / 102.32). Aevora is 1.1% below qBittorrent, within 10%. Peaks 110.71 vs 117.87 (6.1% below). CPU 84–94% vs 106–123% of one core. Peak RSS 290–316 MiB vs 102–113 MiB. Baseline before tuning: 15–20 MiB/s vs 49–52 MiB/s. See `RC14-BENCHMARK.md`. |
| Completion time | NOT MEASURED | About 4.2 GB of 6.2 GB downloaded in 45 s; no run finished. |

## Live and manual tests

| Test | Result | Note |
| --- | --- | --- |
| Google sign-in on a third-party website | NOT TESTED | Needs a built app and a personal Google account. Engine limits documented in `RC14-AUTH.md` and `RC14-ARCHITECTURE.md`. |
| Google account login (Gmail, YouTube) | NOT TESTED | Qt WebEngine may be rejected by Google; no user-agent spoofing. |
| ChatGPT login, Claude login | NOT TESTED | Needs accounts. |
| Login persistence after restart | NOT TESTED | Needs interactive run. |
| YouTube playback and ad blocking | NOT TESTED | Filter code unchanged; no live check. |
| Torrent per-file selection, speed limits, graph, interface binding, µTP/LSD checkboxes | NOT TESTED (UI) | Session options and presets are fixture-tested; UI not clicked. |
| Cookie consent banner hiding | NOT TESTED (live) | CSS-only script fixture-checked; not run on a live consent page. |
| Memory saver and sleeping tabs | NOT TESTED (live) | Freeze/discard logic fixture-limited; not observed on a real 30-minute idle tab. |
| Encrypted backup | PASS (unit) / NOT TESTED (dialogs) | Round-trip, wrong passphrase, merge-only, secrets excluded, UI buttons present; file dialogs not clicked. |
| Password import, autofill, sync with real data | NOT TESTED | Only fixture checks above. |
| Local Wi-Fi sync | NOT TESTED | Java interop files missing; unchanged. |
| Windows installer and visible startup | PASS (upgrade, clean profile, repeated reopen) / uninstall NOT TESTED INTERACTIVELY | Rebuilt `../v130/Aevora-1.0.0-rc14-Windows-x64.exe` (241,737,106 bytes, SHA-256 `d50b51fdb587fa14909bdb96a2d1cf91f56283858758d825f67a01174c2d6288`). Installed silently over the existing RC14 install, confirmed installed `aegis.py` matches the corrected source, and launched the actual desktop shortcut. The visible window loaded DuckDuckGo from the upgraded profile (with saved `startup=false`) and from a clean profile. A saved custom homepage (`https://example.com/`) loaded and stayed loaded across three close/reopen cycles. Registry settings were restored after testing. Fallback installer kept unchanged. Uninstall not tested interactively. |
| Default browser registration (Windows) | NOT TESTED | Needs installed build and Windows Settings interaction. |
| Upgrade from RC13 without data loss | NOT TESTED | Not installed. |
| Linux AppImage | BLOCKED (not built here) | No WSL2 distribution, Docker, Linux VM or Linux toolchain on this Windows host. `build-linux.sh` and `LINUX-BUILD.md` now automate the EndeavourOS build, packaged-file verification and offscreen self-test. The script was syntax-checked (`bash -n`) but cannot run on Windows. Pinned Linux wheels were checked earlier on PyPI. |
| Android testing APK | PASS (compiled/packaged/signed) / NOT DEVICE TESTED | Rebuilt `../v130/Aevora-1.0.0-rc14-Android-testing.apk` (1,147,862 bytes, SHA-256 `9ad121021ed29cdea9cde3e68bf35fff1f46625dc5af575e80991f188ed63c65`). Uses new test-only key `../aevora-rc14-testing-3.jks`, package `org.aevora.rc14test`, label `Aevora RC14 Testing`. Not installed on a phone or emulator and cannot update earlier test APKs.
| Android signed release APK | BLOCKED (not built) | The original release key (`AEVORA_KEY`) is not on this host. No replacement release key was generated. The release artifact must use `AndroidManifest.xml` (`org.aevora.browser`) and the original keystore so existing installs can upgrade. |
| Android device tests | NOT TESTED | No device or emulator. New consent hiding, downloads, memory trim, sign-in, YouTube blocking, password vault, bookmarks/sync and lifecycle need real-device checks. |
| Startup time and browser memory | NOT TESTED | Not re-benchmarked. Torrent session memory was measured (above). |
| Dependency vulnerability review | NOT TESTED | No audit tool run. |

## Artifacts

| Artifact | Size (bytes) | SHA-256 | Status |
| --- | ---: | --- | --- |
| `Aevora-1.0.0-rc14-Windows-x64.exe` | 241,737,106 | `d50b51fdb587fa14909bdb96a2d1cf91f56283858758d825f67a01174c2d6288` | Rebuilt after the homepage migration correction. Actual shortcut launch verified in a visible window for upgrade, clean profile, custom homepage and repeated reopen. Uninstall not tested interactively. |
| `Aevora-1.0.0-rc14-Windows-x64-fallback.exe` | 240,545,985 | `fc21feb4e61fbeee9e4b331590ba890970ec6db2372ceebc4add4f03a8339f7a` | Preserved unchanged as internal fallback. |
| `Aevora-1.0.0-rc14-Android-testing.apk` | 1,147,862 | `9ad121021ed29cdea9cde3e68bf35fff1f46625dc5af575e80991f188ed63c65` | Rebuilt with test-only key `../aevora-rc14-testing-3.jks`; not a release or upgrade build. |
| `Aevora-1.0.0-rc14-Source.zip` | see `../v130/SHA256SUMS` | see `../v130/SHA256SUMS` | Rebuilt with `build-linux.sh`, `LINUX-BUILD.md` and session tests; archive entries match included source `SHA256SUMS`. |
| `Aevora-1.0.0-rc14-x86_64.AppImage` | — | — | Not built (Linux environment blocker). |
| `Aevora-1.0.0-rc14-Android.apk` | — | — | Not built (release key blocker). |

The final artifact checksums are in `../v130/SHA256SUMS`. The source-tree
checksums are in the repository `SHA256SUMS`.

## Notes

- The Windows installer was rebuilt on 2026-12-24 from `../rc14-win-stage`
  with the embeddable Python 3.12.10 runtime and pinned wheels after the
  shared `aegis.py` correction. The repository working tree was not
  polluted with runtime files.
- Android was recompiled with the local Platform 35 and Build Tools 35.0.0
  folders and rebuilt on 2026-12-24 after the homepage migration correction.
  The testing keystore is outside the repository
  (`../aevora-rc14-testing-3.jks`); it is a test key, not a release key, and
  was not committed or packaged. Its password is kept in the ignored
  `.keypass` file and excluded from the source ZIP. The testing APK cannot
  update installed `org.aevora.browser` builds or earlier test APKs signed
  with `../aevora-rc14-testing.jks` or `../aevora-rc14-testing-2.jks`.
- Android release key investigation: no release keystore was found in the
  project, parent Documents folder, user profile search, older source backup
  or Git history. `AEVORA_KEY` is not set. The original key (`preview.jks`
  in old notes) must be supplied from its offline location before a signed
  release APK can be built. No replacement release key was generated.
- Linux AppImage was not built on this Windows host. `build-linux.sh` and
  `LINUX-BUILD.md` are included in the source ZIP for a native EndeavourOS
  build. The script was checked with `bash -n` only; the build and packaged
  self-test must run on Linux.
- `SHA256SUMS` was regenerated for the source tree. Build artifacts are
  listed in `../v130/SHA256SUMS`.
- Nothing was pushed or published. `v1.0.0-rc13` is unchanged.
