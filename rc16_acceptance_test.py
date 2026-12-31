# Copyright © 2026 Randall Coulter — GPL-3.0
"""RC16 desktop acceptance tests for downloads layout, helper installer
staging/error handling, and the graphical PIN vault workflow.

Run with QT_QPA_PLATFORM=offscreen for the automated checks.  A separate xcb
capture script records the screenshots and scaling checks in
.rc16-live/acceptance/.
"""
import os
import shutil
import stat
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent
TEMP = tempfile.mkdtemp(prefix='aevora-rc16-acceptance-')
os.environ['XDG_DATA_HOME'] = TEMP + '/data'
os.environ['XDG_CONFIG_HOME'] = TEMP + '/config'
os.environ['XDG_CACHE_HOME'] = TEMP + '/cache'
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
from PyQt6.QtCore import QSettings, QStandardPaths, QTimer, QUrl, Qt
from PyQt6.QtWidgets import (QApplication, QMainWindow, QRadioButton, QPushButton,
                             QLineEdit, QLabel, QMessageBox, QListWidget)
QStandardPaths.writableLocation = staticmethod(lambda *a: TEMP)
app = QApplication(['AevoraRC16AcceptanceTest'])

import credential_store as cs
import passwords as pw
from vpn import VpnController, FlowLayout
from transfers import Transfers

print('=== downloads layout ===')
t = Transfers(None)
t.timer.stop()
t.vpn.timer.stop()
t.show()
t.vpn_dialog.show()
app.processEvents()
assert t.vpn_dialog.isVisible()
assert t.vpn_dialog.isAncestorOf(t.vpn), 'VPN panel must be in its own settings dialog'
assert not t.vpn_box.findChildren(type(t.vpn)), 'advanced panel must not be embedded in main Downloads'
assert t.vpn_summary.wordWrap() and t.option_note.wordWrap()
assert t.vpn.status_label.wordWrap() and t.vpn.riseup_label.wordWrap()
assert t.vpn_summary.text(), 'compact VPN status must update'
assert t.vpn.riseup_group.isVisibleTo(t.vpn_dialog)
assert not t.vpn.privado_group.isVisibleTo(t.vpn_dialog)
assert not t.vpn.privado_port.isVisibleTo(t.vpn_dialog)
assert not t.vpn.privado_port_label.isVisibleTo(t.vpn_dialog)
# Privado settings show the MCP port; Riseup never shows it.
index = t.vpn.backend_combo.findData('privado-app')
t.vpn.backend_combo.setCurrentIndex(index)
app.processEvents()
assert t.vpn.privado_group.isVisibleTo(t.vpn_dialog)
assert t.vpn.privado_port.isVisibleTo(t.vpn_dialog)
assert not t.vpn.riseup_group.isVisibleTo(t.vpn_dialog)
assert not t.vpn.wireguard_group.isVisibleTo(t.vpn_dialog)
t.vpn.backend_combo.setCurrentIndex(t.vpn.backend_combo.findData('riseup-app'))
app.processEvents()
assert t.vpn.riseup_group.isVisibleTo(t.vpn_dialog)
assert not t.vpn.privado_port.isVisibleTo(t.vpn_dialog)
# Narrow and scaled logical widths must wrap buttons and scroll vertically.
t.setMinimumWidth(200)
t.vpn_dialog.setMinimumWidth(200)
for width in (320, 460, 840):
    t.resize(width, 500)
    t.vpn_dialog.resize(width, 500)
    app.processEvents()
    time.sleep(0.05)
    app.processEvents()
    assert t.scroll.widgetResizable()
    assert t.scroll.verticalScrollBar().maximum() > 0
    for holder in t.content.findChildren(type(t.content)):
        layout = holder.layout()
        if not isinstance(layout, FlowLayout):
            continue
        buttons = [holder.layout().itemAt(i).widget() for i in range(holder.layout().count())]
        buttons = [b for b in buttons if b is not None and not b.isHidden()]
        for b in buttons:
            g = b.geometry()
            assert g.left() >= 0 and g.right() <= holder.width(), (width, b.text(), g, holder.width())
        for a in range(len(buttons)):
            for b in range(a + 1, len(buttons)):
                assert not buttons[a].geometry().intersects(buttons[b].geometry()), (
                    width, buttons[a].text(), buttons[b].text())
    assert t.vpn_dialog.width() <= width
    assert t.vpn_dialog.height() <= 500
