"""RC14 fixture tests: protection presets, auth scope, torrent options."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from types import SimpleNamespace
from PyQt6.QtCore import QUrl
from PyQt6.QtWidgets import QApplication
import aegis
from aegis import PROTECTION_PRESETS, auth_cookie, google_identity
from transfers import make_session, interface_choices

assert set(PROTECTION_PRESETS) == {'Balanced', 'Strict', 'Maximum'}
assert PROTECTION_PRESETS['Balanced']['js'] is True
assert PROTECTION_PRESETS['Strict']['noGL'] is True
assert PROTECTION_PRESETS['Strict']['js'] is True
assert PROTECTION_PRESETS['Maximum']['js'] is False
assert PROTECTION_PRESETS['Maximum']['aiCompat'] is False
assert PROTECTION_PRESETS['Maximum']['loginPrompts'] is False
for name, values in PROTECTION_PRESETS.items():
    assert values['ads'] and values['ytfilter'] and values['clean'] and values['rtc'], name
    assert values['aiCompat'] is False and values['ytlogin'] is False

# Auth cookie exception: exact Google HTTPS origins, HTTPS first party only.
def req(first, origin, third=True):
    return SimpleNamespace(thirdParty=third, firstPartyUrl=QUrl(first), origin=QUrl(origin))
gsi = 'https://accounts.google.com/gsi/transform'
assert auth_cookie(req('https://site.example/', gsi))
assert auth_cookie(req('https://site.example/', 'https://accounts.google.com/o/oauth2/auth'))
assert auth_cookie(req('https://site.example/', 'https://accounts.google.com/v3/signin/identifier'))
assert auth_cookie(req('https://www.youtube.com/', 'https://accounts.youtube.com/accounts/SetSID'))
for bad_first in ['http://site.example/', 'https://user@site.example/', 'https://site.example:8443/']:
    assert not auth_cookie(req(bad_first, gsi)), bad_first
for bad_origin in ['http://accounts.google.com/gsi/transform',
                   'https://accounts.google.com/gsi/log',
                   'https://accounts.google.com:444/gsi/transform',
                   'https://accounts.google.com.example.org/gsi/transform',
                   'https://www.google-analytics.com/gsi/transform',
                   'https://accounts.youtube.com.example.org/']:
    assert not auth_cookie(req('https://site.example/', bad_origin)), bad_origin
assert auth_cookie(req('https://site.example/', gsi, third=False))
assert google_identity(QUrl('https://accounts.google.com/gsi/transform'))
assert not google_identity(QUrl('https://accounts.google.com.example.org/'))

# Torrent session options: local loopback only for tests.
s = make_session(local=True, download_limit=128, upload_limit=64)
settings = s.get_settings()
assert settings['download_rate_limit'] == 128 * 1024
assert settings['upload_rate_limit'] == 64 * 1024
assert settings['enable_upnp'] is False and settings['enable_natpmp'] is False and settings['enable_lsd'] is False
del s
# Non-local sessions can disable discovery individually and keep IPv4 only.
s = make_session(local=False, upnp=False, natpmp=True, lsd=False, ipv6=False, download_limit=0, upload_limit=0)
settings = s.get_settings()
assert settings['enable_upnp'] is False and settings['enable_natpmp'] is True and settings['enable_lsd'] is False
assert '0.0.0.0:0' in settings['listen_interfaces'] and '[::]' not in settings['listen_interfaces']
# qBittorrent-equivalent defaults: prefer TCP, 500 connections, 20 upload slots,
# uTP off unless requested.
assert settings['mixed_mode_algorithm'] == 0
assert settings['connections_limit'] == 500
assert settings['unchoke_slots_limit'] == 20
assert settings['file_pool_size'] == 100 and settings['listen_queue_size'] == 30
assert settings['enable_outgoing_utp'] is False and settings['enable_incoming_utp'] is False
del s
s = make_session(local=False, upnp=False, natpmp=False, lsd=False, ipv6=False, utp=True)
settings = s.get_settings()
assert settings['enable_outgoing_utp'] is True and settings['enable_incoming_utp'] is True
del s
s = make_session(local=False, upnp=True, natpmp=True, lsd=True, ipv6=True, interface='127.0.0.1')
settings = s.get_settings()
assert settings['listen_interfaces'].startswith('127.0.0.1:')
assert settings['outgoing_interfaces'] == '127.0.0.1'
del s

app = QApplication(['Aevora test'])
assert isinstance(interface_choices(), list) and interface_choices()[0][1] == ''
from transfers import SpeedGraph
graph = SpeedGraph()
graph.add(1000, 200)
graph.add(2000, 400)
assert len(graph.history) == 2

# Encrypted local backup: bookmarks and allowed settings only, no secrets.
import json, tempfile
import backup
from PyQt6.QtCore import QSettings
with tempfile.TemporaryDirectory() as tmp:
    prefs = QSettings(tmp + '/p.ini', QSettings.Format.IniFormat)
    prefs.setValue('marks', json.dumps({'https://example.org/': 'Example', 'http://bad.example/': 'No'}))
    prefs.setValue('home', 'https://example.org/')
    prefs.setValue('remember', True)
    prefs.setValue('syncBase', 'do-not-export')
    export = backup.export_data(prefs)
    assert export['bookmarks'] == {'https://example.org/': 'Example'}
    assert 'syncBase' not in export['settings']
    raw = backup.encrypt_backup(export, 'a long backup passphrase')
    assert raw.startswith(backup.MAGIC) and b'example.org' not in raw
    data = backup.decrypt_backup(raw, 'a long backup passphrase')
    assert data == export
    try:
        backup.decrypt_backup(raw, 'wrong passphrase here')
        raise AssertionError('wrong passphrase accepted')
    except ValueError:
        pass
    try:
        backup.encrypt_backup(export, 'short')
        raise AssertionError('short passphrase accepted')
    except ValueError:
        pass
    other = QSettings(tmp + '/other.ini', QSettings.Format.IniFormat)
    other.setValue('marks', json.dumps({'https://kept.example/': 'Kept'}))
    marks, keys = backup.restore(other, data)
    assert marks == 1 and keys >= 1
    merged = json.loads(other.value('marks'))
    assert merged == {'https://kept.example/': 'Kept', 'https://example.org/': 'Example'}
    assert other.value('home') == 'https://example.org/'
    assert other.value('remember', False, type=bool) is True
    assert not other.contains('syncBase')

# Consent banner filter is cosmetic: known selectors only, no button clicks.
consent = open('desktop/consent.js', encoding='utf8').read()
assert '#onetrust-banner-sdk' in consent and '#CybotCookiebotDialog' in consent
assert '.click(' not in consent and 'submit(' not in consent
print('RC14 protection, auth scope, backup and torrent options passed')
