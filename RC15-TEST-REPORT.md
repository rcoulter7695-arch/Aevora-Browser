# Aevora 1.0.0 RC15 — test report

Date: 2026-12-24
Branch: `rc15`

This report separates automated checks, owner manual Linux and Android
acceptance results, and Windows build checks. RC15 is published as a public
GitHub prerelease. Windows manual acceptance testing was waived by the owner
and Windows has not been manually tested.

## Owner manual Linux desktop testing — EndeavourOS

Owner-reported result on 2026-12-24: **14 of 14 acceptance checks passed**.
These tests were completed by the owner on a real EndeavourOS desktop with
default privacy protections enabled. They were not re-run automatically in
this workspace.

Reported as passed:

- CAPTCHA and Cloudflare compatibility: Cloudflare, Google reCAPTCHA and
  hCaptcha passed.
- YouTube advertisement blocking.
- ChatGPT authentication.
- Gmail.
- YouTube login.
- Claude Google sign-in, using the scoped `Reset Claude sign-in` action.
- Bookmarks.
- Passwords.
- Torrent downloads.
- Homepage startup.
- Browser responsiveness.

Caveats recorded by the owner:

- The reCAPTCHA v3 demo reported a quota warning.
- The Turnstile demo used a public testing key, not a production site key.
- Claude Google sign-in passed after using `Reset Claude sign-in`. The
  underlying cause of the missing `__Host-google-start` cookie has not been
  conclusively established. The reset feature is preserved in RC15.

## Claude Google sign-in investigation

The owner reported that Claude Google sign-in failed but did not record
the exact on-screen message or the Sign-in check report.

A live offscreen diagnostic was run with the app's real guard, cookie
policy and "ChatGPT and Claude compatibility" enabled:

1. `https://claude.ai/login` loaded on the real site.
2. hCaptcha scripts, `api.hcaptcha.com` checks and
   `assets-proxy.anthropic.com` loaded. The Aevora guard recorded no
   blocked request during page load.
3. A real mouse click on "Continue with Google" opened a popup to
   `accounts.google.com` OAuth, then the Google sign-in page for Claude
   ("Sign in with Google / to continue to Claude").
4. The OAuth `redirect_uri` is `https://claude.ai/login/popup-google-auth`,
   on the same site. No Aevora guard request was blocked during this step.

Result: Aevora's guard and cookie policy reached the Google sign-in page
for Claude. The failure likely happens after Google returns to Claude,
where Anthropic runs an invisible hCaptcha/attestation check. Anthropic's
network documentation requires `claude.ai`, `claude.com` (used during
sign-in), `sso.claude.com`, `platform.claude.com`, `hcaptcha.com` /
`*.hcaptcha.com` and `challenges.cloudflare.com`. Public reports describe
Claude rejecting embedded browsers with "We couldn't verify your browser"
and `missing_client_attestation` when its invisible hCaptcha token is not
issued.

Aevora-specific gap found and fixed:

- The ChatGPT/Claude compatibility allowlist was missing documented
  `claude.com`, `www.claude.com`, `sso.claude.com` and
  `assets-proxy.anthropic.com`, and the Google `/v3/signin/` path.
- These were added narrowly behind the existing "ChatGPT and Claude
  compatibility" option on desktop and Android, plus matching trusted-site
  hosts for Claude. The option remains off by default. "Block all cookies",
  certificate validation, HTTPS-only navigation and filter lists for
  unrelated requests are unchanged.
- Tests were added in `desktop/test.py`, `trusted_test.py`,
  `AiSitesTest.java` and `LoginTest.java`. All pass.

Not yet determined: whether the owner's failure was caused by the missing
`claude.com` hosts, by the compatibility setting being off, or by
Claude's external embedded-browser/hCaptcha attestation restriction. To
finish the investigation, retest after installing the rebuilt package with
"ChatGPT and Claude compatibility" enabled and record the exact error and
the Sign-in check report. "Couldn't verify your browser" or
`missing_client_attestation` points to Claude's attestation, not an
Aevora block. Do not mark Google sign-in to Claude as passed until the
owner completes it.

