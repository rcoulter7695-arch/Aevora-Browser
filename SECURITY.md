# RC15 verification compatibility exception

Aevora allows CAPTCHA and Cloudflare verification helpers on plain HTTPS first parties. The desktop cookie exception covers only third-party cookies for exact provider origins on port 443 without user info: `challenges.cloudflare.com`, Google `/recaptcha/` paths on `google.com`, `recaptcha.net`, `gstatic.com`, and `hcaptcha.com`/`*.hcaptcha.com`. The request guard lets only those verification endpoints and first-party `/cdn-cgi/challenge-platform/` paths pass. "Block all cookies" and per-site deny rules still take priority. No certificate validation, HTTP blocking, user-agent check or challenge result is altered. Android applies the same host/path checks and temporarily enables DOM storage and third-party cookie state for a tab only after it loads a verification provider. The optional per-site desktop setting `verifySites` also enables canvas readback for that exact HTTPS host, which can increase fingerprinting exposure in that tab. The setting is reversible and stored locally. When the existing "ChatGPT and Claude compatibility" option is enabled, its narrow allowlist also includes Claude sign-in hosts (`claude.com`, `www.claude.com`, `sso.claude.com`, `platform.claude.com`, `assets-proxy.anthropic.com`) and Google `/v3/signin/` paths. That option remains off by default, and "Block all cookies" still wins.

# RC8 notification mode

A launch check can send your IP and the repository name to GitHub even in private mode. Turn off checks in Settings on desktop or About → Updates on Android. Only the optional signed channel uses the signature verification described below.

# RC7 preview exception

While an HTTPS mail.google.com page on port 443 under /mail/ shows projector=1 in the fragment query, the page and embedded frames can read canvas pixels. This can increase fingerprinting exposure in that tab. The URL determines the exception, not an inspection of the attachment. Leaving that preview restores the usual page policy.

# Desktop RC5 compatibility exception

Aevora allows canvas readback in pages for https://vendorsuite.drhorton.com on port 443 and their generated document popups. This page-level setting can also benefit embedded scripts and frames, increasing fingerprinting exposure there. It does not change the global profile default.

# Security review • RC2

This is a focused source review and test report. Aevora has not had an independent audit. Keep an established updated browser for sensitive accounts during testing.

## Reporting

Use private vulnerability reporting on GitHub if enabled. Otherwise ask the maintainer for a private contact without disclosing exploit details. Include the version, platform, impact and minimal reproduction with dummy data. Never send cookies, keys, passwords, full OAuth URLs or personal profiles.

## Findings

- Desktop launch paths refuse root and common sandbox-disabling options. Normal top-level navigation restricts schemes. Android disables WebView file and content access, cleartext and mixed content. These checks do not establish complete sandbox or browser security.
- The Android manifest disables automatic backups. Removing the application may erase local data. The desktop password test used a simulated keyring. Verify native secure storage and password import with dummy credentials before enabling it for real accounts.
- Release checks use an embedded public key and bounded downloads. Invalid package bytes did not replace an existing file in the desktop test. Signed update metadata does not apply to optional filter downloads. RC2 has no configured release origin.
- The update client trusts one key and the local clock. A compromised key, stale signed metadata within the validity window, or changes to a downloaded file after verification remain risks. Manual installation is required. Windows lacks Authenticode signing.
- A downloaded update can include a large file. Check available disk space. Android limits APK downloads to 16 MiB and buffers them in memory. Desktop downloads are capped at 600 MiB. Test interrupted downloads and Android memory pressure.
- Keep system WebView current. Desktop uses packaged Qt WebEngine and needs new builds for engine fixes. Before promotion, check all shipped binaries against current vendor advisories, review dependency provenance, sync, torrent handling, secret storage and cross-origin navigation, and verify production signing custody.
