# RC14 — Google sign-in compatibility: security audit and engine limits

Date: 2026-12-23

## Scope

This note reviews the RC14 desktop sign-in changes:

1. `auth_cookie()` in `aegis.py` — allows selected third-party cookies.
2. `open_link()` — allows a Google Accounts popup without a user gesture.
3. The limits of Qt WebEngine for Google authentication.

## 1. Cookie exception audit

`auth_cookie()` allows third-party cookies only when all of these are true:

- The cookie request is HTTPS on port 443 with no user info.
- The first-party page is HTTPS on port 443 with no user info.
- The origin is `accounts.google.com` with a path that starts with `/gsi/`,
  `/o/oauth2/`, `/signin/` or `/v3/signin/`, but not `/gsi/log`.
- Or the origin is exactly `accounts.youtube.com`.

Risks checked:

| Risk | Result |
| --- | --- |
| Analytics or logging cookies | Blocked: `/gsi/log`, Google Analytics and all other hosts stay blocked. |
| Look-alike domains | Blocked: exact host match only (`accounts.google.com.example.org` fails). |
| Plain HTTP or odd ports | Blocked: scheme, port and user-info are checked. |
| Insecure first-party page | Blocked in RC14: the first party must now be plain HTTPS too. |
| "Block all cookies" rule | Checked first in `policy()`, so it still overrides this exception. |
| Per-site "Block all cookies" | Checked before the exception, so it still wins. |
| Saved-site profiles | Use `trust_policy()`, not `auth_cookie()`. They are unchanged. |
| Extension or injected script access | No extension support exists. Page scripts cannot set cookies for `accounts.google.com`. |

The exception only lets Google set or read its own cookies during sign-in
paths. It does not let one site read another site's cookies. Cookie contents
stay controlled by the SameSite, Secure and HttpOnly attributes that Google
sets.

## 2. Popup permission audit

`open_link()` opens a popup without a user gesture only when:

- The popup URL is exactly `accounts.google.com` over HTTPS on port 443
  without user info (`google_identity()`).
- The opener page is HTTPS on port 443 without user info.
- The popup still goes through the normal HTTPS navigation checks.

Other popups still need a user gesture. A malicious page can ask for this
popup, but the window shows the real Google Accounts origin, not third-party
content. This is a small phishing surface (a fake "sign in" prompt could open
a real Google page); it does not grant extra cookie or network access.
`window.opener` messaging is limited by the browser to the real Google
origin.

## 3. Qt WebEngine limits (investigated)

Sources reviewed:

- Google Account Help: "Sign in with a supported browser" says Google may
  stop sign-ins from browsers embedded in another application.
- Google OAuth 2.0 policy: a developer must not send Google OAuth
  authorization requests to an embedded user-agent under the developer's
  control.
- Qt documentation and public Qt WebEngine bug reports (KDE, qutebrowser)
  show that Google rejects Qt WebEngine's default user agent with "This
  browser or app may not be secure".

Public workarounds remove the `QtWebEngine/x.y.z` token or send a Firefox user
agent on `accounts.google.com`. RC14 does not use these:

- They are user-agent spoofing.
- They work around a Google security control instead of meeting its policy.
- Google OAuth policy still forbids embedded user-agents for OAuth.

Conclusion: cookie and popup fixes are correct and safe, but they cannot
guarantee Google sign-in in an embedded engine. A guaranteed flow needs a
supported external-browser OAuth or device-code flow. That needs its own
registered OAuth client ID and a callback design. It cannot be done generically
for "Sign in with Google" buttons on arbitrary websites. RC14 documents this
as an architectural limit. Real Google, Gmail, YouTube, ChatGPT and Claude
sign-in remain untested until Randall tests them on a built release.

## 4. Changes made

- `auth_cookie()` now also requires an HTTPS first party on port 443 with no
  user info.
- The non-gesture Google popup path now also requires the opener to be plain
  HTTPS on port 443 with no user info.
- Tests in `desktop/test.py` and `rc14_test.py` cover the new negative cases.