## Second Claude Google sign-in investigation (owner retest)

After the first rebuilt RC15 AppImage (SHA-256 `6366485b...`) was installed,
the owner retested with compatibility on. Authentication froze on Google's
"You're signing back in to Claude" page with an indefinite loading bar.
Owner-reported Sign-in check:

- Compatibility: On; Cookies: Site rules; Google page: Yes; Script errors: 0.
- Google page requests blocked since opening: 0.
- Google Accounts: Loaded (twice); AI site: Stopped or replaced.
- Original tab: Loaded; Allowed logging or connectivity requests: 11;
  Page opener: Connected.

Offscreen diagnostics with the app's real guard, cookie policy and Qt
WebEngine (same PyQt6/WebEngine versions as the AppImage) found:

1. "Continue with Google" opens a popup directly to
   `accounts.google.com/o/oauth2/v2/auth` with state `page:<random>` and
   redirect URI `https://claude.ai/login/popup-google-auth`. The opener sets
   the `__Host-google-start` cookie and stores the matching state and PKCE
   verifier in `sessionStorage`; the popup receives the opener's
   `sessionStorage` clone. `window.opener` remains connected.
2. The callback page requires the state mark in `__Host-google-start`.
   With a matching state and cookie, script-initiated and cross-site 302
   callbacks returned HTTP 200 through the `landing_nonce` redirects in
   private, saved and trusted profiles, and the popup opener handshake
   reached `/api/auth/verify_google` (fixture code, not a real Google code).
3. A missing or wrong state/cookie made Claude's callback return HTTP 204.
   Qt reports that as `LoadStoppedStatus` -3 `net::ERR_ABORTED`
   ("Stopped or replaced") and keeps the Google page on screen. The
   resulting steps (`Google Accounts • Loaded`, then
   `AI site • Stopped or replaced`) match the owner's report exactly.
4. The exact trigger in the owner's run was not reproduced: no real Google
   account or interactive desktop is available. Possible causes are a
   rejected or stale state cookie, a trusted-profile host refusal, or
   Google's reauth page not finishing its redirect (similar reports exist
   for other services and browsers).
5. Guard: no Claude callback/filter block. A forced main-frame block is
   reported as "Access denied (-10)", not "Stopped or replaced". On the
   Google page `/generate_204` and `play.google.com/log` were blocked by
   `denies()` but allowed for AI compatibility login windows; analytics and
   logging exceptions are unchanged. Denied third-party cookies during the
   Google page were only avatar and gstatic image/feedback requests.
6. JS injection: `youtube.js` exits on non-YouTube hosts; `consent.js` only
   adds hidden-banner CSS selectors; `fill.js` only runs for password
   filling. No injection changes sign-in logic.
7. User agent was not changed or spoofed (`QtWebEngine` token remains).
   ChatGPT Google authentication works for the owner using the same
   `accounts.google.com` flow, so an embedded-browser restriction is not
   confirmed. No broad domain exceptions were added.

Targeted corrections in this build:

- Trusted Claude profiles now include documented `sso.claude.com` and
  `platform.claude.com` in addition to `claude.ai`, `www.claude.ai`,
  `claude.com`, `www.claude.com` and `accounts.google.com`.
- Trust-policy refusals in sign-in popups are recorded as
  `navigation refused` with host/path instead of a silent
  "Stopped or replaced".
