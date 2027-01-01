# Copyright 2026 Randall Coulter, GPL-3.0
"""Download Shield tests: local scanning, archives, quarantine, UI and failure paths."""
import base64
import hashlib
import os
import stat
import tempfile
import time
import zipfile
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt6.QtCore import QSettings, QUrl, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMessageBox, QCheckBox, QPushButton, QDialogButtonBox

QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
app = QApplication(['AevoraDownloadShieldTest'])
BASE = Path(tempfile.mkdtemp(prefix='aevora-shield-test-'))
os.environ['HOME'] = str(BASE / 'home')
os.environ['XDG_CONFIG_HOME'] = str(BASE / 'config')
os.environ['XDG_DATA_HOME'] = str(BASE / 'data')
os.environ['XDG_CACHE_HOME'] = str(BASE / 'cache')
QSettings.setDefaultFormat(QSettings.Format.IniFormat)
QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(BASE / 'settings'))

from download_shield import (
    DownloadShield, SCANNING, CLEAN, THREAT, SUSPICIOUS, UNAVAILABLE, TERMINAL,
    safe_filename, scan_target_info, sha256_file, filename_warnings, EICAR_SHA256,
    clamav_install_info, _signature_age_text,
)
from transfers import Transfers, ShieldManagerDialog

EICAR = b'X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*'


def fake(status=CLEAN, reason='Fake scanner clean', findings=None):
    return lambda target, recursive: {'status': status, 'reason': reason,
                                      'findings': findings or [], 'scanner': 'FakeScanner'}