assert t.vpn_dialog.scroll if hasattr(t.vpn_dialog, 'scroll') else True
# VPN settings dialog has its own scroll area around the panel.
sections = t.vpn_dialog.findChildren(__import__('PyQt6.QtWidgets', fromlist=['QScrollArea']).QScrollArea)
assert sections and sections[0].widget() is t.vpn
t.timer.stop(); t.vpn.timer.stop(); t.vpn_dialog.close(); t.close()

print('=== helper installer staging and errors ===')
STAGE = Path(TEMP) / 'fakebin'
STAGE.mkdir()
RECORD = Path(TEMP) / 'pkexec-record'
FAKE = STAGE / 'pkexec'
FAKE.write_text('''#!/bin/sh
printf '%s\\n' "$@" > "$FAKE_RECORD"
printf '%s\\n' "$PWD" > "$FAKE_RECORD.cwd"
printf '%s\\n' "$2" > "$FAKE_RECORD.script"
cat "$2" > "$FAKE_RECORD.staged" 2>/dev/null || true
ls "$(dirname "$2")" > "$FAKE_RECORD.files" 2>/dev/null || true
case "${FAKE_MODE:-ok}" in
  ok) exit 0 ;;
  cancel) echo "Error executing command as another user: Not authorized" >&2; exit 126 ;;
  execfail) echo "bash: permission denied" >&2; exit 126 ;;
  scriptfail) echo "Missing required tool: nft. Install nftables." >&2; exit 1 ;;
esac
''')
os.chmod(FAKE, 0o755)
os.environ['PATH'] = str(STAGE) + os.pathsep + os.environ.get('PATH', '')
os.environ['FAKE_RECORD'] = str(RECORD)
messages = []
controller = VpnController(None, settings=QSettings(str(Path(TEMP) / 'vpn.ini'), QSettings.Format.IniFormat))
controller._helper_install_error = lambda parent, title, text: messages.append(text)
orig_exec = QMessageBox.exec
QMessageBox.exec = lambda self: 0
try:
    exp1 = Path(TEMP) / 'installed-helper'; exp2 = Path(TEMP) / 'installed-worker'
    exp1.write_text('x'); exp2.write_text('y')
    os.environ['FAKE_MODE'] = 'ok'
    ok = controller._run_helper_installer(
        None, 'Test helper', 'install-aevora-riseup.sh',
        ['aevora-riseup-helper.py', 'aevora-vpn-worker.py', 'uninstall-aevora-riseup.sh'],
        [str(exp1), str(exp2)], 'installed')
    assert ok is True
    args = RECORD.read_text().splitlines()
    assert len(args) == 2 and Path(args[0]).name == 'bash', args
    staged_script = Path(args[1])
    assert staged_script.parent.name.startswith('aevora-install-'), staged_script
    assert RECORD.with_name('pkexec-record.cwd').read_text().strip() == str(staged_script.parent)
    assert RECORD.with_name('pkexec-record.staged').read_text() == (ROOT / 'vpn' / 'install-aevora-riseup.sh').read_text()
    staged_files = RECORD.with_name('pkexec-record.files').read_text().split()
    assert 'aevora-riseup-helper.py' in staged_files and 'aevora-vpn-worker.py' in staged_files, staged_files
    assert 'aevora-worker-runtime' in staged_files, staged_files
    assert not staged_script.parent.exists(), 'temporary staging folder must be removed'
    # The staged runtime must run its Python 3.12 and load bundled libtorrent.
    runtime_stage = Path(TEMP) / 'runtime-check'
    runtime_stage.mkdir()
    runtime_dir = controller._stage_worker_runtime(runtime_stage) / 'bin' / 'python3.12'
    runtime_app = runtime_dir.parent.parent / 'app'
    check = __import__('subprocess').run(
        [str(runtime_dir), '-I', '-S', '-B', '-c',
         'import sys; sys.path.insert(0, sys.argv[1]); import libtorrent; '
         'print(sys.version_info.major, sys.version_info.minor, libtorrent.__version__)', str(runtime_app)],
        capture_output=True, text=True, timeout=30)
    assert check.returncode == 0 and check.stdout.strip().startswith('3 12 '), (check.returncode, check.stdout, check.stderr)
    shutil.rmtree(runtime_stage, ignore_errors=True)
    # Cancelled or denied authorization is reported separately from a failed command.
    os.environ['FAKE_MODE'] = 'cancel'
    messages.clear()
    assert controller._run_helper_installer(
        None, 'Test helper', 'install-aevora-riseup.sh',
        ['aevora-riseup-helper.py', 'aevora-vpn-worker.py', 'uninstall-aevora-riseup.sh'],
        [str(exp1), str(exp2)], 'installed') is False
    assert 'cancelled or denied' in messages[-1] and 'No helper was installed' in messages[-1], messages
    os.environ['FAKE_MODE'] = 'execfail'
    messages.clear()
    assert controller._run_helper_installer(
        None, 'Test helper', 'install-aevora-riseup.sh',
        ['aevora-riseup-helper.py', 'aevora-vpn-worker.py', 'uninstall-aevora-riseup.sh'],
        [str(exp1), str(exp2)], 'installed') is False
    assert 'could not execute' in messages[-1] and 'permission denied' in messages[-1], messages
    os.environ['FAKE_MODE'] = 'scriptfail'
    messages.clear()
    assert controller._run_helper_installer(
        None, 'Test helper', 'install-aevora-riseup.sh',
        ['aevora-riseup-helper.py', 'aevora-vpn-worker.py', 'uninstall-aevora-riseup.sh'],
        [str(exp1), str(exp2)], 'installed') is False
    assert 'failed (code 1)' in messages[-1] and 'Missing required tool: nft' in messages[-1], messages
    # Missing expected installed files are not reported as success.
    os.environ['FAKE_MODE'] = 'ok'
    messages.clear()
    assert controller._run_helper_installer(
        None, 'Test helper', 'install-aevora-riseup.sh',
        ['aevora-riseup-helper.py', 'aevora-vpn-worker.py', 'uninstall-aevora-riseup.sh'],
        [str(Path(TEMP) / 'absent')], 'installed') is False
    assert 'missing' in messages[-1].lower(), messages
    # Helper detection requires an executable helper, worker script and worker runtime.
    hp = Path(TEMP) / 'detect-helper'
    wp = Path(TEMP) / 'detect-worker.py'
    py = Path(TEMP) / 'detect-python'
    ap = Path(TEMP) / 'detect-app'
    hp.write_text('#!/bin/sh\n'); os.chmod(hp, 0o755); wp.write_text('x')
    py.write_text('#!/bin/sh\n'); os.chmod(py, 0o755)
    (ap / 'libtorrent').mkdir(parents=True)
    (ap / 'libtorrent' / 'fixture.so').write_bytes(b'fixture')
    ctl2 = VpnController(None, helper_path=str(hp), worker_script=str(wp),
                         worker_python=str(py), app_dir=str(ap),
                         settings=QSettings(str(Path(TEMP) / 'vpn2.ini'), QSettings.Format.IniFormat))
    ctl2.riseup.helper_path = str(hp)
    assert ctl2.riseup_helper_installed() is True
    os.chmod(hp, 0o644)
    assert ctl2.riseup_helper_installed() is False
    os.chmod(hp, 0o755)
    # An old helper without the root-owned worker runtime is not reported installed.
    (ap / 'libtorrent' / 'fixture.so').unlink()
    assert ctl2.riseup_helper_installed() is False
