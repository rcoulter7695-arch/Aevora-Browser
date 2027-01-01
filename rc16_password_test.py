# Copyright © 2026 Randall Coulter — GPL-3.0
"""RC16 password vault tests: PIN security, throttling, password change,
migration from RC15, rotation/removal and session lock helpers."""
import os, tempfile, time, shutil
from pathlib import Path
TEMP = tempfile.mkdtemp(prefix='aevora-rc16-pw-')
os.environ['XDG_DATA_HOME'] = TEMP
os.environ['XDG_CONFIG_HOME'] = TEMP
os.environ['XDG_CACHE_HOME'] = TEMP
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
from PyQt6.QtCore import QSettings, QStandardPaths, QSaveFile, QIODevice
from PyQt6.QtWidgets import QApplication
QStandardPaths.writableLocation = staticmethod(lambda *a: TEMP + '/data')
app = QApplication(['AevoraRC16PasswordTest'])
import passwords as pw
import credential_store as cs

# In-memory stand-in for the OS credential store.  A copied vault without the
# matching pepper entry cannot unlock with a PIN.
FAKE = {}
def fake_store(path, ident, secret):
    assert len(secret) == 32 and len(ident) == 32
    FAKE[ident] = secret
def fake_load(path, ident):
    if ident not in FAKE:
        raise OSError('PIN key is missing from the operating system credential store')
    return FAKE[ident]
def fake_delete(path, ident):
    FAKE.pop(ident, None)
cs.available = lambda path=None: True
cs.store = fake_store
cs.load = fake_load
cs.delete = fake_delete


