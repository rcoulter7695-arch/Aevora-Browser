# RC16 testing

Final RC16 Android build: 2027-01-01. The production-signed APK is
`../v130/Aevora-1.0.0-rc16-Android.apk`. Owner-reported manual device
acceptance passed **11/11**. Android-to-Linux Wi-Fi sync passed after a manual
firewalld adjustment.

- Manifest: package `org.aevora.browser`, versionCode `35`, versionName
  `1.0.0-rc16`, label `Aevora`, minSdk 28, target/compileSdk 35. The production
  manifest has no debugging flag and no testing label. `AndroidManifest-testing.xml`
  remains the separate test manifest.
- Signed release APK: `../v130/Aevora-1.0.0-rc16-Android.apk` (1,168,366 bytes,
  SHA-256 `6c620e5dcb6dc6bfc6f30c0d1aabbd50d3cf7ba7abd4a09b9cf9d6ce4096ae7e`),
  with `../v130/Aevora-1.0.0-rc16-Android.apk.idsig` (SHA-256
  `f2b8978290c0b3b14a559eef95231144740f0e5345e500166cda13b84ec1a60c`).
- Signature verification (`android-15/apksigner verify --verbose --print-certs`):
  APK Signature Scheme v3 verified; signer DN `CN=Randall Coulter, O=Aevora
  Browser`; certificate SHA-256
  `7bb5e99047346d2a436c0bd12b8bc8a798283981a73540bbc20441a7de22035d`. This is
  the same certificate as `../v130/Aevora-1.0.0-rc15-Android.apk`, so the
  production signing identity matches RC15.
- Unsigned aligned build kept for build checks only:
  `.rc16-live/Android-1.0.0-rc16-unsigned-aligned.apk` (SHA-256
  `0394048b31b0f0783e6eb5cbe0c17843559ea0786d68e7a51bb9aee3775a9355`). It is
  not a release artifact and must not be published.
- Build checks: `javac`, `d8`, `aapt2 link` and `zipalign` all returned 0.
  Badging verified the package, versionCode 35, versionName `1.0.0-rc16`, label
  `Aevora` and launchable activity. APK assets `youtube.js` and `consent.js`
  match `desktop/youtube.js` and `desktop/consent.js` byte-for-byte.
- Upgrade compatibility: same application ID `org.aevora.browser` and
  versionCode 35 (RC15 was 34), signed with the original production
  certificate. The owner reported that Android manual acceptance passed 11/11.

## Verification performed

- Android JVM tests passed: `AiSitesTest`, `LoginTest`, `PasswordDataTest`,
  `QuickTest`, `ResumeTest`, `ShelfTest`, `TrackerTest`, `VideoLinkTest`
  (RC=0 with `java -ea`). They cover site roots, sign-in origin boundaries,
  Java crypto and v2 vault/import, Quick access, recovery state, Shelf behavior,
  tracker blocking and video link cleanup.
- `ReleaseTest.java` was not runnable with the local tree because it
  needs local signed update fixtures (`aegis.feed`, `expired`) and a public key
  in `desktop/channel.txt`; it failed on the missing key fixture. This is a
  fixture prerequisite, not a production Android test failure.
- Fixture tests passed: `android_session_test.py` (session/private behavior),
  `tab-test.py` (tab lifecycle, extraction narrowed to tab methods because the
  new print methods need the real Android SDK), `node video-test.cjs`
  (YouTube filter fixtures) and `mobile_filter_test.py` (offline WebEngine
  mobile filter fixture).
- Homepage/session behavior is implemented and exercised by source/fixture
  tests: saved homepage loads at launch, invalid/HTTP values fall back to
  DuckDuckGo, Home loads the saved homepage, and `startupHomeRC14`/
  `migrateStartupHome` migration exists. Strict/private sessions do not save
  or restore session pages.
- YouTube blocking uses the packaged `assets/youtube.js` (matches desktop
  source) and `youtube_test.py`/`video-test.cjs` fixtures passed. The owner
  reported Android manual acceptance passed 11/11.
- Background/lifecycle: `Main.onPause()` hooks and the session test passed;
  tab lifecycle passed.
- Printing: `Main.java` compiles with Android `PrintManager`,
  `createPrintDocumentAdapter` and top-frame `window.print()` filtering
  (`printFilter`/`requestPrint`/`printPage`).
- Security features: HTTPS-only navigation, certificate validation, Safe
  Browsing, tracker/ad filtering, per-site controls and password vault code
  compile and pass JVM/source fixture checks.
- Manual acceptance (owner-reported): Android passed 11/11 checks on
  2027-01-01. Per-check logs are not stored in this repository.

## Android-to-Linux Wi-Fi sync

- Owner-reported Android-to-Linux Wi-Fi sync passed on 2027-01-01 after a
  manual firewalld adjustment on the Linux host (TCP 46318; see
  `LOCAL-SYNC.md`). Improved automatic local sync firewall configuration is a
  future roadmap item.

## Android unsupported desktop features

- No torrent client, magnet handling, torrent VPN protection, PrivadoVPN or
  RiseupVPN torrent control (no torrent engine on Android; external-app
  detection/links are helper-only where present).