finally:
    QMessageBox.exec = orig_exec

print('=== PIN vault graphical workflow ===')
# In-memory OS keyring stand-in: same API and 32-byte pepper semantics.
STORE = {}
def fake_available(path=None):
    return True
def fake_store(path, ident, secret):
    assert len(ident) == 32 and len(secret) == 32
    STORE[ident] = secret
def fake_load(path, ident):
    if ident not in STORE:
        raise OSError('PIN key is missing from the operating system credential store')
    return STORE[ident]
def fake_delete(path, ident):
    STORE.pop(ident, None)
orig_available, orig_store, orig_load, orig_delete = cs.available, cs.store, cs.load, cs.delete
cs.available = fake_available
cs.store = fake_store
cs.load = fake_load
cs.delete = fake_delete


class StubView:
    def url(self):
        return QUrl('https://example.org/login')


class Parent(QMainWindow):
    def __init__(self):
        super().__init__()
        self.v = StubView()
    def view(self):
        return self.v

parent = Parent()
VAULT = Path(TEMP) / 'passwords-v1.bin'


def drive_manage(actions, timeout=8.0):
    """Run pw.manage(parent) and let actions drive each modal state.
    actions is a list of (predicate, callback) steps. Returns when manage closes."""
    state = {'i': 0, 'notes': [], 'deadline': time.monotonic() + timeout}
    def tick():
        try:
            w = QApplication.activeModalWidget()
            if w is None:
                return
            if time.monotonic() > state['deadline']:
                state['notes'].append('timeout at step %d, dialog %r, buttons %r' % (
                    state['i'], w.windowTitle(), [b.text() for b in w.findChildren(QPushButton)]))
                w.reject(); w.close()
                return
            i = state['i']
            if i >= len(actions):
                state['notes'].append('unexpected dialog: %r' % (w.windowTitle(),))
                w.reject(); w.close()
                return
            pred, callback = actions[i]
            try:
                ready = pred(w)
            except Exception as exc:
                state['notes'].append('predicate error at step %d: %r' % (i, exc))
                ready = False
            if not ready:
                return
            state['i'] += 1
            state['deadline'] = time.monotonic() + timeout
            if os.environ.get('AEVORA_ACCEPTANCE_DEBUG'):
                print('  dialog step', i, repr(w.windowTitle()), [b.text() for b in w.findChildren(QPushButton)], flush=True)
            def run_callback(win=w, cb=callback, step=i):
                try:
                    cb(win)
                except Exception as exc:
                    state['notes'].append('callback error at step %d: %r' % (step, exc))
                    try:
                        win.reject(); win.close()
                    except RuntimeError:
                        pass
            QTimer.singleShot(0, run_callback)
        except RuntimeError:
            pass
    timer = QTimer()
    timer.setInterval(40)
    timer.timeout.connect(tick)
    timer.start()
    try:
        pw.manage(parent)
    finally:
        timer.stop()
    assert state['i'] >= len(actions), (state['i'], len(actions), state['notes'])


