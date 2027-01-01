# Copyright © 2026 Randall Coulter — GPL-3.0
"""RC16 final usability checks: homepage startup, torrent controls and units."""
import json, os, tempfile
from pathlib import Path
from types import SimpleNamespace

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
TEMP = tempfile.mkdtemp(prefix='aevora-rc16-final-')
for key, sub in [('XDG_CONFIG_HOME', 'config'), ('XDG_DATA_HOME', 'data'),
                 ('XDG_CACHE_HOME', 'cache'), ('HOME', 'home')]:
    os.environ[key] = os.path.join(TEMP, sub)

from PyQt6.QtCore import QSettings, QUrl
from PyQt6.QtWidgets import QApplication, QPushButton, QMenu, QMessageBox

import aegis
import transfers as transfers_mod
from transfers import Transfers, SpeedGraph, format_speed, safe_delete_folder
from vpn import RemoteError
app = QApplication(['AevoraRC16FinalUsabilityTest'])

PREF = os.path.join(TEMP, 'config', 'prefs.ini')
def isolated(*args):
    return QSettings(PREF, QSettings.Format.IniFormat)
aegis.QSettings = isolated

print('=== homepage startup and RC15 migration ===')
prefs = isolated()
prefs.clear()
prefs.setValue('windowControls078', True)
prefs.setValue('startupHomeRC14', True)
prefs.setValue('startup', False)
prefs.setValue('startupHomeRC16', None)
prefs.remove('startupHomeRC16')
prefs.setValue('home', 'https://saved-home.example/start')
prefs.setValue('restoreSession', False)
prefs.remove('sessionTabs')
prefs.sync()
w = aegis.Window()
assert w.tabs.count() == 1
assert w.view().page().requestedUrl() == QUrl('https://saved-home.example/start'), \
    w.view().page().requestedUrl()
assert prefs.value('startup', False, type=bool) is True
assert prefs.value('startupHomeRC16', False, type=bool) is True
w.close()
# Browser restart keeps the saved homepage.
w = aegis.Window()
assert w.view().page().requestedUrl() == QUrl('https://saved-home.example/start')
w.close()
# A deliberate later choice is respected.
prefs.setValue('startup', False)
prefs.remove('sessionTabs')
prefs.sync()
w = aegis.Window()
assert w.tabs.count() == 1 and w.view().page().requestedUrl().isEmpty()
w.close()
# Optional session restoration still takes priority when enabled.
prefs.setValue('remember', True)
prefs.setValue('startup', True)
prefs.setValue('restoreSession', True)
prefs.setValue('sessionTabs', json.dumps(['https://saved-one.example/', 'https://saved-two.example/']))
prefs.sync()
w = aegis.Window()
assert w.tabs.count() == 2
urls = [w.tabs.widget(i).page().requestedUrl().toString() for i in range(w.tabs.count())]
assert urls == ['https://saved-one.example/', 'https://saved-two.example/'], urls
w.close()
print('PASS homepage_migration_restart_and_session_restore')

print('=== speed units ===')
assert format_speed(0) == '0.0 KB/s'
assert format_speed(9876) == '9.9 KB/s'
assert format_speed(512_000) == '512.0 KB/s'
assert format_speed(1_500_000) == '1.50 MB/s'
assert format_speed(12_345_678) == '12.35 MB/s'
graph = SpeedGraph()
graph.add(1_500_000, 512_000)
assert '1.50 MB/s' in graph.summary() and '512.0 KB/s' in graph.summary(), graph.summary()
assert '1.50 MB/s' in graph.toolTip() and '512.0 KB/s' in graph.toolTip()
print('PASS speed_units_table_graph')

print('=== torrent controls, right-click menu and lifecycle ===')
class Err:
    def value(self): return 0
    def message(self): return ''
class FakeHandle:
    def __init__(self):
        self.paused = False
        self.pauses = 0
        self.resumes = 0
        self.removed = False
        self.download_rate = 1_500_000
        self.upload_rate = 512_000
    def pause(self):
        self.pauses += 1
        self.paused = True
    def resume(self):
        self.resumes += 1
        self.paused = False
    def status(self):
        return SimpleNamespace(
            errc=Err(), is_seeding=False, is_finished=False,
            name='Debian Fixture', paused=self.paused, has_metadata=True,
            progress=0.42, download_rate=self.download_rate,
            upload_rate=self.upload_rate, total_wanted=700_000_000,
            total_wanted_done=294_000_000, download_payload_rate=self.download_rate,
            num_seeds=3, num_peers=7, all_time_upload=1000,
            all_time_download=1_000_000, num_complete=10, num_incomplete=20)
class FakeSession:
    remote = True
    def __init__(self):
        self.removed = []
    def remove_torrent(self, handle):
        handle.removed = True
        self.removed.append(handle)
class StubVpn:
    def __init__(self):
        self.state = 'PROTECTED'
        self.active_backend = 'riseup-app'
        self.auto = True
        self.disconnects = 0
        self.ensured = 0
        self.privado = None
        self.riseup = None
    def protected_mode(self): return True
    def ensure_protected(self, parent): self.ensured += 1
    def auto_disconnect(self): return self.auto
    def disconnect(self): self.disconnects += 1
    def shutdown(self): pass
    def poll_status(self): return self.state

t = Transfers(None)
t.timer.stop(); t.vpn.timer.stop(); t.show(); app.processEvents()
buttons = {b.text() for b in t.content.findChildren(QPushButton)}
for label in ('Pause', 'Resume', 'Stop', 'Delete'):
    assert label in buttons, (label, sorted(buttons))
