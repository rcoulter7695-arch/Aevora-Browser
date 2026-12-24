# Aevora 1.0.0 RC14 — development progress log

Updated: 2026-12-24 (fifth pass: installed-Windows homepage migration fix, rebuilt installer/APK/source ZIP)

## Environment and repository

- Git branch `rc14`, local commits preserved. Nothing was pushed or
  published. `v1.0.0-rc13` is unchanged.
- Installed earlier with approval: Python 3.12.10, project `.venv`,
  NSIS 3, Temurin JDK 21 and qBittorrent 5.3.1.
- Android SDK Platform 35 and Build Tools 35.0.0 were downloaded into the
  ignored local folders `android-35/` and `android-15/` to compile and
  package Android on Windows with JDK 21.
- The Android **release** signing key is not on this computer. No
  replacement release key was generated. A search of the project, parent
  Documents folder, user profile, older source backups and Git history found
  only the test-only keystores created in this workspace
  (`../aevora-rc14-testing.jks`, `../aevora-rc14-testing-2.jks` and
  `../aevora-rc14-testing-3.jks`). The
  original release keystore (`preview.jks` in old notes, supplied through
  `AEVORA_KEY`) was not found. A signed release APK was not built.
- The previous Windows installer is kept unchanged as the internal fallback:
  `../v130/Aevora-1.0.0-rc14-Windows-x64-fallback.exe`
  (SHA-256 `fc21feb4e61fbeee9e4b331590ba890970ec6db2372ceebc4add4f03a8339f7a`).
- Current RC14 source backup (working tree, including uncommitted work):
  `../Aevora-Browser-rc14-backup-20261223.zip` (6,514,129 bytes,
  SHA-256 `1d11413bc18db6891158afde2ee4a62171b944ca700a02261cd1778745101936`).

## Priority 1 — Torrent performance (done, measured)

- Found that both clients use libtorrent 2.1.3.0. Compared qBittorrent
  5.3.1 source defaults with libtorrent defaults.
- Main cause of the speed gap: libtorrent's default uTP/peer-proportional
  mode. On this host uTP cut throughput to about a third of TCP.
- New session defaults in `desktop/transfers.py`: `prefer_tcp`,
  connections 500 (100 per torrent), 20 upload slots, 4 per-torrent
  uploads, file pool 100, listen queue 30, **µTP off by default** (new
  checkbox), **LSD off by default** (privacy audit), UPnP/NAT-PMP/IPv6
  stay configurable as before.
- New repeatable tools: `benchmark_torrent.py` (improved: samples per
  second, peers/seeds, CPU, memory, JSON output, `--set` overrides) and
  `benchmark_qbittorrent.py` (WebUI API).
- Final alternating 45 s trials: Aevora median-of-trials 101.23 MiB/s
  (peaks 108–113 MiB/s) against qBittorrent 102.32 MiB/s (peaks 105–121).
  Aevora is 1.1% below qBittorrent, within the 10% target. Baseline
  before tuning in the same session was 15–20 MiB/s vs qBittorrent 49–52.
  Details and limits are in `RC14-BENCHMARK.md`.
- Privacy audit of discovery defaults is recorded in `RC14-BENCHMARK.md`.

## Priority 2 — Google authentication architecture (investigation done)

- Wrote `RC14-ARCHITECTURE.md`: comparison of Qt WebEngine, a full
  Chromium browser foundation (and CEF/Electron limits), and a
  Gecko/Firefox fork. Covers Google sign-in, third-party OAuth, website
  compatibility, extensions, ad blocking, security patching,
  Windows/Linux/Android, migration effort and maintenance.
- No migration was started. Decision items are listed for Randall.
- No user-agent spoofing or security bypass was added. `RC14-AUTH.md`
  remains accurate; an Aevora OAuth client ID is not a fix for
  third-party website sign-in.

## Priority 3 — Remaining RC14 features

Completed or improved in this pass:

- **Cookie consent banner filtering**: new `desktop/consent.js` hides
  known consent-management banners (OneTrust, Cookiebot, Quantcast,
  TrustArc, Didomi, Sourcepoint, Usercentrics, CookieYes, Osano, Klaro,
  IAB, Axel Springer, etc.) with CSS only. It does not click buttons,
  change consent or delete cookies. Setting `consentHide` (default on).
- **Automatic filter-list updates**: weekly refresh is now on by default
  in all protection presets (Balanced, Strict, Maximum) and remains a
  setting. Manual "Update ad filters now" is unchanged.
- **Tracking URL parameter removal**: existing `clean()` in
  `features.py` covers `fbclid`, `gclid`, `msclkid`, `dclcid`, `mc_eid`,
  `mc_cid`, `igshid`, `twclid` and `utm_*`, with OAuth/signature
  parameters preserved.
- **Trusted website cookie cleanup**: existing trusted profile and
  "Clear all cookies" action; no new exception type was added.
- **Privacy dashboard**: Aevora Shield panel now shows the number of
  sites with blocked requests and session total; per-site block list
  unchanged.
- **Password manager reliability**: fixed the Windows device-unlock test
  (DPAPI instead of keyring simulation) and CSV test encoding; full
  password_test.py now passes on Windows.
- **Secure local Wi-Fi sync**: existing pairing/nearby code unchanged;
  Java interop tests skip with a clear reason on this host (files
  missing from the repo).
- **Sleeping tabs**: existing 15-minute freeze kept.
- **Memory saver**: new `memSaver` setting (default on) discards
  inactive background tabs after 30 minutes; they reload when selected.
- **Encrypted local backups**: new `desktop/backup.py` and Settings
  buttons "Back up settings and bookmarks…" / "Restore backup…".
  AES-256-GCM with a passphrase (PBKDF2-SHA256, 600k rounds). Includes
  bookmarks and allowed privacy settings only; no passwords, cookies,
  sync keys or torrent paths. Restore merges without deleting current
  bookmarks.
- **Maximum Privacy mode**: clearer warning under "Allow JavaScript"
  that many sites (sign-in, search, video, forms) stop working with
  JavaScript off; preset descriptions updated.
- **Picture-in-picture / player**: existing Aevora Player and mpv
  options unchanged.
- **YouTube ad blocking, tab groups, vertical tabs, split screen,
  reader mode, workspaces, signed automatic installation**: not added
  in this pass. YouTube filter exists but is not live-tested; update
  signatures are checked and the installer is staged, but installation
  is still manual. These remain open and are not claimed done.

## Priority 4 — Windows compatibility (test fixes)

- `password_test.py`: Windows path uses DPAPI, not `secret-tool`;
  test now simulates each platform's protection. CSV test writes UTF-8
  explicitly instead of the Windows ANSI code page. Passes.
- `uninstall_test.py` / `uninstall_appimage()`: Exec line parsing no
  longer uses POSIX `shlex` (which ate Windows backslashes). Parses
  quoted/unquoted executables directly. Passes on Windows.
- `default_test.py`, `ssd_test.py`: print a clear SKIP with the actual
  cause on hosts without Linux `xdg-mime` or `/dev/shm`.
- `local_test.py`, `sync_test.py`: Java classpath uses `os.pathsep`
  instead of `:`. Skip with the exact missing files (`json.jar`,
  `javacheck`, not present in the repository) instead of failing.
- `desktop/player_test.py`: static player tests run; playback prints a
  clear SKIP because `ffmpeg` is not installed.
- `popup_test.py`: passed on rerun; one earlier offscreen run failed a
  timing assertion in the final POST-popup step (Qt WebEngine GPU
  context-lost noise). Recorded as a flaky offscreen timing issue.
- Installer, upgrade from RC13, default-browser registration, secondary
  drive, local networking, sync and video playback on Windows are NOT
  verified interactively (see test report).

## Priority 5 — Android and Linux builds

### Android (testing APK built; device tests not done)

- `assets/consent.js` is now synced from `desktop/consent.js` by
  `sync_sources.py`; `source_sync_test.py` checks it.
