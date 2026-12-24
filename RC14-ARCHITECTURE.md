# RC14 — Browser engine architecture comparison

Date: 2026-12-23
Status: Investigation only. No migration is approved or started.

## Purpose

Aevora uses Qt WebEngine (PyQt6). Qt WebEngine is an embedded Chromium
engine. Google blocks sign-in from embedded browsers by policy and by
user-agent checks. This note compares the long-term options for a
general-purpose privacy browser that must support normal website sign-in,
including Google accounts.

Hard rules for RC14:

- Do not spoof the user agent.
- Do not disable security protections.
- Do not bypass Google's embedded-browser restrictions.
- Do not present an Aevora OAuth client ID as a fix for third-party
  website sign-in.
- Do not start a migration without Randall's approval.

## Measured starting point

| Item | RC14 value |
| --- | --- |
| Desktop engine | Qt WebEngine from PyQt6 6.12.1, Chromium 140 (`6.140.1`) |
| Android engine | Android system WebView inside a Java shell |
| Desktop UI and logic | Python 3.12, about 2,500 lines across `desktop/` |
| Ad blocking | Python `adblock` library on network requests (EasyList + EasyPrivacy), no element hiding |
| Extensions | None |
| Updates | `update.py` refreshes filter lists; `release_check.py` checks a signed release feed |

## Google authentication and third-party OAuth

| Option | Google account sign-in | "Sign in with Google" on other sites | Third-party OAuth |
| --- | --- | --- | --- |
| A. Keep Qt WebEngine | Still limited. Google's OAuth policy forbids embedded user-agents. Qt WebEngine sends a `QtWebEngine/x` user-agent token. Cookie and popup fixes in RC14 help but cannot guarantee sign-in. A real fix without spoofing is an external-browser or device-code flow for Aevora's own login. | Blocked when Google checks the embedded engine. An Aevora client ID does not help, because the site, not Aevora, owns that OAuth client. | Same limit. Sites that use popup OAuth with Google are checked by Google in the embedded engine. A supported option is a policy that opens sign-in in the system browser (not possible for generic in-page popups with Qt WebEngine alone). |
| B. Full Chromium browser foundation | A real browser layer has its own browser user-agent and is accepted by Google like Chrome, Edge or Brave. No spoofing is needed. | Works, because the site's normal OAuth popup runs in a real browser. | Works for the same reason. Sites that require Chrome Web Store extensions or modern WebAuthn also work. |
| C. Other maintained architecture (Gecko/Firefox fork, WebKitGTK, WebView2) | A Firefox-based browser is accepted by Google. Gecko has no supported desktop embedding API, so this means maintaining a Firefox fork. WebKitGTK is Linux-only and WebView2 is Windows-only; both are embedded engines with the same policy risk. | Works only in the Firefox-fork option. | Same. |

An Aevora-owned OAuth client ID plus the device-code flow is a correct,
policy-compliant way for users to sign in to Aevora's own optional account
(for example sync). It does not fix sign-in buttons on arbitrary websites.

## Full comparison

| Criterion | A. Qt WebEngine (now) | B. Chromium browser foundation | C. Gecko/Firefox fork |
| --- | --- | --- | --- |
| Google sign-in | Embedded-engine limits remain | Supported as a normal browser | Supported as a normal browser |
| Third-party OAuth | Limited by Google's embedded-engine checks | Supported | Supported |
| Website compatibility | Good for common sites. Gaps: no Chrome extensions, no Widevine DRM in standard PyQt6 wheels, limited WebAuthn/passkey support, some streaming and enterprise sites reject it. | Highest. Same engine as Chrome, so sites test against it. | Very high, with rare Chrome-only sites failing. |
| Extension support | None. Qt has no `chrome.*` extension API. | Full Chromium extension support (Manifest V3). | Full Firefox add-on support. |
| Ad blocking | Network-level request blocking and injected scripts. No cosmetic filtering, so YouTube ad blocking is best-effort and breaks when YouTube changes. | Network and cosmetic filtering. Can support content blockers and extensions. | Network and cosmetic filtering with mature uBlock Origin support. |
| Security patch maintenance | Tied to Qt releases. Chromium version lags stable Chromium by weeks to months. Aevora cannot patch Chromium itself. | Aevora owns security patching and must rebase every 4 weeks for each supported platform. High effort, but control is total. | Aevora owns security patching or depends on a downstream browser project's releases. |
| Windows support | Yes, current installer | Yes, but needs MSVC, depot_tools, code signing and an update pipeline | Yes, but a fork must be built and signed |
| Linux support | Yes, AppImage | Yes, large build infrastructure | Yes |
| Android support | Separate Java shell with Android WebView. Not Qt WebEngine. Google sign-in in WebView is also restricted. | A real Chromium build for Android (e.g. a Chromium browser project) gives a normal browser. | GeckoView is the maintained Android path (Firefox for Android). |
| Migration of existing Aevora features | None needed | Very high. Tab UI, bookmarks, passwords vault, sync, pairs, torrent panel, YouTube filter, settings and packaging are Python/Qt. Most would be rewritten in C++/TypeScript or kept as a Python side process over IPC. | Very high, with less reusable code than Chromium because the extension model and UI toolkit differ. |
| Development and maintenance complexity | Low to medium. Small Python codebase, fast builds, one maintainer can ship. | Very high. C++ codebase, multi-hour builds per platform, Chromium security rebases, signing on three platforms. Needs a team or funding. | Very high. Similar C++ build and rebase burden. |
| Update and signing | Existing signed feed check; Windows installer and AppImage packaging already exist | Needs a signed auto-update service per platform; the current feed check is not enough for a Chromium fork | Same |

### Notes on option B sub-choices

- **Fork Chromium's browser layer** (or join an existing open-source
  Chromium browser project) is the only B variant that removes the
  embedded-engine restriction, because the result is a normal browser.
- **CEF (Chromium Embedded Framework) in a custom shell** is still an
  embedded engine. It repeats the same Google policy problem and adds
  a large C++ dependency to a Python product. Not recommended as a fix.
- **Electron** is also an embedded Chromium shell. It does not solve
  Google sign-in without user-agent spoofing, which is out of scope.

## Recommendation

1. Keep Qt WebEngine for RC14 and the near term. Document the sign-in
   limit in `RC14-AUTH.md` and the release notes. Do not promise Google
   sign-in on arbitrary websites.
2. For Aevora's own optional account/sync, use the system browser and
   authorization-code with PKCE or device-code flow when the external
   OAuth work is approved. This is policy-compliant and needs its own
   client ID. It is not a fix for website sign-in buttons.
3. If Google sign-in on normal websites is a hard requirement for the
   1.0 release, Randall must choose a direction before any migration
   work starts. The realistic path is a long-term move to a maintained
   Chromium browser foundation (option B1) or a Firefox fork (option C).
   Both are major rewrites, not an RC change.
4. On Android, keep the system WebView shell, and continue to hand
   Google sign-in to the default browser or Chrome Custom Tabs. Do not
   spoof the WebView user agent.

## Decision needed from Randall

- Is Google sign-in on third-party websites a release blocker for 1.0?
- If yes, approve a design spike for option B1 and a staffing/build
  budget, or accept the current limit and keep Qt WebEngine.
- Approve or defer the external-browser OAuth flow for Aevora's own
  account.
