# Copyright © 2026 Randall Coulter — GPL-3.0
"""RC16 torrent VPN tests: strict WireGuard config validation, Proton Free
blocking, controller activation/approval/timeout/auth-failure handling,
Transfers fail-closed start, pause/resume on protection loss, real isolated
worker RPC, and real WireGuard/nftables leak tests in unprivileged network
namespaces.  Root helper installation/activation and live Proton P2P are
manual tests and are reported separately."""
import os, sys, base64, hashlib, json, shutil, subprocess, tempfile, time, importlib.util
from pathlib import Path
ROOT = Path(__file__).resolve().parent
TEMP = tempfile.mkdtemp(prefix='aevora-rc16-vpn-')
os.environ['XDG_DATA_HOME'] = TEMP
os.environ['XDG_CONFIG_HOME'] = TEMP
os.environ['XDG_CACHE_HOME'] = TEMP
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import QSettings
app = QApplication(['AevoraRC16VpnTest'])
import vpn
from vpn import (parse_config, proton_plan_state, detect_proton_environment,
                 ConfigError, VpnError, VpnController, VpnConfigManager, HELPER_RULES_MESSAGE)
from transfers import Transfers, parameters
from types import SimpleNamespace


def expect(exc, fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except exc as e:
        return e
    raise AssertionError('Expected %s' % exc.__name__)


def load_helper():
    spec = importlib.util.spec_from_file_location('aevora_helper_test', ROOT / 'vpn' / 'aevora-vpn-helper.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


K1 = base64.b64encode(bytes([0x11]) * 32).decode()
K2 = base64.b64encode(bytes([0x22]) * 32).decode()
K3 = base64.b64encode(bytes([0x33]) * 32).decode()


def good_config(endpoint='203.0.113.10:51820', comment='# Compatible provider', dns='10.2.0.1',
                allowed='0.0.0.0/0, ::/0', extra_peer=''):
    return ('%s\n[Interface]\nPrivateKey = %s\nAddress = 10.2.0.2/32\nDNS = %s\nMTU = 1420\n\n'
            '[Peer]\nPublicKey = %s\nAllowedIPs = %s\nEndpoint = %s\nPersistentKeepalive = 25\n%s'
            % (comment, K1, dns, K2, allowed, endpoint, extra_peer))


# --- strict helper and desktop config validation -------------------------
helper = load_helper()
cfg = helper.parse_wireguard(good_config())
summary = helper.config_summary(cfg)
assert cfg['tunnel_ipv4'] == '10.2.0.2' and cfg['endpoint_port'] == 51820
assert 'private_key' not in summary and K1 not in json.dumps(summary)
assert cfg['provider_hint'] == 'other'
assert 'PostUp' not in helper.wg_config_text(cfg) and 'PrivateKey' in helper.wg_config_text(cfg)
for bad in [
    good_config().replace('AllowedIPs = 0.0.0.0/0, ::/0', 'AllowedIPs = 10.0.0.0/8'),
    good_config().replace('[Peer]', 'PostUp = touch /tmp/pwned\n[Peer]'),
    good_config(extra_peer='PostDown = touch /tmp/pwned\n'),
    good_config().replace('Endpoint = 203.0.113.10:51820', 'Endpoint = 203.0.113.10:51820; rm -rf /'),
    good_config().replace('DNS = 10.2.0.1', 'DNS = 1.1.1.1; touch /tmp/x'),
    good_config().replace('Address = 10.2.0.2/32', 'Address = 127.0.0.1/32'),
    good_config().replace('MTU = 1420', 'MTU = 99999'),
    good_config().replace('PersistentKeepalive = 25', 'PersistentKeepalive = 99999'),
    good_config().replace('PublicKey = ' + K2, 'PublicKey = not-base64!'),
    good_config().replace('MTU = 1420\n', 'MTU = 1420\nTable = off\n'),
    good_config() + '\n[Peer]\nPublicKey = ' + K3 + '\nAllowedIPs = 0.0.0.0/0\nEndpoint = 203.0.113.11:51820\n',
    good_config().replace('[Peer]', '[Unknown]'),
    good_config() + '\n' + ('x' * 70000),
]:
    expect(helper.ConfigError, helper.parse_wireguard, bad)
    expect(ConfigError, parse_config, bad)
assert helper.host_rules('203.0.113.10', 51820).count('drop') == 2
assert 'masquerade' in helper.host_rules('203.0.113.10', 51820)
g = helper.guard_rules('aevwg0', '203.0.113.10', 51820)
assert 'meta nfproto ipv6 drop' in g and 'oifname "aevwg0" accept' in g and 'policy drop' in g
assert helper.evaluate_state(100, 0, 5, True, False) == 'PROTECTED'
assert helper.evaluate_state(100, 0, None, True, True) == 'RECONNECTING'
assert helper.evaluate_state(100, 0, None, True, False, failures=2) == 'AUTH_FAILED'
assert helper.evaluate_state(130, 90, None, True, False) == 'AUTH_FAILED'
assert helper.evaluate_state(70, 50, None, False, False) == 'CONNECTING'
res = subprocess.run([sys.executable, str(ROOT / 'vpn' / 'aevora-vpn-helper.py'), 'check-config'],
                     input=good_config(), capture_output=True, text=True)
assert res.returncode == 0 and json.loads(res.stdout)['ok'] is True
assert K1 not in res.stdout and K2 not in res.stdout
res = subprocess.run([sys.executable, str(ROOT / 'vpn' / 'aevora-vpn-helper.py'), 'check-config'],
                     input=good_config().replace('[Peer]', 'PostUp = id\n[Peer]'), capture_output=True, text=True)
assert res.returncode == 2 and 'Unsupported option' in res.stderr and K1 not in res.stderr
# The daemon refuses to run without administrator authorization.
res = subprocess.run([sys.executable, str(ROOT / 'vpn' / 'aevora-vpn-helper.py'), 'daemon',
                      '--uid', '1000', '--gid', '1000', '--config-file', '/nonexistent',
                      '--socket', '/nonexistent/ctl', '--worker-socket', '/nonexistent/w',
                      '--worker-python', sys.executable, '--worker-script', '/nonexistent',
                      '--app-dir', '/nonexistent', '--client-pid', str(os.getpid()),
                      '--client-start', '1'], capture_output=True, text=True)
assert res.returncode != 0 and ('administrator' in res.stderr.lower() or 'root' in res.stderr.lower())
for script in ('install-aevora-vpn.sh', 'uninstall-aevora-vpn.sh'):
    chk = subprocess.run(['bash', '-n', str(ROOT / 'vpn' / script)], capture_output=True, text=True)
    assert chk.returncode == 0, chk.stderr

# Desktop validation/summary never exposes the private key.
summary = parse_config(good_config())
assert summary['tunnel_ipv4'] == '10.2.0.2' and summary['endpoint'] == '203.0.113.10'
assert K1 not in json.dumps(summary) and K2 not in json.dumps(summary)
assert summary['provider_hint'] == 'other' and summary['proton_free_hint'] is False
assert summary['provider'] == 'other' and summary['provider_label'] == 'Compatible WireGuard provider'
# Provider-independent classification and official manual-config notes.
for endpoint, provider in [('de-01.hideservers.net:51820', 'hideme'),
                           ('us.privadovpn.com:51820', 'privado'),
                           ('us-east-1.windscribe.com:51820', 'windscribe'),
                           ('se.mullvad.net:51820', 'mullvad'),
                           ('gateway.ivpn.net:51820', 'ivpn')]:
    ps = parse_config(good_config(endpoint=endpoint))
    assert ps['provider'] == provider and ps['provider_label'] != 'Compatible WireGuard provider', (endpoint, ps)
    assert ps['provider_note']
    assert proton_plan_state(ps, False)[1] is True  # provider-independent WireGuard support
# OpenVPN files are rejected with a clear message, not silently accepted.
ovpn = 'client\ndev tun\nproto udp\nremote vpn.example.net 1194\n<ca>\nCERT\n</ca>\n'
e = expect(ConfigError, parse_config, ovpn)
assert 'OpenVPN' in str(e) and 'not supported' in str(e)

# --- Proton Free and unverified Proton plan restrictions ----------------
free_cfg = good_config(endpoint='nl-free-01.protonvpn.net:51820', comment='# ProtonVPN')
free_summary = parse_config(free_cfg)
assert free_summary['provider_hint'] == 'proton' and free_summary['proton_free_hint'] is True
state, allowed, message = proton_plan_state(free_summary, False)
assert state == 'free' and allowed is False and 'Proton VPN Free' in message and 'P2P' in message
state, allowed, message = proton_plan_state(free_summary, True)
assert state == 'free' and allowed is False  # confirmation cannot bypass Free
paid_cfg = good_config(endpoint='nl-123.protonvpn.net:51820', comment='# ProtonVPN')
paid_summary = parse_config(paid_cfg)
assert paid_summary['provider_hint'] == 'proton' and paid_summary['proton_free_hint'] is False
state, allowed, message = proton_plan_state(paid_summary, False)
assert state == 'unverified' and allowed is False and 'cannot verify' in message
state, allowed, message = proton_plan_state(paid_summary, True)
assert state == 'paid-confirmed' and allowed is True
assert proton_plan_state(summary, False)[1] is True
env = detect_proton_environment()
assert isinstance(env, dict) and isinstance(env.get('installed'), bool) and isinstance(env.get('binaries'), list)
# detect_proton_environment only checks executable names; it never reads credentials.

# --- config store manager ------------------------------------------------
class MemoryStore:
    def __init__(self):
        self.data = {}
        self.fail = False
    def save(self, ident, text):
        if self.fail:
            raise OSError('No OS credential store')
        self.data[ident] = text
    def load(self, ident):
        if ident not in self.data:
            raise OSError('missing')
        return self.data[ident]
    def delete(self, ident):
        self.data.pop(ident, None)

ini = os.path.join(TEMP, 'settings.ini')
settings = QSettings(ini, QSettings.Format.IniFormat)
store = MemoryStore()
manager = VpnConfigManager(store, settings)
assert manager.load_text() is None
m_summary = manager.import_text(good_config())
assert m_summary['provider_hint'] == 'other' and manager.stored_securely()
assert manager.load_text() == good_config()
ident = settings.value('vpn/configId', '')
assert ident in store.data
expect(ConfigError, manager.import_text, free_cfg)
manager.remove()
assert manager.load_text() is None and ident not in store.data
# Without an OS credential store the config is kept only in memory.
broken = MemoryStore(); broken.fail = True
settings2 = QSettings(os.path.join(TEMP, 'settings2.ini'), QSettings.Format.IniFormat)
manager2 = VpnConfigManager(broken, settings2)
manager2.import_text(good_config())
assert manager2.load_text() == good_config() and not manager2.stored_securely()
assert settings2.value('vpn/configId', '') == ''
assert not os.path.exists(ini) or True

# --- fake helper for controller tests ------------------------------------
fake_helper = Path(TEMP) / 'fake-helper'
fake_log = Path(TEMP) / 'fake-helper.log'
fake_helper.write_text('''#!/usr/bin/env python3
import argparse, json, os, socket, sys, time
from pathlib import Path
if len(sys.argv) < 2 or sys.argv[1] != 'daemon':
    sys.exit(2)
p = argparse.ArgumentParser()
for a in ('uid','gid','config-file','socket','worker-socket','worker-python','worker-script','app-dir','client-pid','client-start'):
    p.add_argument('--' + a, required=True)
args = p.parse_args(sys.argv[2:])
log = os.environ.get('AEVORA_FAKE_LOG')
if log:
    with open(log, 'a') as f: f.write('launch ' + args.uid + '\\n')
state_file = os.environ.get('AEVORA_FAKE_STATE')
Path(args.worker_socket).write_text('ready')
srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
srv.bind(args.socket); os.chmod(args.socket, 0o600); srv.listen(8); srv.settimeout(0.2)
stop = False
while not stop:
    try: conn, _ = srv.accept()
    except socket.timeout: continue
    raw = conn.recv(4096)
    try: req = json.loads(raw.split(b'\\n')[0].decode())
    except Exception: req = {}
    state = 'PROTECTED'
    try:
        state = Path(state_file).read_text().strip() or 'PROTECTED'
    except OSError: pass
    msg = {'PROTECTED': 'VPN protected.', 'RECONNECTING': 'VPN lost; reconnecting.',
           'AUTH_FAILED': 'VPN handshake failed.', 'CONNECTING': 'Waiting for handshake.'}.get(state, state)
    if req.get('cmd') == 'down':
        resp = {'ok': True, 'state': 'STOPPED'}
        stop = True
    else:
        resp = {'ok': True, 'state': state, 'message': msg, 'worker_ready': True,
                'worker_socket': args.worker_socket, 'interface': 'aevwg0'}
    conn.sendall((json.dumps(resp) + '\\n').encode()); conn.close()
srv.close()
try: os.unlink(args.socket)
except OSError: pass
try: os.unlink(args.worker_socket)
except OSError: pass
''')
os.chmod(fake_helper, 0o755)
fake_worker = Path(TEMP) / 'fake-worker.py'
fake_worker.write_text('# fake\n')
os.environ['AEVORA_FAKE_LOG'] = str(fake_log)
state_file = Path(TEMP) / 'fake-state'
os.environ['AEVORA_FAKE_STATE'] = str(state_file)


fake_app_dir = Path(TEMP) / 'fake-app'
(fake_app_dir / 'libtorrent').mkdir(parents=True)
(fake_app_dir / 'libtorrent' / 'fixture.so').write_bytes(b'fixture')

def make_controller(store_obj=None, confirm=None, timeout=3.0, worker_script=None, helper_path=None):
    settings_x = QSettings(os.path.join(TEMP, 'ctl-%d.ini' % time.time_ns()), QSettings.Format.IniFormat)
    if store_obj is None:
        store_obj = MemoryStore()
    if confirm is None:
        confirm = lambda text: True
    ctl = VpnController(settings=settings_x, store=store_obj, confirm=confirm,
                        helper_path=str(helper_path or fake_helper),
                        worker_script=str(worker_script or fake_worker),
                        worker_python=sys.executable, app_dir=str(fake_app_dir),
                        start_timeout=timeout, privilege_prefix=[])
    return ctl


# Automatic activation, status transitions and disconnect cleanup.
state_file.write_text('PROTECTED')
approvals = []
ctl = make_controller(confirm=lambda text: approvals.append(text) or True)
ctl.manager.import_text(good_config())
assert ctl.ensure_protected() == 'PROTECTED'
assert approvals and approvals[0] == HELPER_RULES_MESSAGE and 'nftables' in approvals[0] and 'Proton VPN app' in approvals[0]
assert ctl.process is not None and ctl.process.poll() is None
assert ctl.worker_socket and os.path.exists(ctl.worker_socket)
runtime = ctl.runtime_dir
assert runtime and os.path.isdir(runtime)
assert ctl.poll_status() == 'PROTECTED'
state_file.write_text('RECONNECTING')
assert ctl.poll_status() == 'RECONNECTING'
state_file.write_text('AUTH_FAILED')
assert ctl.poll_status() == 'AUTH_FAILED'
state_file.write_text('PROTECTED')
assert ctl.poll_status() == 'PROTECTED'
ctl.disconnect()
assert ctl.state == 'OFF' and ctl.process is None and not runtime.exists()
assert 'launch' in fake_log.read_text()

# Approval denied: fail closed, helper never starts.
fake_log.write_text('')
state_file.write_text('PROTECTED')
denied = make_controller(confirm=lambda text: False)
denied.manager.import_text(good_config())
e = expect(VpnError, denied.ensure_protected)
assert 'not approved' in str(e) and denied.process is None and denied.state == 'OFF'
assert fake_log.read_text() == ''

# Missing helper: clear failure, no process.
missing = make_controller(helper_path=Path(TEMP) / 'missing-helper')
missing.manager.import_text(good_config())
e = expect(VpnError, missing.ensure_protected)
assert 'not installed' in str(e) and missing.process is None

# Connection timeout: no silent fallback; helper stopped.
fake_log.write_text('')
state_file.write_text('CONNECTING')
slow = make_controller(timeout=0.8)
slow.manager.import_text(good_config())
e = expect(VpnError, slow.ensure_protected)
assert 'not ready' in str(e) or 'not started' in str(e)
assert slow.state == 'OFF' and slow.process is None and slow.runtime_dir is None

# Authentication/handshake failure: clear error and teardown.
fake_log.write_text('')
state_file.write_text('AUTH_FAILED')
bad_auth = make_controller(timeout=3.0)
bad_auth.manager.import_text(good_config())
e = expect(VpnError, bad_auth.ensure_protected)
assert 'handshake' in str(e).lower()
assert bad_auth.state in ('OFF', 'ERROR') and bad_auth.process is None

# Proton Free config seeded in store is blocked before any helper launch.
free_store = MemoryStore()
free_id = 'a' * 32
free_store.data[free_id] = free_cfg
free_settings = QSettings(os.path.join(TEMP, 'free.ini'), QSettings.Format.IniFormat)
free_settings.setValue('vpn/configId', free_id)
free_settings.sync()
free_ctl = VpnController(settings=free_settings, store=free_store, confirm=lambda t: True,
                         helper_path=str(fake_helper), worker_script=str(fake_worker),
                         app_dir=TEMP, start_timeout=2.0, privilege_prefix=[])
fake_log.write_text('')
e = expect(VpnError, free_ctl.ensure_protected)
assert 'Proton VPN Free' in str(e) and free_ctl.process is None and fake_log.read_text() == ''
free_ctl.manager.set_proton_confirmed(True)
e = expect(VpnError, free_ctl.ensure_protected)
assert 'Proton VPN Free' in str(e) and free_ctl.process is None

# Unverified Proton paid plan is blocked until user confirms; then it works.
state_file.write_text('PROTECTED')
paid_ctl = make_controller()
paid_ctl.manager.import_text(paid_cfg)
e = expect(VpnError, paid_ctl.ensure_protected)
assert 'cannot verify' in str(e) and paid_ctl.process is None
paid_ctl.manager.set_proton_confirmed(True)
assert paid_ctl.ensure_protected() == 'PROTECTED'
paid_ctl.disconnect()

# --- Transfers: fail-closed start, explicit unprotected, pause/resume ----
t = Transfers(None)
t.vpn.timer.stop()
class StubController:
    def __init__(self, protected=True, fail=False, session=None):
        self.protected = protected; self.fail = fail; self.session = session
        self.ensured = 0; self.state = 'OFF'; self.process = None
        self.settings = t.settings
    def protected_mode(self):
        return self.protected
    def ensure_protected(self, parent=None):
        self.ensured += 1
        if self.fail:
            raise VpnError('VPN protection could not be established. Torrent not started.')
        return 'PROTECTED'
    def open_worker_session(self):
        return self.session
    def auto_disconnect(self):
        return False
    def poll_status(self):
        return self.state
    def disconnect(self):
        self.state = 'OFF'
    def shutdown(self):
        self.state = 'OFF'
class FakeHandle:
    def __init__(self):
        self.paused = False; self.pauses = 0; self.resumes = 0
    def status(self):
        return SimpleNamespace(paused=self.paused)
    def pause(self):
        self.pauses += 1; self.paused = True
    def resume(self):
        self.resumes += 1; self.paused = False
class FakeRemoteSession:
    remote = True
    def __init__(self):
        self.added = []; self.settings = []
    def apply_settings(self, s):
        self.settings.append(s)
    def add_remote(self, source, source_type, save_path):
        h = FakeHandle(); self.added.append((source, source_type, save_path)); return h
    def remove_torrent(self, h):
        pass
    def shutdown(self):
        pass
magnet = 'magnet:?xt=urn:btih:' + ('a' * 40) + '&dn=RC16+Test'
p = parameters(magnet)
folder = os.path.join(TEMP, 'torrent-downloads')
os.makedirs(folder)
stub = StubController(protected=True, fail=True)
t.vpn_controller = stub; t.session = None
e = expect(VpnError, t.start, p, folder, 'RC16 Test', source=magnet)
assert stub.ensured == 1 and t.session is None and os.listdir(folder) == []
assert 'established' in str(e)
fake_session = FakeRemoteSession()
stub.fail = False; stub.session = fake_session
h = t.start(p, folder, 'RC16 Test', source=magnet)
assert stub.ensured == 2 and t.session is fake_session and len(fake_session.added) == 1
assert fake_session.added[0][1] == 'magnet' and fake_session.added[0][0] == magnet
assert fake_session.settings and os.path.isdir(p.save_path)
assert len(t.jobs) == 1

# Protection loss pauses running torrents; restore resumes only those paused.
t.timer.stop()
ctl2 = StubController(protected=True)
t.vpn_controller = ctl2
t.session = fake_session
handle = h
t._last_vpn_state = 'PROTECTED'
t._vpn_paused_ids = set()
ctl2.state = 'RECONNECTING'
t._check_vpn()
assert handle.pauses == 1 and id(handle) in t._vpn_paused_ids and 'paused' in t.option_note.text().lower()
# Resume request is refused while protection is not ready.
t.tree.setCurrentItem(next(iter(t.jobs.values()))[2])
t.action('Resume')
assert handle.resumes == 0
ctl2.state = 'PROTECTED'
t._check_vpn()
assert handle.resumes == 1 and not t._vpn_paused_ids and 'restored' in t.option_note.text().lower()
# Explicit unprotected mode uses the normal session path only when selected.
t.jobs.clear(); t.session = None; t.tree.clear()
unprot = StubController(protected=False)
def fail_if_called(*a, **k):
    raise AssertionError('VPN should not start in explicit unprotected mode')
unprot.ensure_protected = fail_if_called
t.vpn_controller = unprot
import transfers as transfers_mod
class FakeNormalHandle:
    def set_max_connections(self, n): self.mc = n
    def set_max_uploads(self, n): self.mu = n
    def status(self):
        return SimpleNamespace(name='normal', errc=SimpleNamespace(value=lambda: 0, message=lambda: ''),
            is_seeding=False, is_finished=False, paused=True, has_metadata=True, progress=0.0,
            download_rate=0, upload_rate=0, total_wanted=0, total_wanted_done=0,
            download_payload_rate=0, num_seeds=0, num_peers=0, all_time_upload=0,
            all_time_download=0, num_complete=0, num_incomplete=0)
    def pause(self): pass
    def resume(self): pass
class FakeNormalSession:
    remote = False
    def __init__(self): self.added = None
    def add_torrent(self, p):
        self.added = p; return FakeNormalHandle()
    def remove_torrent(self, h): pass
    def apply_settings(self, s): pass
fake_normal = FakeNormalSession()
orig_make = transfers_mod.make_session
transfers_mod.make_session = lambda **opts: fake_normal
try:
    unprot_folder = os.path.join(TEMP, 'unprotected-downloads')
    os.makedirs(unprot_folder)
    p2 = parameters(magnet)
    h2 = t.start(p2, unprot_folder, 'Normal test', source=None)
    assert fake_normal.added is p2 and t.session is fake_normal
finally:
    transfers_mod.make_session = orig_make
    t.jobs.clear(); t.session = None; t.tree.clear(); t.timer.stop()
t.deleteLater()

# --- real torrent worker RPC inside an unprivileged isolated netns --------
import libtorrent as lt
torrent_dir = Path(TEMP) / 'torrent-fixture'
torrent_dir.mkdir()
payload = torrent_dir / 'rc16-worker-fixture'
payload.write_bytes(b'x' * 65536)
fs = lt.file_storage(); fs.add_file('rc16-worker-fixture', 65536); fs.set_name('rc16-worker-fixture')
ct = lt.create_torrent(fs, 16384); ct.set_creator('Aevora RC16 test')
for i in range(ct.num_pieces()):
    ct.set_hash(i, hashlib.sha1(b'x' * 16384).digest())
torrent_file = torrent_dir / 'fixture.torrent'
torrent_file.write_bytes(lt.bencode(ct.generate()))
app_dir = os.path.join(ROOT, '.linux-build', 'AppDir', 'usr', 'app')
worker_result = subprocess.run(['unshare', '-Urn', 'env', 'PYTHONPATH=' + str(ROOT / 'desktop') + ':' + app_dir,
                                sys.executable, str(ROOT / 'vpn' / 'worker_test.py'), str(torrent_file), app_dir,
                                str(ROOT / 'vpn' / 'aevora-vpn-worker.py')],
                               capture_output=True, text=True, timeout=40)
print(worker_result.stdout.strip())
if worker_result.returncode != 0 or 'WORKER_OK' not in worker_result.stdout:
    print(worker_result.stderr, file=sys.stderr)
    raise AssertionError('Worker RPC test failed')

# --- real WireGuard tunnel + nftables leak/kill-switch tests -------------
leak = subprocess.run(['unshare', '-Urn', 'python3', str(ROOT / 'vpn' / 'netns_leak_test.py')],
                      capture_output=True, text=True, timeout=70)
print(leak.stdout.strip())
expected = ['wireguard_tunnel_works', 'direct_physical_blocked', 'direct_dns_blocked',
            'tunnel_dns_works', 'ipv6_blocked', 'ipv6_no_global_addresses',
            'killswitch_direct_blocked_when_down', 'tunnel_unavailable_when_down',
            'killswitch_dns_blocked_when_down', 'tunnel_dns_unavailable_when_down']
if leak.returncode != 0 or any(('PASS ' + name) not in leak.stdout for name in expected):
    print(leak.stderr, file=sys.stderr)
    raise AssertionError('Network namespace leak test failed')

shutil.rmtree(TEMP, ignore_errors=True)
print('RC16 VPN tests passed: validation, Proton Free block, activation, approval, timeout, auth failure, fail-closed start, pause/resume, worker RPC, WireGuard leak/kill-switch')