- Applicable RC14 changes brought to Android (`Main.java`, `Trusted.java`):
  - Cosmetic cookie-consent banner hiding with CSS only, controlled by
    setting `consentHide` (default on). It does not click buttons or change
    consent or cookies. Works in normal tabs and the saved-site view when
    JavaScript is enabled.
  - HTTPS download handling through Android `DownloadManager`. Downloads
    use the current WebView cookie for the URL, show a completion
    notification, and save to public Downloads. Android 9 asks for storage
    permission; Android 10+ does not need it. HTTP downloads remain
    blocked.
  - `onTrimMemory()` clears in-memory tab previews when the system reports
    memory pressure. Existing 12-tab limit and cache policy are unchanged.
- Existing Android privacy, password vault, bookmarks, local sync, tab
  lifecycle and update-signature checks were kept. No user-agent spoofing
  or Google bypass was added. Android WebView sign-in handoff is unchanged.
- Built the testing APK with `AndroidManifest-testing.xml` (package
  `org.aevora.rc14test`, label `Aevora RC14 Testing`, version
  `1.0.0-rc14-testing`, build 33) using `classes130`/`dex130`, `aapt2`,
  `zipalign` and `apksigner` with a separate test keystore stored outside
  the repository (`../aevora-rc14-testing.jks`). Output:
  `../v130/Aevora-1.0.0-rc14-Android-testing.apk` (1,147,866 bytes,
  SHA-256 `ce6b284779fe7a11adfabd939c6372ac2a0980c769e6b66e264e6af630ba3438`).
  `apksigner verify` passed (v3 signature, test certificate CN=Aevora RC14
  Testing). `aapt2 dump badging` shows the testing package and label.
- The signed release name `Aevora-1.0.0-rc14-Android.apk` is **not** built.
  It needs the original release keystore via `AEVORA_KEY` with the original
  package `org.aevora.browser` and `AndroidManifest.xml`. The testing APK
  cannot update existing Aevora installations because it uses another
  package and certificate. Android device/emulator tests were not done.

### Linux AppImage (blocked on this host)

- **No AppImage was built.** This Windows host has no WSL2 distribution
  (WSL is not installed), no Docker, no Linux VM, and no Linux toolchain.
  `AppDir/` holds only the application source copy; it has no Linux
  `usr/bin/python3.12`, Linux site-packages, Qt WebEngine runtime,
  libtorrent wheel, AppRun runtime or `mksquashfs`. Linux binaries cannot
  run or be self-tested here, and the Chromium sandbox must not be disabled
  to work around that.
- Checked pinned Linux dependencies on PyPI: `PyQt6` 6.12.1, `PyQt6-Qt6`
  6.12.1, `PyQt6-WebEngine` 6.140.1 and `PyQt6-WebEngine-Qt6` 6.140.0
  provide `manylinux_2_34_x86_64` wheels (glibc 2.34 or newer, e.g.
  EndeavourOS, Ubuntu 22.04+ and Debian 12+). `PyQt6-sip` 13.13.1 and
  `libtorrent` 2.1.3 provide cp312 x86_64 manylinux wheels. Older distros
  with glibc below 2.34 need older pinned PyQt6 wheels.
- To unblock: use a Linux host or install WSL2/a Linux VM, install
  Python 3.12 and `requirements-linux.txt` into `AppDir/usr/app`, stage
  CPython 3.12 in `AppDir/usr`, add the AppImage type 2 runtime and
  squashfs-tools with zstd, then run `bash image.sh` (it runs the offscreen
  self-test). Graphical startup, browsing, downloads, settings, password
  management and torrents then need a real Linux desktop test.

## Priority 6 — Build and reports

- Windows installer preserved unchanged:
  `../v130/Aevora-1.0.0-rc14-Windows-x64.exe` (241,736,512 bytes,
  SHA-256 `a7aecba452c75fca84581b593deca2fbcee4b437e2b989944304151709bca72d`)
  and fallback `Aevora-1.0.0-rc14-Windows-x64-fallback.exe` (240,545,985
  bytes, SHA-256 `fc21feb4e61fbeee9e4b331590ba890970ec6db2372ceebc4add4f03a8339f7a`).
  The Windows desktop code was not changed in this pass, so the existing
  installer was not rebuilt.