def wait_record(shield, rid, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        rec = shield.record(rid)
        if rec and rec.get('status') in TERMINAL:
            return rec
        time.sleep(0.02)
    raise AssertionError('scan did not finish: ' + repr(shield.record(rid)))


def submit_file(shield, root, name, data, destination=None):
    dest = Path(destination or (root / 'out' / name))
    stage_dir, stage = shield.stage_target(dest)
    stage.write_bytes(data)
    rid = shield.submit_web(stage, dest, name, 'https://example.com/' + name,
                            'application/octet-stream')
    return rid, dest


# --- filename, URL, redirect, blocklist and hash checks --------------------
assert safe_filename('..\\..\\evil.txt') == 'evil.txt'
assert safe_filename('a\x00b\u202etxt.exe') == 'abtxt.exe'
assert safe_filename('..') == 'download'
assert any('Double file extension' in w for w in filename_warnings('invoice.pdf.exe'))
assert any('Executable' in w for w in filename_warnings('setup.exe'))
assert any('path traversal' in w for w in filename_warnings('../outside.txt'))
url_root = BASE / 'url-check'
(url_root / 'data').mkdir(parents=True)
(url_root / 'data' / 'download_blocklist.txt').write_text('malware.invalid\n.bad.example\n', encoding='utf8')
shield_url = DownloadShield(root=url_root / 'data', enabled=True, bundled_hashes=False,
                            scanner=fake())
blocked = shield_url.check_download_url('http://example.com/a.txt', 'a.txt')
assert blocked['allowed'] is False and 'scheme' in blocked['reason']
blocked = shield_url.check_download_url('https://user:pw@example.com/a.txt', 'a.txt')
assert blocked['allowed'] is False and 'login details' in blocked['reason']
blocked = shield_url.check_download_url('https://files.malware.invalid/a.txt', 'a.txt')
assert blocked['allowed'] is False and 'blocked list' in blocked['reason']
blocked = shield_url.check_download_url('https://cdn.bad.example/a.txt', 'a.txt')
assert blocked['allowed'] is False
blocked = shield_url.check_download_url('https://example.com/final.txt', 'a.txt',
                                        redirect_chain=['https://example.com/start',
                                                        'http://example.com/downgrade'])
assert blocked['allowed'] is False and 'scheme' in blocked['reason']
allowed = shield_url.check_download_url('https://example.com/final.txt', 'invoice.pdf.exe',
                                        redirect_chain=['https://example.com/start'])
assert allowed['allowed'] is True
assert any('Double file extension' in w for w in allowed['warnings'])
assert any('punycode' in w for w in
           shield_url.check_download_url('https://xn--bcher-kva.example/a.txt', 'a.txt')['warnings'])

# Known malicious hash blocks delivery even when the scanner is unavailable.
hash_root = BASE / 'hash'
(hash_root / 'data').mkdir(parents=True)
payload = b'known-bad-hash-fixture'
digest = hashlib.sha256(payload).hexdigest()
(hash_root / 'data' / 'malware_hashes.txt').write_text(digest + '\n', encoding='utf8')
shield_hash = DownloadShield(root=hash_root / 'data', enabled=True, bundled_hashes=False,
                             scanner=fake(UNAVAILABLE, 'should not be needed'))
rid, dest = submit_file(shield_hash, hash_root, 'hash-test.bin', payload)
rec = wait_record(shield_hash, rid)
assert rec['status'] == THREAT and 'known malicious file hash' in rec['reason'].lower()
assert not dest.exists() and Path(rec['quarantine_path']).is_file()
assert rec['sha256'] == digest

# --- URL check stored on record: suspicious name still becomes Suspicious ---
rid, dest = submit_file(shield_url, url_root, 'photo.png', b'MZ' + b'\x00' * 128)
rec = wait_record(shield_url, rid)
assert rec['status'] == SUSPICIOUS, rec
assert 'Disguised file type' in rec['reason'] and not dest.exists()
assert Path(rec['quarantine_path']).is_file()

# --- disguised script, executable, ransomware-note heuristic ----------------
for name, data, needle in [
    ('report.pdf', b'#!/bin/sh\necho test\n', 'script'),
    ('tool.bin', b'\x7fELF' + b'\x00' * 120, 'Linux executable'),
    ('HOW_TO_DECRYPT.txt', b'your files have been encrypted\ndecrypt your files with our tool\n', 'ransomware'),
]:
    rid, dest = submit_file(shield_url, url_root, name, data)
    rec = wait_record(shield_url, rid)
    assert rec['status'] == SUSPICIOUS, (name, rec)
    assert needle.lower() in rec['reason'].lower(), (name, rec['reason'])
    assert not dest.exists()

# --- archive safety: traversal, symlink, bomb ratio, encrypted -------------
root_arc = BASE / 'archives'
root_arc.mkdir()
shield_arc = DownloadShield(root=root_arc / 'data', enabled=True, bundled_hashes=False,
                            scanner=fake())
def zip_bytes(entries):
    import io
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        for item in entries:
            if isinstance(item, zipfile.ZipInfo):
                zf.writestr(item, b'target')
            else:
                name, data = item
                zf.writestr(name, data)
    return buf.getvalue()

traversal = zip_bytes([('../outside.txt', b'needs extraction'), ('ok.txt', b'ok')])
rid, dest = submit_file(shield_arc, root_arc, 'traversal.zip', traversal)
rec = wait_record(shield_arc, rid)
assert rec['status'] == SUSPICIOUS and 'path traversal' in rec['reason']
assert not dest.exists() and not (root_arc / 'outside.txt').exists()

sym = zipfile.ZipInfo('link')
sym.external_attr = (stat.S_IFLNK | 0o777) << 16
symlink_zip = zip_bytes([sym, ('ok.txt', b'ok')])
rid, dest = submit_file(shield_arc, root_arc, 'symlink.zip', symlink_zip)
rec = wait_record(shield_arc, rid)
assert rec['status'] == SUSPICIOUS and 'symbolic link' in rec['reason']

import io as _io
bomb_buf = _io.BytesIO()
with zipfile.ZipFile(bomb_buf, 'w', zipfile.ZIP_DEFLATED) as zf:
    zf.writestr('big.txt', b'0' * (51 * 1024 * 1024))
rid, dest = submit_file(shield_arc, root_arc, 'bomb.zip', bomb_buf.getvalue())
rec = wait_record(shield_arc, rid)
assert rec['status'] == SUSPICIOUS and 'compression ratio' in rec['reason'], rec['reason']

enc = bytearray(zip_bytes([('secret.txt', b'secret')]))
# Set the encryption flag in the local and central headers to test metadata detection.
enc[6:8] = b'\x01\x00'
central = enc.find(b'PK\x01\x02')
assert central >= 0
enc[central + 8:central + 10] = b'\x01\x00'
rid, dest = submit_file(shield_arc, root_arc, 'encrypted.zip', bytes(enc))
rec = wait_record(shield_arc, rid)
assert rec['status'] == SUSPICIOUS, rec
assert 'encrypted' in rec['reason'].lower()

print('preflight/archive checks passed', flush=True)
# --- EICAR, clean files and real archives with the real installed ClamAV ----
# Real ClamAV is used with bundled hash matching disabled so the scanner is exercised.
real_root = BASE / 'real'
real_root.mkdir()
real_shield = DownloadShield(root=real_root / 'data', enabled=True, bundled_hashes=False)
info = real_shield.signature_info()
assert info.get('backend') in ('ClamAV', 'Microsoft Defender', ''), info
if info.get('available'):
    rid, dest = submit_file(real_shield, real_root, 'eicar.txt', EICAR)
    rec = wait_record(real_shield, rid, 45)
    assert rec['status'] == THREAT, rec
    assert 'eicar' in rec['reason'].lower() or 'eicar' in str(rec.get('findings')).lower(), rec
    assert not dest.exists() and Path(rec['quarantine_path']).is_file()
    # clean text is released automatically
    rid, dest = submit_file(real_shield, real_root, 'clean.txt', b'hello clean world\n')
    rec = wait_record(real_shield, rid, 45)
    assert rec['status'] == CLEAN, rec
    assert dest.read_bytes() == b'hello clean world\n' and rec['delivered'] is True
    # threat inside a zip archive
    rid, dest = submit_file(real_shield, real_root, 'eicar-archive.zip',
                            zip_bytes([('note.txt', b'clean note'), ('eicar.txt', EICAR)]))
    rec = wait_record(real_shield, rid, 45)
    assert rec['status'] == THREAT, rec
    assert not dest.exists() and Path(rec['quarantine_path']).is_file()
    # clean archive is released automatically
    rid, dest = submit_file(real_shield, real_root, 'clean-archive.zip',
                            zip_bytes([('notes/readme.txt', b'clean archive content')]))
    rec = wait_record(real_shield, rid, 45)
    assert rec['status'] == CLEAN, rec
    assert dest.is_file()
else:
    print('Scanner unavailable on this host: real ClamAV cases marked Scan Unavailable')
    rid, dest = submit_file(real_shield, real_root, 'clean.txt', b'hello')
    rec = wait_record(real_shield, rid)
    assert rec['status'] == UNAVAILABLE and not dest.exists()

# Default bundled known-hash list catches EICAR even with a failing scanner.
default_shield = DownloadShield(root=BASE / 'hash-default', enabled=True,
                                scanner=fake(UNAVAILABLE, 'scanner missing'))
rid, dest = submit_file(default_shield, BASE / 'hash-default', 'eicar.pdf', EICAR)
rec = wait_record(default_shield, rid)
assert rec['status'] == THREAT and 'known malicious file hash' in rec['reason'].lower()
assert not dest.exists()

print('real scanner checks passed', flush=True)
# --- scanner failure and timeout -------------------------------------------
fail_root = BASE / 'fail'
fail_root.mkdir()
def broken_scanner(target, recursive):
    raise RuntimeError('scanner binary failed')
shield_fail = DownloadShield(root=fail_root / 'data', enabled=True, bundled_hashes=False,
                             scanner=broken_scanner)
rid, dest = submit_file(shield_fail, fail_root, 'unknown.txt', b'plain content')
rec = wait_record(shield_fail, rid)
assert rec['status'] == UNAVAILABLE and 'scanner failed' in rec['reason'].lower()
assert not dest.exists() and Path(rec['quarantine_path']).is_file()

def slow_scanner(target, recursive):
    raise TimeoutError('timed out')
shield_slow = DownloadShield(root=fail_root / 'slow', enabled=True, bundled_hashes=False,
                             scanner=slow_scanner, scan_timeout=0.2)
rid, dest = submit_file(shield_slow, fail_root / 'slow', 'slow.txt', b'plain content')
rec = wait_record(shield_slow, rid)
assert rec['status'] == SUSPICIOUS and 'timed out' in rec['reason'].lower()
assert not dest.exists()
# explicit restore after scanner failures moves the file back out of quarantine
restored = shield_slow.restore(rid, BASE / 'fail' / 'restored-slow.txt')
assert restored and Path(restored).read_bytes() == b'plain content'
assert not Path(rec['quarantine_path']).exists()
assert shield_slow.record(rid)['restored'] is True

# --- quarantine persistence, rescan, delete, rescan-to-clean ----------------
persist_root = BASE / 'persist'
persist_root.mkdir()
state = {'status': THREAT}
def toggling_scanner(target, recursive):
    return {'status': state['status'], 'reason': 'Malware detected: Test.Signature',
            'findings': [{'file': str(target), 'signature': 'Test.Signature', 'heuristic': False}],
            'scanner': 'FakeScanner'}
shield_p = DownloadShield(root=persist_root / 'data', enabled=True, bundled_hashes=False,
                          scanner=toggling_scanner)
rid, dest = submit_file(shield_p, persist_root, 'sample.bin', b'quarantined payload')
rec = wait_record(shield_p, rid)
assert rec['status'] == THREAT and Path(rec['quarantine_path']).is_file()
qpath = Path(rec['quarantine_path'])
# reload from disk
shield_p2 = DownloadShield(root=persist_root / 'data', enabled=True, bundled_hashes=False,
                           scanner=fake())
reloaded = shield_p2.record(rid)
assert reloaded and reloaded['status'] == THREAT and Path(reloaded['quarantine_path']) == qpath
assert qpath.is_file()
# change the scanner result, rescan, and verify clean delivery
persist_root_shield = shield_p2
persist_root_shield._scan_override = lambda p, r: {
    'status': CLEAN, 'reason': 'Rescan clean', 'findings': [], 'scanner': 'FakeScanner'}
assert persist_root_shield.rescan(rid)
rec = wait_record(persist_root_shield, rid)
assert rec['status'] == CLEAN and dest.read_bytes() == b'quarantined payload'
assert not qpath.exists() and rec['delivered'] is True
# delete removes the record and delivered file is untouched
shield_p2.delete(rid)
assert shield_p2.record(rid) is None and dest.read_bytes() == b'quarantined payload'

# Delete quarantined file removes the held bytes.
rid, dest = submit_file(shield_p2, persist_root, 'bad2.bin', b'bad payload')
# shield_p2 uses fake CLEAN now; make a threat instance for delete
shield_del = DownloadShield(root=persist_root / 'del', enabled=True, bundled_hashes=False,
                            scanner=fake(THREAT, 'Malware detected: X'))
rid2, dest2 = submit_file(shield_del, persist_root, 'bad3.bin', b'bad payload 3')
rec = wait_record(shield_del, rid2)
q2 = Path(rec['quarantine_path'])
assert shield_del.delete(rid2) is True
assert not q2.exists() and shield_del.record(rid2) is None

# --- completed torrent files: clean, threat quarantine, restore -------------
tor_root = BASE / 'torrent'
tor_root.mkdir()
folder = tor_root / 'completed'
folder.mkdir()
(folder / 'clean.txt').write_text('safe torrent file')
eicar_path = folder / 'eicar.txt'
eicar_path.write_bytes(EICAR)
tor_findings = [{'file': str(eicar_path), 'signature': 'Eicar-Test-Signature', 'heuristic': False}]
shield_tor = DownloadShield(root=tor_root / 'data', enabled=True, bundled_hashes=False,
                            scanner=fake(THREAT, 'Malware detected: Eicar-Test-Signature', tor_findings))
rid = shield_tor.submit_torrent(folder, 'completed')
rec = wait_record(shield_tor, rid)
assert rec['status'] == THREAT, rec
assert not eicar_path.exists() and (folder / 'clean.txt').is_file()
assert len(rec['quarantined_files']) == 1 and Path(rec['quarantined_files'][0]['quarantine_path']).is_file()
# restore puts the file back and keeps the warning status
restored = shield_tor.restore(rid)
assert restored and eicar_path.is_file() and not Path(rec['quarantined_files'][0]['quarantine_path']).exists()
assert shield_tor.record(rid)['status'] == THREAT
# clean torrent folder
clean_folder = tor_root / 'clean-torrent'
clean_folder.mkdir()
(clean_folder / 'readme.txt').write_text('clean torrent')
shield_tor_clean = DownloadShield(root=tor_root / 'data-clean', enabled=True,
                                  bundled_hashes=False, scanner=fake())
rid = shield_tor_clean.submit_torrent(clean_folder, 'clean-torrent')
rec = wait_record(shield_tor_clean, rid)
assert rec['status'] == CLEAN and (clean_folder / 'readme.txt').is_file()
# suspicious executable inside a torrent folder is quarantined
sus_folder = tor_root / 'suspicious'
sus_folder.mkdir()
(sus_folder / 'setup.exe').write_bytes(b'MZ' + b'\x00' * 128)
(sus_folder / 'readme.txt').write_text('hello')
shield_tor_sus = DownloadShield(root=tor_root / 'data-sus', enabled=True,
                                bundled_hashes=False, scanner=fake())
rid = shield_tor_sus.submit_torrent(sus_folder, 'suspicious')
rec = wait_record(shield_tor_sus, rid)
assert rec['status'] == SUSPICIOUS and not (sus_folder / 'setup.exe').exists()
assert (sus_folder / 'readme.txt').is_file()

print('quarantine/torrent checks passed', flush=True)
# Guard redirect trail records mainframe navigation URLs for redirect checks.
from aegis import Guard
guard = Guard(None)
class FakeRequest:
    def resourceType(self):
        from PyQt6.QtWebEngineCore import QWebEngineUrlRequestInfo
        return QWebEngineUrlRequestInfo.ResourceType.ResourceTypeMainFrame
    def firstPartyUrl(self): return QUrl('https://example.com/')
    def requestUrl(self): return QUrl('https://example.com/redirect-target')
    def block(self, flag): pass
    def setHttpHeader(self, name, value): pass
guard.interceptRequest(FakeRequest())
assert guard.recent_navigation and guard.recent_navigation[-1][1] == 'https://example.com/redirect-target'

# --- signature updates: manual/automatic controls, not run at construction ---
updates = []
def fake_runner(manual):
    updates.append(manual)
    return {'ok': True, 'message': 'Test signature update complete'}
upd_shield = DownloadShield(root=BASE / 'upd', enabled=True, update_runner=fake_runner)
time.sleep(0.15)
assert updates == [], 'construction must not run any signature update process'
assert upd_shield.update_signatures(manual=True) is True
for _ in range(200):
    if updates and not upd_shield.signature_info()['update_running']:
        break
    time.sleep(0.01)
assert updates == [True]
assert upd_shield.update_signatures(manual=False) is True
for _ in range(200):
    if len(updates) == 2 and not upd_shield.signature_info()['update_running']:
        break
    time.sleep(0.01)
assert updates == [True, False]
assert upd_shield.signature_info().get('last_success')

def failing_runner(manual):
    raise RuntimeError('network blocked')
upd_fail = DownloadShield(root=BASE / 'upd-fail', enabled=True, update_runner=failing_runner)
upd_fail.update_signatures(manual=True)
time.sleep(0.2)
assert upd_fail.signature_info()['update_running'] in (False, 0)

print('signature update checks passed', flush=True)
# --- real update status, admin-approved freshclam and persisted last success --
import download_shield as _ds
status_file = BASE / 'upd' / 'signature_status.json'
assert status_file.is_file()
status_data = __import__('json').loads(status_file.read_text())
assert status_data.get('last_success') and status_data.get('ok') is True
assert upd_shield.signature_info().get('last_success') == status_data.get('last_success')
assert 'last successful update:' in upd_shield.signature_summary()

# A root-owned ClamAV database requires explicit approval. Automatic updates
# never elevate silently; an approved update runs fixed pkexec freshclam.
upd_admin_root = BASE / 'upd-admin'
upd_admin = DownloadShield(root=upd_admin_root / 'data', enabled=True)
old_db = {'present': True, 'path': '/var/lib/clamav/daily.cvd', 'date': '2026-09-17', 'age_days': 105.0}
new_db = {'present': True, 'path': '/var/lib/clamav/daily.cvd', 'date': '2026-12-31', 'age_days': 0.1}
orig_which_ds = _ds.shutil.which
orig_dirs = _ds._clamav_dirs
orig_access = _ds.os.access
orig_info = _ds.clamav_database_info
orig_run = _ds._run_command
calls = []
try:
    _ds.shutil.which = lambda name: {'freshclam': '/usr/bin/freshclam', 'pkexec': '/usr/bin/pkexec',
                                     'clamscan': '/usr/bin/clamscan', 'clamdscan': None}.get(name)
    _ds._clamav_dirs = lambda: [Path('/var/lib/clamav')]
    _ds.os.access = lambda path, mode: False if str(path) == '/var/lib/clamav' else orig_access(path, mode)
    assert upd_admin.signature_update_needs_admin() is True
    # Background update: records real 'needs administrator approval' without running pkexec.
    _ds.clamav_database_info = lambda: old_db
    _ds._run_command = lambda cmd, timeout: (calls.append(list(cmd)) or (0, '', '', False))
    assert upd_admin.update_signatures(manual=False) is True
    for _ in range(300):
        if not upd_admin.signature_info()['update_running']:
            break
        time.sleep(0.01)
    assert calls == [], 'background update must not elevate silently'
    info_auto = upd_admin.signature_info()
    assert info_auto['last_update'].get('needs_approval') is True
    assert 'approval' in info_auto['last_update'].get('message', '').lower()
    assert 'last successful update: none recorded' in upd_admin.signature_summary()
    # Approved update: fixed pkexec command; cancelled authorization fails clearly.
    _ds._run_command = lambda cmd, timeout: (calls.append(list(cmd)) or (126, '', 'not authorized', False))
    assert upd_admin.update_signatures(manual=True, elevate=True) is True
    for _ in range(300):
        if calls and not upd_admin.signature_info()['update_running']:
            break
        time.sleep(0.01)
    assert calls[-1] == ['/usr/bin/pkexec', '/usr/bin/freshclam', '--quiet']
    assert 'cancelled' in upd_admin.signature_info()['last_update'].get('message', '').lower()
    # Approved update that succeeds verifies a fresh database and persists last success.
    state = {'after': old_db}
    _ds.clamav_database_info = lambda: state['after']
    _ds._run_command = lambda cmd, timeout: (calls.append(list(cmd)) or (0, '', '', False))
    state['after'] = new_db
    assert upd_admin.update_signatures(manual=True, elevate=True) is True
    for _ in range(300):
        if len(calls) >= 3 and not upd_admin.signature_info()['update_running']:
            break
        time.sleep(0.01)
    info_ok = upd_admin.signature_info()
    assert info_ok['last_update'].get('ok') is True and info_ok['last_success']
    assert 'database 2026-12-31' in info_ok['last_update'].get('message', '')
    assert 'last successful update:' in upd_admin.signature_summary()
    reloaded = DownloadShield(root=upd_admin_root / 'data', enabled=True)
    assert reloaded.signature_info().get('last_success') == info_ok['last_success']
    # freshclam exit 0 but database still 105 days old must not be reported as success.
    _ds.clamav_database_info = lambda: old_db
    assert upd_admin.update_signatures(manual=True, elevate=True) is True
    for _ in range(300):
        if len(calls) >= 4 and not upd_admin.signature_info()['update_running']:
            break
        time.sleep(0.01)
    stale = upd_admin.signature_info()['last_update']
    assert stale.get('ok') is False and 'still 105 days old' in stale.get('message', '')
finally:
    _ds.shutil.which = orig_which_ds
    _ds._clamav_dirs = orig_dirs
    _ds.os.access = orig_access
    _ds.clamav_database_info = orig_info
    _ds._run_command = orig_run
print('real signature status and approved freshclam checks passed', flush=True)
# --- shared clamd use and process-wide scan concurrency limit ----------------
orig_daemon_cmd = _ds._clamdscan_command
orig_ping_run = _ds._run_command
try:
    _ds.reset_clamd_cache()
    _ds._clamdscan_command = lambda: '/usr/bin/clamdscan'
    daemon_scan_calls = {'n': 0}
    def fake_daemon_run(cmd, timeout):
        if '--ping' in cmd:
            return 0, 'PONG\n', '', False
        daemon_scan_calls['n'] += 1
        if daemon_scan_calls['n'] >= 2:
            return 1, cmd[-1] + ': Eicar-Test-Signature FOUND\n', '', False
        return 0, '', '', False
    _ds._run_command = fake_daemon_run
    scanner = _ds.detect_scanner()
    assert scanner.get('daemon') is True and scanner.get('available') is True, scanner
    assert 'shared ClamAV service' in scanner.get('message', '')
    shared_root = BASE / 'shared-clamd'
    shared_root.mkdir()
    shared_shield = DownloadShield(root=shared_root / 'data', enabled=True, bundled_hashes=False)
    rid, dest = submit_file(shared_shield, shared_root, 'clean.txt', b'hello shared daemon\n')
    rec = wait_record(shared_shield, rid)
    assert rec['status'] == CLEAN and rec['scanner'] == 'ClamAV shared service', rec
    rid, dest = submit_file(shared_shield, shared_root, 'eicar.txt', b'not-the-real-hash')
    rec = wait_record(shared_shield, rid)
    assert rec['status'] == THREAT and rec['scanner'] == 'ClamAV shared service', rec
finally:
    _ds._clamdscan_command = orig_daemon_cmd
    _ds._run_command = orig_ping_run
    _ds.reset_clamd_cache()

_ds.reset_scan_concurrency_stats()
conc_root = BASE / 'concurrency'
conc_root.mkdir()
lock = __import__('threading').Lock()
inside = {'now': 0, 'max': 0}
def concurrent_scanner(target, recursive):
    with lock:
        inside['now'] += 1
        inside['max'] = max(inside['max'], inside['now'])
    time.sleep(0.25)
    with lock:
        inside['now'] -= 1
    return {'status': CLEAN, 'reason': 'Fake concurrent scanner clean', 'findings': [], 'scanner': 'FakeConcurrent'}
cs1 = DownloadShield(root=conc_root / 'one', enabled=True, scanner=concurrent_scanner)
cs2 = DownloadShield(root=conc_root / 'two', enabled=True, scanner=concurrent_scanner)
rid1, _ = submit_file(cs1, conc_root, 'one.txt', b'one')
rid2, _ = submit_file(cs2, conc_root, 'two.txt', b'two')
assert cs1.wait(10) and cs2.wait(10)
stats = _ds.scan_concurrency_stats()
assert stats['limit'] == 1 and stats['max_active'] <= 1, stats
assert inside['max'] <= 1, inside
assert cs1.record(rid1)['status'] == CLEAN and cs2.record(rid2)['status'] == CLEAN
print('shared clamd and scan concurrency limit checks passed', flush=True)
# --- ClamAV installation support, fixed commands and async result --------
assert 'outdated' in _signature_age_text({'age_days': 105.2}) and '105 days old' in _signature_age_text({'age_days': 105.2})
assert 'less than 1 day old' in _signature_age_text({'age_days': 0.2})
assert _signature_age_text({'age_days': None}) == ''
real_which = __import__('shutil').which
def fake_which(mapping):
    return lambda name: mapping.get(name)
# Simulate a Linux host without ClamAV and with each supported package manager.
import download_shield as _ds
orig_which = _ds.shutil.which
orig_platform = _ds.sys.platform
orig_name = _ds.os.name
try:
    _ds.sys.platform = 'linux'
    _ds.os.name = 'posix'
    _ds.shutil.which = fake_which({'pacman': '/usr/bin/pacman', 'pkexec': '/usr/bin/pkexec'})
    info = _ds.clamav_install_info()
    assert info['available'] and info['manager'] == 'pacman' and info['argv'][:2] == ['/usr/bin/pkexec', 'pacman']
    assert 'sudo pacman -S --needed clamav' in info['display']
    _ds.shutil.which = fake_which({'apt-get': '/usr/bin/apt-get', 'pkexec': '/usr/bin/pkexec'})
    info = _ds.clamav_install_info()
    assert info['manager'] == 'apt-get' and 'clamav-freshclam' in info['argv']
    _ds.shutil.which = fake_which({'dnf': '/usr/bin/dnf'})
    info = _ds.clamav_install_info()
    assert info['supported'] and not info['available'] and 'Administrator prompt' in info['note']
    _ds.shutil.which = fake_which({'clamscan': '/usr/bin/clamscan'})
    assert _ds.clamav_install_info()['available'] is False
finally:
    _ds.shutil.which = orig_which
    _ds.sys.platform = orig_platform
    _ds.os.name = orig_name
installs = []
def fake_installer(manual):
    installs.append(manual)
    return {'ok': True, 'message': 'Test ClamAV install complete'}
inst_shield = DownloadShield(root=BASE / 'install', enabled=True, installer=fake_installer)
time.sleep(0.1)
assert installs == [], 'construction must not install anything'
assert inst_shield.install_clamav(manual=True) is True
for _ in range(200):
    if installs:
        break
    time.sleep(0.01)
assert installs == [True]
assert inst_shield.install_running() in (False, 0)
print('ClamAV install checks passed', flush=True)
# --- Transfers UI, Shield manager, settings and staged WebEngine download ----
tmp_settings = tempfile.TemporaryDirectory()
QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, tmp_settings.name)
QSettings('Aegis', 'Browser').setValue('startup', False)
QSettings('Aegis', 'Browser').setValue('newtab', False)
from aegis import Window
w = Window()
print('window created', flush=True)
w.resize(1280, 650)
w.show()
QTest.qWait(100)
print('window shown', flush=True)
d = w.transfers
assert d.tree.columnCount() == 10 and d.tree.headerItem().text(9) == 'Shield'
assert d.shield_box.title() == 'Download Shield'
# Use a fast fake backend for the UI integration tests.
d.shield._scan_override = fake(CLEAN, 'Fake clean')
# EICAR through real WebEngine staging catches the bundled known hash.
from transfers import QFileDialog
eicar_dest = Path(tmp_settings.name) / 'eicar-download.txt'
with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(eicar_dest), '')):
    w.view().page().download(QUrl('data:application/octet-stream;base64,' +
                                  base64.b64encode(EICAR).decode()), 'eicar-download.txt')
    for _ in range(150):
        QTest.qWait(100)
        if not d.active_web_scans and not d.active_torrent_scans and any(r['name'] == 'eicar-download.txt' for r in d.shield.records()):
            break
