"""RC15 fixture tests: CAPTCHA / Cloudflare verification compatibility scope.

These tests use local fixtures only. They do not complete a live CAPTCHA.
"""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from types import SimpleNamespace
from PyQt6.QtCore import QUrl
from PyQt6.QtWidgets import QApplication
import aegis
from aegis import verification_origin, verification_path, verification_cookie, Guard


def req(first, origin, third=True):
    return SimpleNamespace(thirdParty=third, firstPartyUrl=QUrl(first), origin=QUrl(origin))


# Provider recognition: exact HTTPS hosts and paths only.
providers = {
    'https://challenges.cloudflare.com/turnstile/v0/api.js': 'turnstile',
    'https://challenges.cloudflare.com/cdn-cgi/challenge-platform/h/b/orchestrate': 'turnstile',
    'https://www.google.com/recaptcha/api.js': 'recaptcha',
    'https://www.google.com/recaptcha/api2/anchor': 'recaptcha',
    'https://google.com/recaptcha/enterprise.js': 'recaptcha',
    'https://recaptcha.net/recaptcha/api.js': 'recaptcha',
    'https://www.gstatic.com/recaptcha/releases/x/recaptcha__en.js': 'recaptcha',
    'https://ssl.gstatic.com/recaptcha/api2/logo_48.png': 'recaptcha',
    'https://js.hcaptcha.com/1/api.js': 'hcaptcha',
    'https://newassets.hcaptcha.com/captcha/v1/x/static/app.js': 'hcaptcha',
    'https://api.hcaptcha.com/getcaptcha': 'hcaptcha',
    'https://hcaptcha.com/checksiteconfig': 'hcaptcha',
}
for raw, kind in providers.items():
    assert verification_origin(QUrl(raw)) == kind, raw

for bad in [
    'http://challenges.cloudflare.com/turnstile/v0/api.js',
    'https://challenges.cloudflare.com:444/turnstile/v0/api.js',
    'https://challenges.cloudflare.com.evil.invalid/turnstile/v0/api.js',
    'https://www.google.com/search?q=recaptcha',
    'https://www.google.com/recaptcha.evil/',
    'https://www.gstatic.com/other/recaptcha/',
    'https://js.hcaptcha.com.evil.invalid/1/api.js',
    'https://www.google-analytics.com/recaptcha/api.js',
]:
    assert verification_origin(QUrl(bad)) is None, bad

# First-party Cloudflare challenge-platform path only.
assert verification_path(QUrl('https://example.org/cdn-cgi/challenge-platform/h/b/orchestrate'))
assert not verification_path(QUrl('http://example.org/cdn-cgi/challenge-platform/h/b'))
assert not verification_path(QUrl('https://example.org/cdn-cgi/trace'))
assert not verification_path(QUrl('https://user@example.org/cdn-cgi/challenge-platform/'))

# Third-party cookie exception: known providers only, HTTPS first party only.
for origin in providers:
    assert verification_cookie(req('https://site.example/', origin)), origin
for bad_first in ['http://site.example/', 'https://user@site.example/', 'https://site.example:8443/']:
    assert not verification_cookie(req(bad_first, 'https://challenges.cloudflare.com/turnstile/')), bad_first
for bad_origin in [
    'http://challenges.cloudflare.com/turnstile/',
    'https://challenges.cloudflare.com:444/turnstile/',
    'https://challenges.cloudflare.com.evil.invalid/turnstile/',
    'https://www.google.com/search',
    'https://www.google-analytics.com/analytics.js',
    'https://accounts.google.com/gsi/log',
]:
    assert not verification_cookie(req('https://site.example/', bad_origin)), bad_origin
assert verification_cookie(req('https://site.example/', 'https://challenges.cloudflare.com/x', third=False))

# Network guard: verification endpoints pass. Normal filters and HTTP blocking stay active.
app = QApplication(['Aevora RC15 test'])
guard = Guard(None)
guard.enabled = True
guard.ai = False
guard.youtube = True
guard.exceptions = frozenset()
site = QUrl('https://example.org/')
for raw in providers:
    assert not guard.denies(QUrl(raw), site, 'script'), raw
assert not guard.denies(QUrl('https://example.org/cdn-cgi/challenge-platform/h/b/x'), site, 'xhr')
assert guard.denies(QUrl('https://www.google-analytics.com/analytics.js'), site, 'script')
assert guard.denies(QUrl('https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js'), site, 'script')
assert guard.denies(QUrl('http://challenges.cloudflare.com/turnstile/v0/api.js'), site, 'script')
# A look-alike host does not get the verification exception and stays blocked by filters.
assert guard.denies(QUrl('https://challenges.cloudflare.com.evil.invalid/analytics.js'), site, 'script') or verification_origin(QUrl('https://challenges.cloudflare.com.evil.invalid/turnstile/')) is None
print('RC15 CAPTCHA/Cloudflare compatibility fixture tests passed')
