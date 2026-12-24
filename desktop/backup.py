# Copyright 2026 Randall Coulter, GPL-3.0
"""Encrypted local backup for bookmarks and browser settings.

The backup holds bookmarks and selected preference keys only. It never
includes passwords, cookies, sync keys, device-unlock data or torrent paths.
The file is AES-256-GCM encrypted with a passphrase-derived key.
"""
import json, os
from urllib.parse import urlsplit

MAGIC = b'AEVORA-BACKUP-1\n'
PREF_KEYS = (
    'home', 'zoom', 'startupWindow', 'theme', 'startup', 'newtab', 'ads',
    'ytfilter', 'js', 'images', 'loginPrompts', 'suggest', 'sleepTabs',
    'memSaver', 'consentHide', 'clean', 'rtc', 'noGL', 'refreshFilters',
    'aiCompat', 'ytlogin', 'protection', 'privacy', 'rule', 'remember',
    'cookieSites', 'verifySites',
)


def _https(url):
    try:
        parts = urlsplit(url)
        return (parts.scheme == 'https' and bool(parts.hostname)
                and parts.username is None)
    except ValueError:
        return False


def export_data(prefs):
    """Collect bookmarks and the allowed settings into a plain dict."""
    marks = {}
    try:
        raw = json.loads(prefs.value('marks', '{}'))
    except (TypeError, ValueError):
        raw = {}
    if isinstance(raw, dict):
        for url, title in raw.items():
            if _https(url) and isinstance(title, str):
                marks[url] = title
    settings = {}
    for key in PREF_KEYS:
        if prefs.contains(key):
            value = prefs.value(key)
            if isinstance(value, (str, bool, int, float)):
                settings[key] = value
    return {'format': 1, 'bookmarks': marks, 'settings': settings}


def encrypt_backup(data, password):
    if len(password) < 12:
        raise ValueError('Use at least 12 characters for the backup passphrase.')
    from passwords import derive, seal
    salt = os.urandom(16)
    return MAGIC + seal(derive(password, salt), salt, data)


def decrypt_backup(raw, password):
    if not raw.startswith(MAGIC):
        raise ValueError('Not an Aevora backup file.')
    from passwords import derive, decode_key
    blob = raw[len(MAGIC):]
    if len(blob) < 46:
        raise ValueError('Backup file is too short.')
    _, data = decode_key(derive(password, blob[:16]), blob)
    if not isinstance(data, dict):
        raise ValueError('Backup content is not valid.')
    return data


def restore(prefs, data):
    """Merge backup bookmarks and settings without deleting current data."""
    if not isinstance(data, dict):
        raise ValueError('Backup content is not valid.')
    from PyQt6.QtCore import QSettings
    current = {}
    try:
        loaded = json.loads(prefs.value('marks', '{}'))
        if isinstance(loaded, dict):
            current = loaded
    except (TypeError, ValueError):
        pass
    restored = 0
    marks = data.get('bookmarks')
    if isinstance(marks, dict):
        for url, title in marks.items():
            if isinstance(url, str) and isinstance(title, str) and _https(url):
                if url not in current:
                    current[url] = title
                    restored += 1
    if restored:
        prefs.setValue('marks', json.dumps(current))
    settings = data.get('settings')
    keys = 0
    if isinstance(settings, dict):
        for key, value in settings.items():
            if key not in PREF_KEYS or not isinstance(value, (str, bool, int, float)):
                continue
            if isinstance(value, str):
                from PyQt6.QtCore import QUrl
                if key == 'home' and not (value.startswith('https://') and QUrl(value).isValid()):
                    continue
            prefs.setValue(key, value)
            keys += 1
    prefs.sync()
    return restored, keys