def button(w, text):
    for b in w.findChildren(QPushButton):
        if b.text() == text:
            return b
    raise AssertionError('button not found: %r in %r' % (text, [b.text() for b in w.findChildren(QPushButton)]))


def field_edits(w):
    return [e for e in w.findChildren(QLineEdit) if e.isVisible()]


def create_pin(w):
    assert any(r.text().startswith('PIN on this device') and r.isChecked() for r in w.findChildren(QRadioButton))
    edits = field_edits(w)
    assert len(edits) == 2
    edits[0].setText('1234'); edits[1].setText('1234')
    button(w, 'Create vault').click()


def unlocked_save(w):
    # Search, username, password fields.
    edits = field_edits(w)
    assert len(edits) >= 3, len(edits)
    edits[1].setText('alice'); edits[2].setText('secret-value')
    button(w, 'Save').click()


def lock(w):
    button(w, 'Lock').click()


drive_manage([
    (lambda w: button(w, 'Create vault') is not None, create_pin),
    (lambda w: button(w, 'Lock') is not None, unlocked_save),
    (lambda w: button(w, 'Lock') is not None and w.findChildren(QListWidget)[0].count() == 1, lock),
])
assert VAULT.exists()
raw = VAULT.read_bytes()
doc = pw.parse_v2(raw)
assert 'pin' in doc['wraps'] and b'1234' not in raw and b'secret-value' not in raw
rk, items, doc, used = pw.authenticate(raw, '1234', VAULT, mode='pin')
assert used == 'pin' and items == [['https://example.org', 'alice', 'secret-value']]
pw.clear_failures(VAULT)
try:
    pw.remove_pin_doc(doc)
    raise AssertionError('PIN-only vault must require a master password before removal')