print('eicar loop done', flush=True)
assert not eicar_dest.exists()
record = next(r for r in d.shield.records() if r['name'] == 'eicar-download.txt')
assert record['status'] == THREAT, record
assert Path(record['quarantine_path']).is_file()
row = next(row for key, (kind, h, row, folder) in d.jobs.items() if row.text(0) == 'eicar-download.txt')
assert row.text(9) == THREAT
assert not d.timer.isActive()

# Clean download through Transfers is released and allowed to open.
clean_dest = Path(tmp_settings.name) / 'clean-download.txt'
with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(clean_dest), '')):
    w.view().page().download(QUrl('data:text/plain,clean-download'), 'clean-download.txt')
    for _ in range(150):
        QTest.qWait(100)
        if clean_dest.exists() and not d.active_web_scans and not d.active_torrent_scans and not d.timer.isActive():
            break
print('clean loop done', flush=True)
assert clean_dest.read_text() == 'clean-download'
clean_row = next(row for key, (kind, h, row, folder) in d.jobs.items() if row.text(0) == 'clean-download.txt')
assert clean_row.text(1) == 'Complete' and clean_row.text(9) == CLEAN
clean_key = next(key for key, (kind, h, row, folder) in d.jobs.items() if row.text(0) == 'clean-download.txt')
with patch('transfers.QDesktopServices.openUrl') as open_url:
    assert d.open_download(clean_key) is True
    assert open_url.called