def expect(exc, fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except exc:
        return
    raise AssertionError('Expected %s' % exc.__name__)


# --- RC15 legacy vault migration -----------------------------------------
legacy_path = Path(TEMP) / 'passwords-v1.bin'
legacy_path.parent.mkdir(parents=True, exist_ok=True)
legacy_pw = 'Legacy-Passphrase-9843!'
items = [['https://example.org', 'alice', 'secret-value'],
         ['https://mail.example', 'bob', 'second-secret']]
salt = os.urandom(16)
legacy_key = pw.derive(legacy_pw, salt)
legacy_raw = pw.seal(legacy_key, salt, items)
legacy_path.write_bytes(legacy_raw)
assert not pw.is_v2(legacy_raw)
rk, out, doc, used = pw.authenticate(legacy_raw, legacy_pw, legacy_path)
assert used == 'legacy' and doc is None and out == items
# Exact migration path used by the UI: atomic QSaveFile after successful unlock.
new_doc, new_rk = pw.make_doc(out, password=legacy_pw, path=legacy_path)
pw.save_doc(legacy_path, new_doc)
raw_v2 = legacy_path.read_bytes()
assert pw.is_v2(raw_v2) and b'secret-value' not in raw_v2
rk2, out2, doc2, used2 = pw.authenticate(raw_v2, legacy_pw, legacy_path)
assert used2 == 'password' and out2 == items and rk2 == new_rk
expect(pw.VaultError, pw.authenticate, raw_v2, 'wrong-password', legacy_path)

# Failed migration leaves the original RC15 file untouched.
ro_dir = Path(TEMP) / 'readonly'
ro_dir.mkdir()
ro_path = ro_dir / 'passwords-v1.bin'
ro_path.write_bytes(legacy_raw)
os.chmod(ro_dir, 0o500)
try:
    doc_ro, rk_ro = pw.make_doc(items, password=legacy_pw, path=ro_path)
    expect(OSError, pw.save_doc, ro_path, doc_ro)
    assert ro_path.read_bytes() == legacy_raw
finally:
    os.chmod(ro_dir, 0o700)

# --- master password change keeps data and wraps intact ------------------
new_pw = 'Changed-Passphrase-2026!'
changed = pw.set_password_doc(doc2, rk2, new_pw)
pw.save_doc(legacy_path, changed)
expect(pw.VaultError, pw.authenticate, legacy_path.read_bytes(), legacy_pw, legacy_path)
pw.clear_failures(legacy_path)
rk3, out3, doc3, used3 = pw.authenticate(legacy_path.read_bytes(), new_pw, legacy_path)
assert used3 == 'password' and out3 == items and doc3['wraps'].keys() == {'password'}

# --- PIN security, copied vault, rotation and removal --------------------
pin_path = Path(TEMP) / 'pin-vault' / 'passwords-v1.bin'
pin_path.parent.mkdir()
pin_doc, pin_rk = pw.make_doc(items, password=new_pw, pin='1234', path=pin_path)
pw.save_doc(pin_path, pin_doc)
pin_raw = pin_path.read_bytes()
assert b'1234' not in pin_raw and 'pin' in pin_doc['wraps']
pw.clear_failures(pin_path)
rk4, out4, doc4, used4 = pw.authenticate(pin_raw, '1234', pin_path, mode='pin')
assert used4 == 'pin' and out4 == items
pw.clear_failures(pin_path)
expect(pw.VaultError, pw.authenticate, pin_raw, '9999', pin_path, 'pin')
pw.clear_failures(pin_path)
# A copied vault without the OS pepper cannot be brute-forced with its PIN.
copied = Path(TEMP) / 'copied-vault.bin'
copied.write_bytes(pin_raw)
FAKE.clear()
expect(pw.MissingKey, pw.unlock_raw, pin_raw, '1234', copied, 'pin')
# Create a fresh vault with a known pepper for rotation tests.
FAKE.clear()
pin_doc, pin_rk = pw.make_doc(items, password=new_pw, pin='1234', path=pin_path)
pw.save_doc(pin_path, pin_doc)
old_pepper_id = pin_doc['wraps']['pin']['pepper_id']
rotated, new_pepper_id = pw.set_pin_doc(pin_doc, pin_rk, '5678', pin_path)
pw.save_doc(pin_path, rotated)
cs.delete(pin_path, old_pepper_id)
pw.clear_failures(pin_path)
expect(pw.VaultError, pw.authenticate, pin_path.read_bytes(), '1234', pin_path, 'pin')
pw.clear_failures(pin_path)
assert pw.authenticate(pin_path.read_bytes(), '5678', pin_path, 'pin')[3] == 'pin'
assert pw.authenticate(pin_path.read_bytes(), new_pw, pin_path, 'password')[3] == 'password'
removed, removed_pepper = pw.remove_pin_doc(rotated)
pw.save_doc(pin_path, removed)
assert 'pin' not in removed['wraps'] and 'password' in removed['wraps']
assert pw.authenticate(pin_path.read_bytes(), new_pw, pin_path)[3] == 'password'
expect(pw.VaultError, pw.authenticate, pin_path.read_bytes(), '5678', pin_path, 'pin')
# PIN-only vault requires a master password before removing the PIN.
pin_only, _ = pw.make_doc(items, pin='abcd', path=pin_path)
expect(ValueError, pw.remove_pin_doc, pin_only)
expect(ValueError, pw.check_pin, '123')
expect(ValueError, pw.check_pin, '1' * 65)
pw.check_pin('1234')
pw.check_pin('a 4-char code')

# --- attempt protection ---------------------------------------------------
# Five failures lock a path; correct secret is refused until the lock expires.
attack_path = Path(TEMP) / 'attack-vault.bin'
attack_doc, _attack_rk = pw.make_doc(items, password=new_pw, pin='1234', path=Path(TEMP) / 'attack-store')
attack_raw = pw.serialize_doc(attack_doc)
for i in range(5):
    expect(pw.VaultError, pw.authenticate, attack_raw, '0000', attack_path, 'pin')
assert pw.locked_for(attack_path) > 0
expect(pw.Locked, pw.authenticate, attack_raw, '1234', attack_path, 'pin')
pw.clear_failures(attack_path)
assert pw.locked_for(attack_path) == 0
assert pw.failure_delay(4) == 0 and pw.failure_delay(5) == 30
assert pw.failure_delay(8) == 60 and pw.failure_delay(11) == 120 and pw.failure_delay(14) == 300

# --- session/auto-lock helpers -------------------------------------------
QSettings('Aegis', 'Browser').setValue('vaultAutoLock', 300)
assert pw._autolock_seconds() == 300
QSettings('Aegis', 'Browser').setValue('vaultAutoLock', 7)
assert pw._autolock_seconds() == 120
pw._SESSION['x'] = {'key': b'k'}
pw.lock_all()
assert pw._SESSION == {}

shutil.rmtree(TEMP, ignore_errors=True)
pw._SESSION.clear()
print('RC16 password tests passed: migration, password change, PIN pepper, throttling, rotation, removal, auto-lock helpers')