t.resize(840, 700); app.processEvents()

stub = StubVpn()
session = FakeSession()
t.vpn_controller = stub
t.session = session
t.session_kind = 'riseup-app'
t.jobs.clear(); t.resume_sources.clear(); t.tree.clear(); t.graph.clear()

root = Path(TEMP) / 'torrents'
folder = root / 'Aegis-0123456789abcdef-Debian'
folder.mkdir(parents=True)
partial = folder / 'debian.iso.part'
partial.write_bytes(b'partial-data')
magnet = 'magnet:?xt=urn:btih:' + ('d' * 40) + '&dn=Debian+Fixture'
h = FakeHandle()
t.track('peer', h, 'Debian Fixture', str(folder), source=magnet)
key = next(iter(t.jobs))
t.tree.setCurrentItem(t.jobs[key][2])
app.processEvents()
# Table and graph use the same MB/s and KB/s rules.
t.refresh()
row = t.jobs[key][2]
assert row.text(3) == '1.50 MB/s', row.text(3)
assert row.text(5) == '512.0 KB/s', row.text(5)
assert '1.50 MB/s' in t.graph.summary() and '512.0 KB/s' in t.graph.summary()
# Right-click has the same management actions as the visible controls.
orig_exec = QMenu.exec
captured = []
QMenu.exec = lambda self, *a: captured.append([x.text() for x in self.actions() if not x.isSeparator()]) or None
try:
    rect = t.tree.visualItemRect(row)
    t.context_menu(rect.center())
finally:
    QMenu.exec = orig_exec
assert captured == [['Pause', 'Resume', 'Stop', 'Delete', 'Open folder', 'Files…']], captured

# Pause keeps the torrent in the session, keeps partial files and VPN.
t.action('Pause')
assert h.pauses == 1 and h.paused and not session.removed
assert partial.is_file() and stub.disconnects == 0
# Resume continues the same torrent with VPN protection still active.
t.action('Resume')
assert h.resumes == 1 and not h.paused and not session.removed
assert partial.is_file() and stub.disconnects == 0
# Stop unloads the torrent, preserves partial files and ends VPN when auto-disconnect is on.
assert t.action('Stop') is True
assert session.removed == [h] and row.text(1) == 'Stopped'
assert partial.is_file() and stub.disconnects == 1
assert t.jobs[key][0] == 'done' and key in t.resume_sources

# Resume a stopped torrent from its saved source and folder, with partial data intact.
started = {}
orig_start = t.start
def fake_start(p, save_path, name, resume=False, source=None):
    started.update(save_path=str(save_path), name=name, resume=resume, source=source)
    return object()
t.start = fake_start
try:
    t.tree.setCurrentItem(row)
    t._resume_stopped(key)
finally:
    t.start = orig_start
assert started == {'save_path': str(folder), 'name': 'Debian Fixture',
                   'resume': True, 'source': magnet}, started
assert partial.is_file() and key not in t.jobs and key not in t.resume_sources

# Delete removes the torrent but keeps files for 'Remove torrent only'.
def add_job(name, source_folder):
    f = Path(source_folder)
    f.mkdir(parents=True, exist_ok=True)
    part = f / 'piece.bin'
    part.write_bytes(b'piece')
    t.session = session
    t.session_kind = 'riseup-app'
    fh = FakeHandle()
    t.track('peer', fh, name, str(f), source=magnet)
    k = next(k for k, v in t.jobs.items() if v[1] is fh)
    t.tree.setCurrentItem(t.jobs[k][2])
    return k, fh, part
stub.disconnects = 0
k1, fh1, part1 = add_job('Keep partial', root / 'Aegis-abcdef0123456789-Keep')
t._ask_delete = lambda folder: 'only'
assert t.delete_current(k1) is True
assert fh1.removed and part1.is_file() and k1 not in t.jobs and stub.disconnects == 1

# Delete files requires confirmation. 'No' leaves both torrent and files.
stub.disconnects = 0
k2, fh2, part2 = add_job('Delete confirmed', root / 'Aegis-fedcba9876543210-Delete')
t._ask_delete = lambda folder: 'files'
t._confirm_delete = lambda folder: False
assert t.delete_current(k2) is False
assert not fh2.removed and part2.is_file() and k2 in t.jobs and stub.disconnects == 0
# 'Yes' removes the torrent and only its Aevora-created folder.
t._confirm_delete = lambda folder: True
warnings = []
orig_warning = QMessageBox.warning
QMessageBox.warning = lambda *a, **k: warnings.append(a) or QMessageBox.StandardButton.Ok
try:
    assert t.delete_current(k2) is True
finally:
    QMessageBox.warning = orig_warning
assert fh2.removed and not part2.parent.exists() and k2 not in t.jobs
assert stub.disconnects == 1 and warnings == []
# A parent folder or unrelated folder is never deleted.
outside = root / 'not-an-aevora-folder'
outside.mkdir(); (outside / 'keep.txt').write_text('keep')
try:
    safe_delete_folder(outside)
except ValueError:
    pass
else:
    raise AssertionError('unsafe folder deletion was allowed')
assert (outside / 'keep.txt').is_file()
try:
    safe_delete_folder(root)
except ValueError:
    pass
else:
    raise AssertionError('parent folder deletion was allowed')
assert root.is_dir()
t.close()
print('PASS torrent_controls_right_click_partial_files_and_delete_confirmation')
print('RC16 final usability tests passed')