# Opening the threat item is blocked and opens the manager.
with patch('transfers.QMessageBox.warning') as warn, patch.object(d, 'open_shield_manager') as mgr:
    threat_key = next(key for key, (kind, h, row, folder) in d.jobs.items() if row.text(0) == 'eicar-download.txt')
    assert d.open_download(threat_key) is False
    assert warn.called and mgr.called

# Manager dialog lists records, filters quarantine, blocks open, and restores/deletes.
print('open-download checks done', flush=True)
dialog = ShieldManagerDialog(w, d.shield, d)
dialog.show()
QTest.qWait(50)
assert dialog.tree.topLevelItemCount() >= 2
assert any('Scanner' in dialog.scanner_label.text() for _ in (0,))
dialog.quarantine_only.setChecked(True)
assert dialog.tree.topLevelItemCount() >= 1
eicar_item = next(dialog.tree.topLevelItem(i) for i in range(dialog.tree.topLevelItemCount())
                  if dialog.tree.topLevelItem(i).text(0) == 'eicar-download.txt')
dialog.tree.setCurrentItem(eicar_item)
with patch('transfers.QMessageBox.warning') as warn:
    assert dialog.open_selected() is False
    assert warn.called
qpath = d.shield.record(record['id'])['quarantine_path']
assert Path(qpath).is_file()
with patch('transfers.QMessageBox.question', return_value=QMessageBox.StandardButton.Yes), \
     patch('transfers.QMessageBox.information'):
    assert dialog.restore_selected() is True
