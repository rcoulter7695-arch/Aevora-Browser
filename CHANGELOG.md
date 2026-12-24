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