- Sign-in check now adds: `Popup profile` (Private/Saved session/Trusted),
  `Claude cookies allowed|denied`, `Claude sign-in cookie present|missing`
  (boolean from the opener's `document.cookie`, no value), `Trusted hosts`
  for trusted profiles, and a bounded `Trace` with load label, host, known
  fixed sign-in path, result, error code/domain/string (no query, fragment,
  code, state or user info). It warns when the Claude callback stopped
  before loading.
- No change to ad/tracker blocking, CAPTCHA exceptions, certificate
  validation, HTTPS-only navigation, cookie rules, user agent or CAPTCHA
  handling. All 13 previously passed Linux acceptance behaviors are
  covered by the unchanged code paths; the owner still needs to retest on
  the desktop.

Owner retest required: use the new AppImage and record the new Sign-in check
lines. A missing `Claude sign-in cookie` points to stored-cookie rules; a
present cookie with a stopped callback points to state rejection (start a
fresh sign-in); no callback Trace line with Google's own progress bar
pending points to Google's reauth page not redirecting. Do not mark Claude
Google sign-in as passed until the owner completes it.

## Third Claude Google sign-in investigation (owner retest 2)

The owner retested the rebuilt RC15 AppImage with compatibility on. The
Sign-in check reported `Popup profile: Saved session`, `Claude cookies
allowed`, `Trace: accounts.google.com/v3/signin/accountchooser Loaded`,
`accounts.google.com/signin/oauth/id Loaded`, `claude.ai/login/popup-google-auth
Stopped or replaced (-3 InternalErrorDomain net::ERR_ABORTED)` and `Claude
sign-in cookie missing`. The owner also reported that normal browsers show
an Android phone identity verification prompt while Aevora stays on
Google's authorization loading screen.

Read-only profile checks and offscreen live probes:

1. The owner's currently installed `~/Applications/Aegis.AppImage` is RC14
   (SHA-256 `3c76a3e4...`), not the RC15 build. The new diagnostics belong to
   RC15; the next retest must run `../v130/Aevora-1.0.0-rc15-x86_64.AppImage`.
2. In an isolated copy of the owner's saved profile, the real Claude login
   page opened the custom Google popup with `redirect_uri=claude.ai/login/popup-google-auth`.
   The opener wrote `__Host-google-start` before the popup opened. With the
   captured real state and a fixture code, the callback returned HTTP 200
   and the matching mark was removed. The owner's real saved profile has no
   `__Host-google-start` after the failure while Google session cookies and
   normal Claude cookies remain; `restoreSession` is unset and no Claude
   service worker or unusual Claude storage was found.
3. Deleting only `__Host-google-start` in a fresh saved profile and loading
   the callback with the captured state and a fixture code reproduced the
   owner's exact result: HTTP 204, Qt `Stopped or replaced` -3 `ERR_ABORTED`,
   Google page still visible. Matching state plus cookie returned HTTP 200
   and the popup closed. `curl` checks matched: missing/mismatched cookie or
   missing/empty state gives 204; `error=` gives 200; no clearing `Set-Cookie`.
4. QtWebEngine cookie checks: host-only Secure `__Host-google-start` is
   stored and persisted in saved profiles, sent on the cross-site callback,
   and removed only after a valid callback or explicit deletion. Cookie
   filtering allowed Claude and Google sign-in cookies. Private, saved and
   trusted profiles behaved the same when the cookie was present.
5. Google device verification was not blocked by any Aevora rule observed in
   the owner's report (0 blocked Google page requests). The real Google
   account selection and phone verification could not be completed here, so
   the exact Google-side trigger remains unconfirmed. No verification, MFA,
   certificate check, CAPTCHA or browser-identity rule was bypassed.
6. Found and fixed a real Secure-cookie deletion bug: Qt `deleteCookie` needs
   the target cookie's Secure and HttpOnly flags. The old Delete selected
   path and a naive reset would not remove Secure auth cookies.

Root cause of the visible failure: Claude's callback returns HTTP 204 when
its required `__Host-google-start` state mark is absent or not accepted during
the attempt. Aevora's normal create/store/send path works in a fresh profile
and in a copy of the owner's profile, so whether Claude's script did not
write the mark or something removed it before/during Google's step is still
unproven. The owner later confirmed that `Reset Claude sign-in` resolved the
problem; see Owner result below.

Targeted corrections in this build:

- Sign-in check adds `Popup request` flow label,
  `Claude sign-in cookie events added N, removed M` (ten-minute window from
  profile cookie signals, names/flags only, no values) and non-Loaded
  `callback params code,state|error|none` on Claude callback trace lines
  (key names only).
- Added `Reset Claude sign-in` in the Sign-in check window when the opener is
  Claude: removes only Claude cookies for `claude.ai`/`claude.com` and
  subdomains in that profile, clears Claude local/session storage, cache
  storage, IndexedDB and service workers in open Claude tabs, closes the
  stuck popup and reloads `https://claude.ai/login`. It keeps Google and
  other site cookies, bookmarks, saved passwords and settings.
- Fixed Secure/HttpOnly-aware cookie deletion in Privacy & cookies and the
  reset path.
- No change to ad/tracker blocking, CAPTCHA/Cloudflare exceptions, cookie
  policy, certificate validation, HTTPS-only navigation or user agent.

### Owner result — Claude Google sign-in

On 2026-12-24 the owner confirmed that `Reset Claude sign-in` resolved the
Claude Google authentication problem on Linux. All 14 Linux desktop
acceptance checks are now passed. The Claude sign-in reset feature is
preserved in RC15. The underlying cause of the missing
`__Host-google-start` authentication cookie has not been conclusively
established.

## Automated checks that passed

Run on Linux x86-64 with Python 3.14, Qt 6.12.1, PyQt6 6.12.1,
PyQt6-WebEngine 6.140.1 / Qt 6.140.0, adblock 0.6.0, pycryptodomex 3.24.2
and segno 1.6.6.

| Check | Result |
| --- | --- |
| `rc15_test.py` (verification host/path/cookie/guard fixtures) | Pass |
| `desktop/test.py` (desktop fixtures, RC15 version label, verification cookie scope, Claude host scope) | Pass |
| `cookie_test.py` | Pass |
| `trusted_test.py` (Claude trusted set includes `claude.com`, `sso.claude.com`, `platform.claude.com`; popup trust refusal recorded) | Pass |
| `session_test.py` | Pass |
| `popup_test.py` (popup report includes profile, request label, cookie events, cookie rule and cookie presence; no secrets in steps) | Pass |
| `github_test.py` (popup report regression fixture) | Pass |
| `claude_auth_test.py` (offline flow labels, callback key names, start-cookie lifecycle, missing-cookie condition and scoped reset) | Pass |
| `claude_live_test.py` (live offscreen fixture code: missing-cookie 204 reproduction, fresh 200 callback and reset; no Google account selected) | Pass |
| `source_sync_test.py` | Pass |
| `rc14_test.py` on Python 3.12.10 with libtorrent 2.1.3 | Pass |
| `AiSitesTest.java` (JVM, includes Claude and verification host cases) | Pass |
| `LoginTest.java` (JVM, includes Claude sign-in origin/asset cases) | Pass |
| `android_session_test.py` (JVM fixture) | Pass |

### Additional regression suites (final release preparation)

Rerun on 2026-12-24 with the Python 3.14/Qt 6.12 test environment and the
packaged CPython 3.12.10 AppImage runtime. All listed suites passed:

- Desktop fixture suites: `address_test.py`, `compact_test.py`,
  `default_test.py`, `download_test.py`, `features_test.py`, `gmail_test.py`,
  `navigation_test.py`, `password_test.py`, `private_test.py` (isolated
  HOME), `quick_test.py`, `rc8_test.py`, `scroll_windows_test.py`,
  `shield_logo_test.py`, `startup_test.py`, `uninstall_test.py`,
  `vendor_test.py`, `youtube_test.py`, `android_session_test.py`.
- Additional desktop module fixtures: `desktop/bookmark_test.py`,
  `desktop/import_test.py`, `desktop/import_ui_test.py`,
  `desktop/pair_test.py`, `desktop/video_test.py`.
- Transfer and media suites on the packaged Python 3.12.10 runtime with
  libtorrent 2.1.3 / yt-dlp: `recall_test.py`, `resume_test.py`,
  `ssd_test.py`, `torrent_test.py`, `rc14_test.py`, `desktop/player_test.py`.
- `local_test.py` and `sync_test.py` passed with their documented skip
  (private Java fixture jars are not in the repository).
- `desktop/live_test.py` was not run because it performs a live YouTube
  page check, not a local fixture.

### Python 3.12 torrent and player regression

The system Python 3.14 environment does not include the `libtorrent` or
`yt-dlp` packages. The final transfer, player and RC14 checks used the
packaged CPython 3.12.10 runtime extracted from the AppImage:

~~~sh
PYTHONPATH="$PWD/desktop:$PWD/.linux-build/verify/usr/app" \
QT_QPA_PLATFORM=offscreen \
.linux-build/verify/usr/bin/python3.12 rc14_test.py
PYTHONPATH="$PWD/desktop:$PWD/.linux-build/verify/usr/app" \
QT_QPA_PLATFORM=offscreen \
.linux-build/verify/usr/bin/python3.12 desktop/player_test.py
~~~

Result: `RC14 protection, auth scope, backup and torrent options passed`,
the four local torrent transfer suites passed, and
`desktop/player_test.py` passed with local ffmpeg playback, pause and
resume checks.

## Linux AppImage build

`bash build-linux.sh` completed on Linux x86-64 after the third Claude
sign-in investigation (cookie lifecycle diagnostics, callback key trace and
scoped reset). The script verified the pinned CPython 3.12.10 and AppImage
runtime digests, installed the pinned requirements, built the AppImage,
extracted it, verified required files, compared `aegis.py` with
`desktop/aegis.py`, and ran the packaged offscreen self-test
(`--appimage-extract-and-run --self-test`). Result: **pass**.

- File: `../v130/Aevora-1.0.0-rc15-x86_64.AppImage`
- Size: 298,719,736 bytes
- SHA-256: `7caa7916cb2f19eb18fcca19005cb1440e5b132af40c420e43a4793d15359713`
- Earlier RC15 AppImages (`6366485b...`, `ed2d0db3...`) were tested by the
  owner before this fix. The owner later used `Reset Claude sign-in` from
  the rebuilt RC15 build to complete Claude Google sign-in. All 14 Linux
  acceptance checks are now passed.

## Android build and signing status

### SDK dependencies prepared

Downloaded from `dl.google.com` into gitignored folders:

| File / folder | SHA-256 / purpose |
| --- | --- |
| `platform-35_r02.zip` → `android-35/` | `0988cacad01b38a18a47bac14a0695f246bc76c1b06c0eeb8eb0dc825ab0c8e0` |
| `build-tools_r35_linux.zip` → `android-15/` | `bd3a4966912eb8b30ed0d00b0cda6b6543b949d5ffe00bea54c04c81e1561d88` |

On EndeavourOS the build also needs JDK 21, `zip` and `unzip`. These are
documented in `BUILD.md` and `ANDROID.md`. The SDK folders are build inputs
and are not committed or included in the source archive or APK.

### Full compile and packaging check

With SDK 35 and JDK 21, the production manifest compiled and packaged
through `javac`, `d8`, `aapt2`, `zip` and `zipalign`. Result: **pass**
(unsigned `aligned.apk` assembled locally; not a release artifact).

`aapt2 dump badging aligned.apk` reports:

- package `org.aevora.browser`
- versionCode `34`, versionName `1.0.0-rc15`
- minSdkVersion 28, targetSdkVersion 35
- application-label `Aevora` (no testing or preview label)

### Original production signing key located

The original release keystore is:

- `~/.local/share/aevora-signing/android-release.p12`
- `~/.local/share/aevora-signing/android-release.p12.cert`

Verification performed:

- The `.cert` file records SHA-256
  `7bb5e99047346d2a436c0bd12b8bc8a798283981a73540bbc20441a7de22035d`.
- The published `Aevora-1.0.0-rc13-Android.apk` signer has the same
  SHA-256 digest, DN `CN=Randall Coulter, O=Aevora Browser`, RSA 3072 and
  APK Signature Scheme v3.
- Therefore this keystore is the original production signing identity.
  No replacement production key was created.

The keystore password was not found in the repository or searched home
files and was not supplied in this session. The empty password failed. Do not put
the password or keystore in Git or chat.

`make.sh` now defaults to the recovered keystore path and accepts
`AEVORA_KEY` and `AEVORA_KEY_PASS`. Added `sign-android-release.sh` for the
secure local signing step. It reads the password from a local terminal with
hidden input, refuses non-interactive use, calls `make.sh`, verifies that the
signer certificate SHA-256 equals
`7bb5e99047346d2a436c0bd12b8bc8a798283981a73540bbc20441a7de22035d`, and
checks package `org.aevora.browser`, versionCode 34, versionName
`1.0.0-rc15` and label `Aevora`. The password is not written to disk, logs,
history or the repository.

Owner action required: in a local terminal run

~~~sh
bash sign-android-release.sh
~~~

Then test the signed `../v130/Aevora-1.0.0-rc15-Android.apk` on a device.
The interactive password could not be supplied through the non-interactive
workspace terminal, and no replacement signing key was created. Because the
package and certificate match RC13 and versionCode 34 is higher than 33,
compatible production installations can upgrade in place without losing
application data.

### Production-signed APK and owner Android acceptance

The APK `../v130/Aevora-1.0.0-rc15-Android.apk` is signed with the original
production keystore and was not rebuilt or re-signed during final release
preparation.

- Verification: `apksigner verify` reports APK Signature Scheme v3, one
  signer, DN `CN=Randall Coulter, O=Aevora Browser`, RSA 3072, certificate
  SHA-256 `7bb5e99047346d2a436c0bd12b8bc8a798283981a73540bbc20441a7de22035d`.
- Badging: package `org.aevora.browser`, versionCode `34`, versionName
  `1.0.0-rc15`, label `Aevora`.
- Size: 1,151,982 bytes. SHA-256:
  `d1a64c6d8b719d997f7209250212147c64c2aa7d0bac59cc760a69fc372a9c3a`.

Owner-reported result on 2026-12-24: **13 of 13 Android acceptance checks
passed** on a device, including production APK installation, upgrade without
data loss, CAPTCHA compatibility, authentication, background stability and
YouTube ad blocking. These tests were completed by the owner and were not
re-run automatically in this workspace.

## Windows build and checks

- Shared desktop files are synced to `win/` and checked by
  `source_sync_test.py`.
- `setup.nsi` uses `1.0.0.15` / `1.0.0-rc15` and outputs
  `../v130/Aevora-1.0.0-rc15-Windows-x64.exe`.
- Built from the final RC15 source on Linux with NSIS 3.13. The runtime was
  staged outside the repository from the official
  `python-3.12.10-embed-amd64.zip` and pinned `win_amd64` wheels from
  `requirements-linux.txt` (PyQt6 6.12.1, Qt 6.12.0, PyQt6-WebEngine 6.140.1,
  WebEngine-Qt6 6.140.0, adblock 0.6.0, libtorrent 2.1.3, pycryptodomex
  3.24.2, certifi, segno, yt-dlp and yt-dlp-ejs). `python pack.py` regenerated
  `files.nsh` from the complete staging tree, then `makensis setup.nsi`
  produced the installer.
- Automated packaging check under Wine: the Windows runtime imported PyQt6,
  adblock and libtorrent; the installer completed a silent install; installed
  `aegis.py`, `start.py` and `python312._pth` matched the repository source;
  the uninstall registry entry reported `Aevora Browser` / `1.0.0-rc15`;
  shortcuts were created; the installed `python.exe` imported `aegis`; and the
  uninstaller removed the installed files (only `__pycache__` files generated
  by the import smoke test remained).
- Manual Windows acceptance testing (clean install, upgrade from RC14,
  interaction with CAPTCHA/auth/downloads, interactive uninstall and
  default-browser registration) was waived by the owner. Windows has not been
  manually tested. Rebuild instructions are kept in
  [WINDOWS-RC15.md](WINDOWS-RC15.md).

## Build artifacts

| File | Status | Size (bytes) | SHA-256 |
| --- | --- | --- | --- |
| `Aevora-1.0.0-rc15-Windows-x64.exe` | Built from final source; automated silent install/version/import checks passed under Wine; not manually tested | 240,152,428 | `4671d5c50bd53156960a036f8d459410dc2516c901da773b8014f51b8f8597a2` |
| `Aevora-1.0.0-rc15-x86_64.AppImage` | Packaged offscreen self-test passed; owner Linux acceptance 14/14 | 298,719,736 | `7caa7916cb2f19eb18fcca19005cb1440e5b132af40c420e43a4793d15359713` |
| `Aevora-1.0.0-rc15-Android.apk` | Signed with original production certificate; owner Android acceptance 13/13 | 1,151,982 | `d1a64c6d8b719d997f7209250212147c64c2aa7d0bac59cc760a69fc372a9c3a` |
| `Aevora-1.0.0-rc15-Source.zip` | Final source tree with final documentation; matches included `SHA256SUMS` | See `../v130/SHA256SUMS` | See `../v130/SHA256SUMS` |
| `SHA256SUMS` | Checksums of the four release files above | See `../v130/SHA256SUMS` | See GitHub prerelease page |

Final artifact checksums are in `../v130/SHA256SUMS`. Source-tree
checksums are in the repository `SHA256SUMS`.

## Release status

- Owner approved publication and waived manual Windows acceptance testing.
- Commit, merge to `main`, push, tag `v1.0.0-rc15` and public GitHub
  prerelease publication are complete. All five assets are attached to
  `https://github.com/rcoulter7695-arch/Aevora-Browser/releases/tag/v1.0.0-rc15`.
- No signing keys, passwords, authentication tokens or private browser data
  are included in the release assets.

## Appendix — commands used

~~~sh
python3 sync_sources.py
python3 source_sync_test.py
PYTHONPATH=desktop QT_QPA_PLATFORM=offscreen python rc15_test.py
PYTHONPATH=desktop QT_QPA_PLATFORM=offscreen python desktop/test.py
PYTHONPATH=desktop QT_QPA_PLATFORM=offscreen python cookie_test.py
PYTHONPATH=desktop QT_QPA_PLATFORM=offscreen python trusted_test.py
PYTHONPATH=desktop QT_QPA_PLATFORM=offscreen python session_test.py
PYTHONPATH=desktop QT_QPA_PLATFORM=offscreen python popup_test.py
PYTHONPATH=desktop QT_QPA_PLATFORM=offscreen python claude_auth_test.py
PYTHONPATH=desktop QT_QPA_PLATFORM=offscreen python claude_live_test.py
PYTHONPATH=desktop:/tmp/aevora-rc15-extract/squashfs-root/usr/app \
  QT_QPA_PLATFORM=offscreen \
  /tmp/aevora-rc15-extract/squashfs-root/usr/bin/python3.12 rc14_test.py
javac -d /tmp/javatest AiSites.java AiSitesTest.java LoginTest.java
java -ea -cp /tmp/javatest org.aegis.preview.AiSitesTest
java -ea -cp /tmp/javatest org.aegis.preview.LoginTest
python3 android_session_test.py
bash build-linux.sh
apksigner verify --verbose --print-certs Aevora-1.0.0-rc13-Android.apk
java com.sun.tools.javac.Main -source 8 -target 8 \
  -bootclasspath android-35/android.jar:android-15/core-lambda-stubs.jar \
  -d classes130 Trusted.java BrowserUI.java Tracker.java Quick.java \
  Release.java Main.java AiSites.java PasswordData.java Passwords.java \
  VideoLink.java Shelf.java Bookmarks.java Vault.java Local.java Scan.java \
  -cp zxing.jar
d8 --min-api 28 --lib android-35/android.jar --output dex130 \
  classes130/org/aegis/preview/*.class zxing.jar
aapt2 compile --dir res -o icons.zip
aapt2 link icons.zip -o raw.apk -I android-35/android.jar \
  --manifest AndroidManifest.xml -A assets
zip -qj raw.apk dex130/classes.dex
zipalign -f 4 raw.apk aligned.apk
aapt2 dump badging aligned.apk
apksigner verify --verbose --print-certs ../v130/Aevora-1.0.0-rc15-Android.apk
aapt2 dump badging ../v130/Aevora-1.0.0-rc15-Android.apk
python3 pack.py
makensis setup.nsi
sha256sum -c ../v130/SHA256SUMS
~~~