except ValueError:
    pass

# Unlock with the PIN and verify the saved login survives. Then add a master
# password backup from the unlocked panel.
drive_manage([
    (lambda w: button(w, 'Unlock') is not None, lambda w: (field_edits(w)[0].setText('1234'), button(w, 'Unlock').click())),
    (lambda w: button(w, 'Lock') is not None and w.findChildren(QListWidget)[0].count() == 1 and
        'PIN — enabled on this device' in ' '.join(l.text() for l in w.findChildren(QLabel)),
     lambda w: (button(w, 'Add master password backup…').click())),
    (lambda w: w.windowTitle() == 'Confirm current unlock', lambda w: (field_edits(w)[0].setText('1234'), button(w, 'Continue').click())),
    (lambda w: w.windowTitle() == 'Add master password', lambda w: (field_edits(w)[0].setText('Long-Master-Password-2026!'), field_edits(w)[1].setText('Long-Master-Password-2026!'), button(w, 'Save').click())),
    (lambda w: button(w, 'Lock') is not None and 'Master password — set (backup)' in ' '.join(l.text() for l in w.findChildren(QLabel)), lock),
])
raw = VAULT.read_bytes()
rk, items, doc, used = pw.authenticate(raw, '1234', VAULT)
assert used == 'pin' and items == [['https://example.org', 'alice', 'secret-value']]
pw.clear_failures(VAULT)
rk, items, doc, used = pw.authenticate(raw, 'Long-Master-Password-2026!', VAULT)
assert used == 'password' and items == [['https://example.org', 'alice', 'secret-value']]

# Existing master-password vault: unlock, enable a 4-digit PIN, keep every
# saved login unchanged, change PIN, then unlock with the new PIN.
VAULT.unlink()
STORE.clear()
existing = [['https://example.org', 'alice', 'secret-value'],
            ['https://mail.example', 'bob', 'second-secret']]