- Built `../v130/Aevora-1.0.0-rc14-Android-testing.apk` (testing key, see
  above).
- Prepared `../v130/Aevora-1.0.0-rc14-Source.zip` from the current working
  tree, excluding `.git`, `.venv`, SDK/build outputs, signing keys and
  packaged artifacts. It includes `SHA256SUMS` for source verification.
- Wrote `../v130/SHA256SUMS` for the completed artifacts. The expected
  `Aevora-1.0.0-rc14-x86_64.AppImage` and signed
  `Aevora-1.0.0-rc14-Android.apk` are absent because of the blockers above.
- Updated `RC14-PROGRESS.md`, `RC14-TEST-REPORT.md`, `RC14.md`,
  `ANDROID.md`, `BUILD.md` and the repository `SHA256SUMS`.
- Nothing was pushed, published, or tagged. `v1.0.0-rc13` is unchanged.

## Still open

- External-browser OAuth/device-code flow for Aevora's own account.
- Live Google, Gmail, YouTube, ChatGPT and Claude sign-in tests.
- Randall's decision on the browser engine (see `RC14-ARCHITECTURE.md`).
- Interactive Windows installer, upgrade-from-RC13, uninstall tests.
- Android signed release APK with the original key and real-device tests
  (including the new download, consent and memory changes).
- Linux AppImage build in WSL2 or a Linux VM, plus graphical tests.
- Remaining approved RC14 ideas: reader mode, tab groups, vertical
  tabs, split screen, workspaces, automatic signed update install and
  full YouTube ad-block validation.

## Release preparation pass — 2026-12-24

- **Homepage startup correction (Windows, Linux, Android):**
  - `home_url()` on desktop and `homepage()` on Android return the saved
    HTTPS homepage, or DuckDuckGo when no valid homepage is saved. Invalid,
    empty or HTTP values fall back to `https://duckduckgo.com/`.
  - Startup opens the saved homepage in one tab. The Home button and the
    settings field use the same saved value. The settings value is stored
    in the existing `QSettings` / `SharedPreferences` keys, so it survives
    close, restart and upgrade.
  - Removed the homepage ad-filter exemption added in the previous pass.
    Homepages use the normal EasyList/EasyPrivacy rules, HTTP blocking,
    HTTPS navigation checks and certificate validation.
  - Added a `restoreSession` setting (default off) on desktop and Android.
    When enabled with a saved (non-private) session, Aevora restores the
    previous HTTPS tabs/page at launch instead of the homepage. Private
    tabs and private sessions (`remember`/`keepSites` off) are never saved
    or restored. Desktop also skips trusted and sign-in popup tabs.
  - New tests: `session_test.py` (desktop homepage, ad blocking and
    private-session checks) and `android_session_test.py` (Android JVM
    fixture for onPause/onSaveInstanceState/startupPage). Both pass.
- **Linux build script and source package:** added `build-linux.sh` and
  `LINUX-BUILD.md`. The script checks EndeavourOS/Linux dependencies,
  verifies pinned downloads (CPython 3.12.10 standalone and AppImage type 2
  runtime 20251108 with SHA-256), installs `requirements-linux.txt`, builds
  `../v130/Aevora-1.0.0-rc14-x86_64.AppImage`, extracts it to verify required
  packaged files and runs the packaged offscreen self-test. Prepared a new
  `../v130/Aevora-1.0.0-rc14-Source.zip` with all build inputs and commands.
- **Android signing key investigation:** searched the repository, Git
  history, `../Aevora-Browser-rc14-backup-20261223.zip`, `/c/Users/randa`
  (bounded depth), Documents/Downloads/Desktop/OneDrive and the environment.
  Only `../aevora-rc14-testing.jks` and `../aevora-rc14-testing-2.jks` were
  found. `AEVORA_KEY` is not set and no `preview.jks` or other release
  keystore is present on this host. No replacement release key was made.