- No Download Shield local scanning, quarantine or signature updates; Android
  has no supported local scanner API in this release. Rely on Play Protect or
  another security app; see `DOWNLOAD-SHIELD.md`.
- No desktop-style print preview/Save-as-PDF dialog; Android uses the native
  Android print framework.
- No desktop OS keyring/DPAPI vault pepper; Android uses Android Keystore.
- No desktop toolbar canvas rules, desktop-only extended/pinned toolbar, or
  desktop profile/pairing features not already present in the Android UI.
- No desktop VPN helper installation or Linux namespaces.

# RC15 testing

RC15 adds CAPTCHA and Cloudflare verification compatibility on Android:

- `AiSites.verificationHost` and `AiSites.verificationPath` recognize exact HTTPS verification providers (`challenges.cloudflare.com`, Google `/recaptcha/` hosts, `*.hcaptcha.com`) and first-party `/cdn-cgi/challenge-platform/` paths.
- The request interceptor lets those verification requests pass. When a tab actually loads a verification provider, that tab temporarily enables DOM storage and third-party cookie state so the challenge can finish. "Block all cookies" still wins and nothing new is persisted.
- Shield offers a reversible per-site option, "Allow CAPTCHA/Cloudflare verification compatibility on this site" (`verifySite:<host>`).
- Certificate checks, HTTPS-only navigation, mixed-content blocking, ad/tracker filtering, no user-agent spoofing and Google sign-in handoff are unchanged.

The version is 1.0.0-rc15, versionCode 34, label Aevora. The production manifest has no debugging flag and no testing label. The testing manifest is separate (`org.aevora.rc15test`, label `Aevora RC15 Testing`). Android still uses System WebView and keeps the RC14 consent-banner hiding, HTTPS downloads and memory-pressure preview cleanup.

The original production release keystore was located at `~/.local/share/aevora-signing/android-release.p12`. Its certificate SHA-256 `7bb5e99047346d2a436c0bd12b8bc8a798283981a73540bbc20441a7de22035d` matches the signer of the published RC13 Android APK. The keystore password is not stored in the repository; no replacement production key was created. `make.sh` defaults to that keystore path and accepts `AEVORA_KEY` and `AEVORA_KEY_PASS`. Platform 35 and Build Tools 35.0.0 are now staged in the ignored `android-35/` and `android-15/` folders. The production APK compiles and packages correctly; signing waits for the owner's keystore password. See RC15.md and RC15-TEST-REPORT.md.

The startup and session correction is also in Android:

- Saved homepage loads at launch. Invalid, empty or HTTP values fall back to DuckDuckGo. The Home button loads the saved homepage.
- Ads, tracker filters, Safe Browsing, HTTPS-only navigation and certificate checks stay active for the homepage; there is no homepage filter exemption.
- New setting `Restore previous saved-session page at launch instead of the homepage (private tabs are never saved)` (`restoreSession`, off by default). It works only with saved mode (`rememberSites`). Strict/private sessions never write or restore `sessionPage` or `resumePage`.
- Existing RC13 and early RC14 profiles that saved `startup=false` load the saved homepage once after upgrade (`startupHomeRC14` migration), then honor later user changes.

The RC15 testing manifest uses `AndroidManifest-testing.xml`, package `org.aevora.rc15test`, label `Aevora RC15 Testing`, version 1.0.0-rc15-testing/build 34, and needs a separate test certificate. No RC15 testing APK was built on this host because the Android SDK folders `android-35` and `android-15` are not present here. The existing RC14 testing APKs are unchanged and cannot update `org.aevora.browser` installs.

The signed release uses `AndroidManifest.xml` and `sign-android-release.sh` (output `../v130/Aevora-1.0.0-rc15-Android.apk`). The recovered release keystore is `~/.local/share/aevora-signing/android-release.p12`. Run the helper in a local terminal:

~~~sh
bash sign-android-release.sh
~~~

The script prompts for the keystore password without echoing it, builds the APK with `make.sh`, checks that the signer certificate matches the RC13 SHA-256, and checks package `org.aevora.browser`, versionCode 34, versionName `1.0.0-rc15` and label `Aevora`. The recovered key keeps the same package and signing identity as RC13, so compatible production installations can upgrade in place without losing application data. Do not generate a replacement release key. The SDK folders `android-35` and `android-15` are build inputs, not included in the source archive or APK. Device testing of the new Android changes is still needed.

On EndeavourOS/Linux install the SDK inputs with:

~~~sh
curl -LO https://dl.google.com/android/repository/platform-35_r02.zip
curl -LO https://dl.google.com/android/repository/build-tools_r35_linux.zip
unzip -q platform-35_r02.zip -d /tmp/aevora-sdk
unzip -q build-tools_r35_linux.zip -d /tmp/aevora-sdk
mv /tmp/aevora-sdk/android-35 ./android-35
mv /tmp/aevora-sdk/android-15 ./android-15
~~~

Then set `AEVORA_KEY_PASS` without writing it to history, for example:

~~~sh
read -rsp 'Keystore password: ' AEVORA_KEY_PASS; echo
export AEVORA_KEY_PASS
bash make.sh
unset AEVORA_KEY_PASS
~~~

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