doc0, rk0 = pw.make_doc(existing, password='Legacy-Master-Password-99!', path=VAULT)
pw.save_doc(VAULT, doc0)
drive_manage([
    (lambda w: 'set up a 4-digit PIN' in ' '.join(l.text() for l in w.findChildren(QLabel)) and
        'Master password' in ' '.join(l.text() for l in w.findChildren(QLabel)),
     lambda w: (field_edits(w)[0].setText('Legacy-Master-Password-99!'), button(w, 'Unlock').click())),
    (lambda w: button(w, 'Lock') is not None and w.findChildren(QListWidget)[0].count() == 2 and
        'PIN — not set' in ' '.join(l.text() for l in w.findChildren(QLabel)),
     lambda w: button(w, 'Set up 4-digit PIN…').click()),
    (lambda w: w.windowTitle() == 'Confirm current unlock',
     lambda w: (field_edits(w)[0].setText('Legacy-Master-Password-99!'), button(w, 'Continue').click())),
    (lambda w: w.windowTitle() == 'Set up 4-digit PIN unlock',
     lambda w: (field_edits(w)[0].setText('4321'), field_edits(w)[1].setText('4321'), button(w, 'Save').click())),
    (lambda w: button(w, 'Lock') is not None and
        'PIN — enabled on this device' in ' '.join(l.text() for l in w.findChildren(QLabel)) and
        button(w, 'Change PIN…') is not None and w.findChildren(QListWidget)[0].count() == 2,
     lock),
])
raw = VAULT.read_bytes()
doc1 = pw.parse_v2(raw)
assert set(doc1['wraps']) == {'password', 'pin'}
rk, items, doc, used = pw.authenticate(raw, '4321', VAULT)
assert used == 'pin' and items == existing
pw.clear_failures(VAULT)
# Change PIN through the unlocked UI.
drive_manage([
    (lambda w: button(w, 'Unlock') is not None and 'PIN or master password' in ' '.join(l.text() for l in w.findChildren(QLabel)),
     lambda w: (field_edits(w)[0].setText('4321'), button(w, 'Unlock').click())),
    (lambda w: button(w, 'Change PIN…') is not None, lambda w: button(w, 'Change PIN…').click()),
    (lambda w: w.windowTitle() == 'Confirm current unlock',
     lambda w: (field_edits(w)[0].setText('4321'), button(w, 'Continue').click())),
    (lambda w: w.windowTitle() == 'Change PIN unlock',
     lambda w: (field_edits(w)[0].setText('8765'), field_edits(w)[1].setText('8765'), button(w, 'Save').click())),
    (lambda w: button(w, 'Lock') is not None and w.findChildren(QListWidget)[0].count() == 2, lock),
])
raw = VAULT.read_bytes()
assert pw.authenticate(raw, '8765', VAULT, 'pin')[1] == existing
assert pw.authenticate(raw, 'Legacy-Master-Password-99!', VAULT, 'password')[1] == existing
pw.clear_failures(VAULT)
try:
    pw.authenticate(raw, '4321', VAULT, 'pin')
    raise AssertionError('old PIN still worked')
except pw.VaultError:
    pass
pw.clear_failures(VAULT)

# Without an OS keyring, the UI must not offer PIN protection and must keep
# the 14-character master-password rule.
VAULT.unlink(); STORE.clear()
cs.available = lambda path=None: False
cs.reason = lambda path=None: 'No secure system credential store was found.'
short = {'seen': False}
def try_short_pin(w):
    assert not w.findChildren(QRadioButton), 'PIN option must be hidden without keyring support'
    assert 'PIN unlock is unavailable' in ' '.join(l.text() for l in w.findChildren(QLabel))
    edits = field_edits(w)
    edits[0].setText('1234'); edits[1].setText('1234')
    button(w, 'Create vault').click()
    short['seen'] = True
def then_strong_password(w):
    assert button(w, 'Create vault') is not None
    assert not VAULT.exists(), 'short PIN must not create a vault without keyring support'
    edits = field_edits(w)
    edits[0].setText('Strong-Master-Password-2026!')
    edits[1].setText('Strong-Master-Password-2026!')
    button(w, 'Create vault').click()
drive_manage([
    (lambda w: button(w, 'Create vault') is not None and not short['seen'], try_short_pin),
    (lambda w: button(w, 'Create vault') is not None, then_strong_password),
    (lambda w: button(w, 'Lock') is not None, lock),
])
assert short['seen']
raw = VAULT.read_bytes()
doc2 = pw.parse_v2(raw)
assert set(doc2['wraps']) == {'password'} and 'pin' not in doc2['wraps']
assert pw.authenticate(raw, 'Strong-Master-Password-2026!', VAULT, 'password')[0]
pw.clear_failures(VAULT)

cs.available, cs.store, cs.load, cs.delete = orig_available, orig_store, orig_load, orig_delete
shutil.rmtree(TEMP, ignore_errors=True)
print('PASS downloads_layout_and_provider_separation')
print('PASS helper_installer_staging_and_error_messages')
print('PASS pin_vault_creation_unlock_backup_existing_upgrade_change')
print('PASS pin_unavailable_does_not_weaken_vault')
print('RC16 desktop acceptance tests passed')
