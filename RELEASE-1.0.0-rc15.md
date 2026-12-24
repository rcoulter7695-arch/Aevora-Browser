# Aevora Browser 1.0.0 RC15

RC15 is a privacy-focused maintenance release. It keeps the existing profiles,
bookmarks, saved passwords, settings and site data. It does not weaken
certificate checks, HTTPS-only navigation, tracker blocking or ad blocking.

## Highlights

### CAPTCHA and Cloudflare compatibility

- Desktop and Android now allow narrowly scoped third-party cookies for known
  verification providers: Cloudflare Turnstile (`challenges.cloudflare.com`),
  Google reCAPTCHA (`google.com`, `recaptcha.net`, `gstatic.com` under
  `/recaptcha/`) and hCaptcha (`hcaptcha.com`, `*.hcaptcha.com`).
- The request guard lets only those verification endpoints and first-party
  `/cdn-cgi/challenge-platform/` paths pass. Other ads and trackers stay
  blocked.
- Desktop Shield and Settings add a reversible per-site option:
  "Allow CAPTCHA/Cloudflare verification helpers on this site". It enables
  canvas readback for that exact HTTPS host and is included in encrypted
  settings backups.
- Android Shield adds a reversible `verifySite:<host>` option. A tab enables
  DOM storage and third-party cookie state only after it loads a verification
  provider. "Block all cookies" still wins, and nothing new is persisted.
- No user-agent was changed or spoofed. No challenge result, CAPTCHA,
  certificate check or verification step is bypassed.

### Authentication improvements

- The existing "ChatGPT and Claude compatibility" option now includes the
  documented Claude sign-in hosts (`claude.com`, `www.claude.com`,
  `sso.claude.com`, `platform.claude.com`, `assets-proxy.anthropic.com`) and
  Google `/v3/signin/` paths. The option remains off by default.
- Trusted Claude profiles now include the documented Claude sign-in hosts and
  `accounts.google.com`. Trust-policy refusals are reported instead of silent
  failures.
- Sign-in check adds more diagnostics: popup profile, effective Claude cookie
  rule, `__Host-google-start` cookie presence (not its value), cookie
  added/removed counts, popup request label, a bounded load trace with host
  and known sign-in path, and callback key names only (no query values, codes
  or tokens).

### Claude sign-in reset and cookie deletion fix

- Added `Reset Claude sign-in` in the Sign-in check window when the opener is
  a Claude page. It clears only Claude cookies for `claude.ai`, `claude.com`
  and their subdomains, plus Claude site storage, caches, IndexedDB and
  service workers in open Claude tabs. It closes the stuck popup and reloads
  `https://claude.ai/login`.
- The reset keeps Google and other site cookies, bookmarks, saved passwords
  and settings.
- Fixed Secure and HttpOnly-aware cookie deletion in Privacy & cookies and
  the reset path. Secure authentication cookies can now be deleted reliably.
- The owner confirmed on Linux that `Reset Claude sign-in` resolved Claude
  Google authentication. The underlying cause of the missing authentication
  cookie was not conclusively established. The scoped reset is a workaround,
  not a weakening of cookie or privacy rules.

### Other fixes and preparation

- Version metadata is `1.0.0-rc15`, desktop build 34 and Android versionCode
  34. The Android application label is `Aevora` with no testing or preview
  label.
- The production Android APK is signed with the original RC13 production
  certificate (SHA-256
  `7bb5e99047346d2a436c0bd12b8bc8a798283981a73540bbc20441a7de22035d`).
  It keeps package `org.aevora.browser`, so compatible production
  installations can upgrade in place without losing application data.
- Windows shared sources are synchronized with the desktop source. The
  Windows x64 NSIS installer was built from the final source with the
  embeddable Python 3.12.10 runtime and pinned Windows wheels staged for
  this release. It passed automated packaging checks and was not manually
  tested on Windows.

## Verification

- Owner manual Linux desktop testing on EndeavourOS passed all 14 acceptance
  checks: CAPTCHA and Cloudflare compatibility, YouTube ad blocking, ChatGPT
  authentication, Gmail, YouTube login, Claude Google sign-in (using the
  scoped reset), bookmarks, passwords, torrent downloads, homepage startup
  and browser responsiveness.
- Owner Android acceptance on the production-signed APK passed all 13 checks,
  including installation, upgrade without data loss, CAPTCHA compatibility,
  authentication, background stability and YouTube ad blocking.
- Automated desktop fixture, Claude sign-in, cookie, trusted-profile,
  session, popup, stream and transfer regression tests passed. Android JVM
  fixture tests passed.
- Windows x64 installer: automated silent install, version, source and import
  checks passed with the staged runtime. Manual Windows acceptance testing
  was waived by the owner, so Windows has not been manually tested.
- See `RC15-TEST-REPORT.md` for exact commands, limits and results.

## Release status and limits

- RC15 is published as a public GitHub prerelease.
- Windows Setup is unsigned and has not been manually tested on Windows.
- The reCAPTCHA v3 demo showed a quota warning and the Turnstile demo used a
  public testing key.
- Claude Google sign-in on Linux passed with the scoped `Reset Claude sign-in`
  action. The underlying cause of the missing cookie was not conclusively
  established.
- Verify every downloaded file against `SHA256SUMS` on the release page. A
  matching checksum detects corruption; verify the publisher separately.
