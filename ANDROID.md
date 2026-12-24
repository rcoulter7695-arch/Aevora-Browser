# RC14 testing

RC14 desktop changes applicable to Android are in the RC14 source: cosmetic cookie-consent banner hiding (`Hide common cookie consent banners`, on by default, CSS only), HTTPS downloads through Android DownloadManager with the current WebView cookie, and tab-preview cleanup under memory pressure. The version is 1.0.0-rc14, build 33, label Aevora. Android still uses System WebView; Google sign-in handoff, no user-agent spoofing and the existing privacy controls are unchanged.

The startup and session correction is also in Android:

- Saved homepage loads at launch. Invalid, empty or HTTP values fall back to DuckDuckGo. The Home button loads the saved homepage.
- Ads, tracker filters, Safe Browsing, HTTPS-only navigation and certificate checks stay active for the homepage; there is no homepage filter exemption.
- New setting `Restore previous saved-session page at launch instead of the homepage (private tabs are never saved)` (`restoreSession`, off by default). It works only with saved mode (`rememberSites`). Strict/private sessions never write or restore `sessionPage` or `resumePage`.
- Existing RC13 and early RC14 profiles that saved `startup=false` load the saved homepage once after upgrade (`startupHomeRC14` migration), then honor later user changes.

The RC14 testing APK uses `AndroidManifest-testing.xml`, package `org.aevora.rc14test`, label `Aevora RC14 Testing`, and a separate test certificate. The latest testing APK was rebuilt on 2026-12-24 with `../aevora-rc14-testing-3.jks`; it cannot update the earlier test APKs signed with `../aevora-rc14-testing.jks` or `../aevora-rc14-testing-2.jks`. It does not update existing `org.aevora.browser` installs.

The signed release needs the original release keystore via `AEVORA_KEY` and `AndroidManifest.xml` with `bash make.sh`. Investigation on this host found only the test keystores outside the repository (`../aevora-rc14-testing.jks`, `../aevora-rc14-testing-2.jks`, `../aevora-rc14-testing-3.jks`). The original release key (`preview.jks` in old notes) was not found in the project, Git history, backups or user folders, and `AEVORA_KEY` is not set. Do not generate a replacement release key; obtain the original key from its offline location. The SDK folders `android-35` and `android-15` are build inputs, not included in the source archive or APK. Device testing of the new Android changes is still needed.

# RC13

Android now uses org.aevora.browser. See [RC13](RC13.md) before installing. The older instructions below describe earlier releases.

# RC12 testing

The side-by-side test APK uses org.aevora.rc12test and an independent test certificate. Keep RC11 installed. Release builds require the original signing key. For the test variant use AndroidManifest-test.xml in place of AndroidManifest.xml in a clean build and rename output to Android-Test.apk.

# RC11 testing

Android has a compact toolbar and searchable tab grid. Hold Bookmarks to save, hold the tab counter to add a tab, and use the menu for navigation. Disable tab previews in Settings if desired. They are held in memory and can include sensitive content. Sign-in storage for GitHub, Google and Claude is opt-in. Android WebView site data may reach disk before a later strict-mode launch clears it. If Google refuses WebView, open the original site in another browser from the menu and continue there. No login session transfers back.

# Aevora for Android · RC10

Install over the existing Aegis app. The package ID and signing certificate are unchanged. Use the tab counter or Menu → New tab to open and manage tabs. Only the current address may be restored after process termination.

# Android 1.0.0 RC7

Install over RC2. Tap the star to save a bookmark and select Show in Quick access. Hold the star or use Menu → Quick access. Use the bookmark row menu to pin or unpin. The most recently pinned link appears first. Pins are device-local. Android uses System WebView and does not include desktop torrents, desktop canvas rules or the desktop toolbar.

## Historical notes

See [0.7.3 release notes](RELEASE-0.7.3.md) for revised privacy settings and testing limitations.

# Aegis 0.6.1 for Android
Created by Randall Coulter • © 2026 Randall Coulter

Install the APK as an update to 0.6.0. The user-visible app label is Aegis. The original application identifier remains org.aegis.preview for update compatibility.

Open ☰ → Bookmarks. Existing and previously synced links without a folder appear in Mobile bookmarks. New HTML imports appear under Imported. Use the folder-plus button to create a folder. The three-dot menu on a bookmark offers Open, Edit bookmark, Move to folder, Copy link and Delete. Deleting a custom folder moves its contents to Other bookmarks. Search on the main screen covers all links. Inside a folder it searches that folder. The sort button offers ascending and descending titles or website order. The overflow menu includes All bookmarks, HTML import and Close. Tap the star on a web page to select a destination folder.

Folder organization is device-local. The Bookmarks bar folder is a collection, not a change to desktop toolbar settings. Names and URLs still use the original sync format. Site icons come from a small in-memory cache of pages opened during this session. Other sites use a colored initial.

This is an experimental build. Android device testing and an independent security audit are outstanding.

Build with JDK 21, Android SDK 35 platform in android-35, build tools 35 in android-15, ZXing Core 3.5.3 as zxing.jar, zip and a signing keystore named preview.jks. Set PASS in your environment then run bash make.sh. The original signing key is private and is not included. A different key produces a separate development build that cannot update this APK in place.

Android 0.6.4 shows Aegis in Recents with screenshot protection. Android can restore the current HTTPS address after task recreation. This does not preserve forms or login sessions. Desktop files remain at 0.7.3.