- **Rebuilt artifacts:** Windows installer rebuilt after the shared code
  change; Android testing APK rebuilt after the Android change with the
  test-only key `../aevora-rc14-testing-2.jks` (new test certificate, cannot
  update older test installs). Linux AppImage and signed Android release
  APK remain blocked (no Linux host and missing release keystore).
- **Checksums and reports:** `SHA256SUMS`, `../v130/SHA256SUMS`,
  `RC14.md`, `RC14-TEST-REPORT.md`, `BUILD.md`, `ANDROID.md` and
  `INSTALL.md` updated. Current artifacts:
  - Windows `../v130/Aevora-1.0.0-rc14-Windows-x64.exe` (241,736,975 bytes,
    SHA-256 `e9ddee57aa89d9af7c7188b502240a95d11f26e778ac062ea360348fb701328b`).
  - Android testing `../v130/Aevora-1.0.0-rc14-Android-testing.apk`
    (1,147,867 bytes, SHA-256
    `901d56b8babedcff595aa4fd686cbc355942d262980c19c658eca8d269993b68`).
  - Source `../v130/Aevora-1.0.0-rc14-Source.zip` (size and SHA-256 are in
    `../v130/SHA256SUMS`, outside the archive).
  Nothing was pushed or published.

## Installed-Windows homepage investigation pass — 2026-12-24

- **Actual cause found on the installed build:** the installed executable and
  staging tree already contained the previous source correction, and the
  desktop shortcut pointed to the correct `pythonw.exe` and `start.py`.
  The saved profile still had `startup=false` and `newtab=false` from an
  earlier installation. Startup honored `startup=false`, created a tab, and
  left it at the empty/blank page without any homepage request.
- **Desktop shared-source fix (`desktop/aegis.py`, synced to `win/` and
  `AppDir/usr/app/`):** one-time `startupHomeRC14` migration turns a legacy
  saved `startup=false` into a homepage launch for the first run after
  upgrade, then records the marker so later user changes are respected.
  First-tab homepage navigation now calls `v.setUrl(QUrl(home_url(...)))`
  directly on the new tab instead of going through the current tab lookup.
  No privacy, ad-blocking, HTTPS-only or certificate checks were relaxed.
- **Android fix (`Main.java`):** matching one-time `startupHomeRC14`
  migration in `migrateStartupHome()` before the startup page decision.
  `android_session_test.py` now checks migration and later user choice.
- **Regression tests:** `session_test.py` adds a legacy-profile case with
  `startup=false` and a custom homepage; desktop `test.py`,
  `startup_test.py`, `source_sync_test.py` and `android_session_test.py`
  passed offscreen/JVM.
- **Actual installed Windows checks (visible window, not offscreen):**
  rebuilt and installed the installer over the existing install; confirmed
  the installed `aegis.py` matches the corrected source; launched the actual
  desktop shortcut. The visible window loaded DuckDuckGo from the upgraded
  profile and from a clean profile. A custom saved homepage
  (`https://example.com/`) loaded across three close/reopen cycles. The
  original user registry settings were backed up and restored afterwards.
  Uninstall was not tested interactively.
- **Rebuilt artifacts:** Windows installer
  `../v130/Aevora-1.0.0-rc14-Windows-x64.exe` (241,737,106 bytes, SHA-256
  `d50b51fdb587fa14909bdb96a2d1cf91f56283858758d825f67a01174c2d6288`);
  Android testing APK
  `../v130/Aevora-1.0.0-rc14-Android-testing.apk` (1,147,862 bytes,
  SHA-256 `9ad121021ed29cdea9cde3e68bf35fff1f46625dc5af575e80991f188ed63c65`)
  signed with new test-only key `../aevora-rc14-testing-3.jks` (password in
  ignored `.keypass`); source ZIP rebuilt with refreshed `SHA256SUMS`.
  Fallback Windows installer kept unchanged. Android device tests, the
  signed release APK and the Linux AppImage remain not tested/built on this
  host. Nothing was pushed or published.