assert eicar_dest.is_file() and eicar_dest.read_bytes() == EICAR and not Path(qpath).exists()
dialog.quarantine_only.setChecked(False)
dialog.refresh()
for i in range(dialog.tree.topLevelItemCount()):
    item = dialog.tree.topLevelItem(i)
    if item.text(0) == 'clean-download.txt':
        dialog.tree.setCurrentItem(item)
        break
with patch('transfers.QMessageBox.question', return_value=QMessageBox.StandardButton.No):
    assert dialog.delete_selected() is False
assert dialog.rescan_selected() is True
for _ in range(100):
    QTest.qWait(20)
    clean_rec = next(r for r in d.shield.records() if r['name'] == 'clean-download.txt')
    if clean_rec['status'] == CLEAN:
        break
assert next(r for r in d.shield.records() if r['name'] == 'clean-download.txt')['status'] == CLEAN
# Delete quarantined file through the manager with explicit confirmation.
q_root = BASE / 'manager-delete'
q_root.mkdir()
mgr_shield = DownloadShield(root=q_root / 'data', enabled=True, bundled_hashes=False,
                            scanner=fake(THREAT, 'Malware detected: ManagerTest'))
rid, dest = submit_file(mgr_shield, q_root, 'bad.bin', b'bad manager payload')
rec = wait_record(mgr_shield, rid)
qfile = Path(rec['quarantine_path'])
mgr_dialog = ShieldManagerDialog(w, mgr_shield, d)
for i in range(mgr_dialog.tree.topLevelItemCount()):
    if mgr_dialog.tree.topLevelItem(i).text(0) == 'bad.bin':
        mgr_dialog.tree.setCurrentItem(mgr_dialog.tree.topLevelItem(i))
        break
with patch('transfers.QMessageBox.question', return_value=QMessageBox.StandardButton.Yes):
    assert mgr_dialog.delete_selected() is True
assert mgr_shield.record(rid) is None and not qfile.exists()
mgr_dialog.reject()
dialog.reject()

print('transfers/manager UI checks passed', flush=True)
# Settings dialog has the Download Shield controls and saves preferences.
def inspect_settings():
    dlg = app.activeModalWidget()
    labels = [c.text() for c in dlg.findChildren(QCheckBox)]
    assert 'Scan browser downloads and completed torrents before opening' in labels
    assert 'Update malware signatures automatically (system ClamAV or Windows Defender)' in labels
    assert any(b.text() == 'Download Shield manager…' for b in dlg.findChildren(QPushButton))
    next(c for c in dlg.findChildren(QCheckBox) if c.text() == 'Scan browser downloads and completed torrents before opening').setChecked(True)
    dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()
QTest.qWait(50)
from PyQt6.QtCore import QTimer
QTimer.singleShot(100, inspect_settings)
w.settings_dialog()
assert QSettings('Aegis', 'Browser').value('shieldEnabled', False, type=bool) is True
assert QSettings('Aegis', 'Browser').value('shieldAutoUpdate', False, type=bool) is True

w.transfers.hide()
w.close()
QTest.qWait(100)
print('Download Shield tests passed: URLs/redirects, hashes, EICAR/ClamAV, clean files, archives, disguise/ransomware, failures/timeouts, quarantine/rescan/restore/delete, torrents, manager, settings')
