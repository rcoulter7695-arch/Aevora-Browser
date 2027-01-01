# Copyright © 2026 Randall Coulter — GPL-3.0
"""RC16 production isolated RiseupVPN controller/helper tests.

These tests use a fake control socket handler, fake RiseupVPN API client,
fake launch process and injected detection.  They verify fail-closed behavior,
the isolated-worker Transfers path, helper command validation, reconnect
rebinding calls and static helper safety.  The live namespace test is run
separately with administrator approval and is reported in RC16-TEST-REPORT.md.
"""
import importlib.util
import os
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent
TEMP = tempfile.mkdtemp(prefix='aevora-rc16-isolated-')
os.environ['XDG_DATA_HOME'] = TEMP
os.environ['XDG_CONFIG_HOME'] = TEMP
os.environ['XDG_CACHE_HOME'] = TEMP
os.environ['XDG_RUNTIME_DIR'] = TEMP
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import QSettings
app = QApplication(['AevoraRC16IsolatedTest'])
from riseup_app import (RiseupIsolatedController, RiseupAppError, RISEUP_ISOLATED_HOST,
                        RISEUP_ISOLATED_HELPER, RISEUP_DOWNLOAD_URLS,
                        GatewayProfile, discover_riseup_gateways, is_excluded_location,
                        parse_location_list, DEFAULT_PREFERRED_LOCATIONS,
                        DEFAULT_EXCLUDED_LOCATIONS)
import vpn as vpn_mod
from vpn import VpnController, VpnError
from transfers import Transfers, parameters


def expect(exc, fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except exc as error:
        return error
    raise AssertionError('Expected %s' % exc.__name__)


def settings_file(name):
    return QSettings(os.path.join(TEMP, name + '.ini'), QSettings.Format.IniFormat)


EXE = Path(TEMP) / 'riseup-vpn'
EXE.write_text('#!/bin/sh\nexit 0\n')
os.chmod(EXE, 0o755)
HELPER = Path(TEMP) / 'aevora-riseup-helper'
HELPER.write_text('#!/bin/sh\nexit 0\n')
os.chmod(HELPER, 0o755)
WORKER = Path(TEMP) / 'aevora-vpn-worker.py'
WORKER.write_text('# fake worker\n')
APPDIR = Path(TEMP) / 'app'
APPDIR.mkdir()
(APPDIR / 'libtorrent').mkdir()
(APPDIR / 'libtorrent' / 'fixture.so').write_bytes(b'fixture')


def detect_linux(installed=True, running=False):
    def detect(platform):
        return {
            'platform': platform,
            'app_supported': True,
            'installed': installed,
            'path': str(EXE) if installed else '',
            'running': running,
            'pids': [99] if running else [],
            'api_port': None,
            'official_control': 'web-api',
            'control_available': installed,
            'download_url': RISEUP_DOWNLOAD_URLS['linux'],
            'note': 'test detection',
            'manual_only': False,
        }
    return detect


class FakeProc:
    def __init__(self):
        self.returncode = None
        self.terminated = False
        self.killed = False

    def poll(self):
        return self.returncode

    def terminate(self):
        self.terminated = True
        if self.returncode is None:
            self.returncode = -15

    def kill(self):
        self.killed = True
        self.returncode = -9

    def wait(self, timeout=None):
        return self.returncode


class FakeControl:
    def __init__(self):
        self.calls = []
        self.tunnel_up = True
        self.tunnel_ip = '10.42.0.197'
        self.worker_ready = False
        self.vpn_alive = True
        self.relay_alive = True
        self.fail_worker = False
        self.fail_launch = False
        self.fail_lock = False
        self.quit_calls = 0
        self.start_worker_calls = 0

    def __call__(self, request, timeout):
        cmd = request.get('cmd')
        self.calls.append(cmd)
        if cmd == 'status':
            return {'ok': True, 'state': {
                'namespace': 'aevora-riseup', 'relay_host': RISEUP_ISOLATED_HOST,
                'relay_port': 49000, 'api_port': 45000,
                'worker_socket': '/run/aevora-riseup/user/worker.sock' if self.worker_ready else '',
                'worker_ready': self.worker_ready,
                'tunnel': 'tun0' if self.tunnel_up else '',
                'tunnel_ip': self.tunnel_ip if self.tunnel_up else '',
                'dns_locked': False,
                'pids_alive': {'vpn': self.vpn_alive, 'relay': self.relay_alive,
                               'worker': self.worker_ready}}}
        if cmd == 'relay-start':
            self.relay_alive = True
            return {'ok': True, 'host': RISEUP_ISOLATED_HOST, 'port': 49000}
        if cmd == 'launch-vpn':
            if self.fail_launch:
                return {'ok': False, 'error': 'test launch failure'}
            self.vpn_alive = True
            return {'ok': True, 'pid': 1234}
        if cmd == 'lock-dns':
            if self.fail_lock:
                return {'ok': False, 'error': 'test lock failure'}
            return {'ok': True, 'dns_locked': True}
        if cmd == 'start-worker':
            self.start_worker_calls += 1
            if not self.tunnel_up:
                return {'ok': False, 'error': 'No active VPN tunnel was found inside the isolated namespace.'}
            if self.fail_worker:
                return {'ok': False, 'error': 'test worker failure'}
            self.worker_ready = True
            return {'ok': True, 'pid': 5678, 'socket': '/run/aevora-riseup/user/worker.sock',
                    'tunnel_ip': self.tunnel_ip}
        if cmd == 'cleanup-stale-tun':
            return {'ok': True, 'removed': []}
        if cmd in ('quit', 'cleanup'):
            self.quit_calls += 1
            return {'ok': True}
        return {'ok': False, 'error': 'unsupported'}


FAKE_LOCATION_HOSTS = {
    'Miami': 'vpn22-mia', 'Montreal': 'vpn10-mtl', 'New York City': 'vpn11-nyc',
    'Seattle': 'vpn14-sea', 'Amsterdam': 'vpn01-ams', 'Paris': 'vpn02-par',
    'California': 'vpn03-sfo', 'San Francisco': 'vpn04-sfo',
}


def fake_discovery(include_california=True):
    locations = {
        'Miami': {'country_code': 'US', 'state': 'FL'},
        'Montreal': {'country_code': 'CA', 'state': 'QC'},
        'New York City': {'country_code': 'US', 'state': 'NY'},
        'Seattle': {'country_code': 'US', 'state': 'WA'},
        'Amsterdam': {'country_code': 'NL', 'state': ''},
        'Paris': {'country_code': 'FR', 'state': ''},
    }
    gateways = []
    for label, host in FAKE_LOCATION_HOSTS.items():
        if label == 'California' and not include_california:
            continue
        if label in ('San Francisco',):
            continue
        ip = '198.51.100.%d' % (len(gateways) + 10)
        if label == 'Miami':
            locations[label] = {'country_code': 'US', 'state': 'FL'}
            ip = '89.187.173.169'
        elif label == 'Montreal':
            ip = '199.58.83.11'
        elif label == 'California':
            locations[label] = {'country_code': 'US', 'state': 'CA'}
            host = 'vpn03-sfo'
        gateways.append({'host': host, 'ip': ip, 'location': label,
                         'country_code': locations.get(label, {}).get('country_code', ''),
                         'state': locations.get(label, {}).get('state', ''),
                         'ports': [443, 1194], 'transports': ['openvpn']})
    return {'locations': locations, 'gateways': gateways, 'fetched_at': time.time(),
            'source': 'fixture'}


class FakeApiClient:
    def __init__(self, control, status='off', connect_works=True, restore_tunnel=False):
        self.control = control
        self.api_state = status
        self.connect_works = connect_works
        self.restore_tunnel = restore_tunnel
        self.start_calls = 0
        self.stop_calls = 0
        self.set_calls = []
        self.current_location = 'Miami'
        self.host = RISEUP_ISOLATED_HOST
        self.forced_host = None
        self.locations = FAKE_LOCATION_HOSTS

    def status(self):
        return self.api_state

    def start(self):
        self.start_calls += 1
        if self.connect_works:
            self.api_state = 'on'
            if self.restore_tunnel:
                self.control.tunnel_up = True

    def set_location(self, label, timeout=None):
        self.set_calls.append(label)
        self.current_location = label
        self.forced_host = None
        if self.connect_works:
            self.api_state = 'on'
            if self.restore_tunnel:
                self.control.tunnel_up = True

    def current_gateway(self, timeout=None):
        if self.forced_host is not None:
            return self.forced_host
        return self.locations.get(self.current_location, 'vpn22-mia')

    def location_list(self, timeout=None):
        return {name: 1.0 for name in self.locations}

    def stop(self):
        self.stop_calls += 1
        self.api_state = 'off'

    def quit(self):
        self.api_state = 'off'


def make_controller(name='ctl', control=None, proc=None, client=None, detect=None, **kwargs):
    control = control or FakeControl()
    proc = proc or FakeProc()
    launched = []
    client = client or FakeApiClient(control)

    def launch(command):
        launched.append(list(command))
        return proc

    def factory(**kw):
        return client

    defaults = dict(settings=settings_file(name), platform='linux', helper_path=str(HELPER),
                    worker_script=str(WORKER), worker_python=sys.executable, app_dir=str(APPDIR),
                    privilege_prefix=[], detect_fn=detect or detect_linux(),
                    control_fn=control, launch_fn=launch, client_factory=factory,
                    readiness_fn=lambda: True, launch_timeout=1.0, connect_timeout=1.0,
                    client_timeout=0.5, setup_timeout=1.0, port_picker=None,
                    gateway_fetcher=fake_discovery,
                    server_memory_path=os.path.join(TEMP, name + '-vpn-servers.json'))
    defaults.update(kwargs)
    ctl = RiseupIsolatedController(**defaults)
    return ctl, control, proc, launched, client


# --- static helper and installer safety ------------------------------------
helper_src = (ROOT / 'vpn' / 'aevora-riseup-helper.py').read_text()
assert "NETNS = 'aevora-riseup'" in helper_src
assert "HOST_TABLE = 'aevora_riseup'" in helper_src and "GUARD_TABLE = 'aevora_riseup_guard'" in helper_src
assert 'PKEXEC_UID' in helper_src and 'peer uid mismatch' in helper_src
assert "'-u', '-I', '-S', '-B'" in helper_src
assert 'must be owned by root' in helper_src and 'must not be writable by group or other users' in helper_src
assert 'shell=True' not in helper_src and 'os.system' not in helper_src
assert '0.0.0.0' not in helper_src
for script in ('install-aevora-riseup.sh', 'uninstall-aevora-riseup.sh'):
    chk = subprocess.run(['bash', '-n', str(ROOT / 'vpn' / script)], capture_output=True, text=True)
    assert chk.returncode == 0, chk.stderr
res = subprocess.run([sys.executable, str(ROOT / 'vpn' / 'aevora-riseup-helper.py'), 'daemon',
                      '--uid', str(os.getuid()), '--gid', str(os.getgid()),
                      '--api-port', '45000', '--relay-port', '49000',
                      '--env-file', '/nonexistent', '--worker-python', sys.executable,
                      '--worker-script', '/nonexistent', '--app-dir', '/nonexistent',
                      '--client-pid', str(os.getpid()), '--client-start', '1'],
                     capture_output=True, text=True)
assert res.returncode != 0 and ('root' in (res.stderr + res.stdout).lower() or 'administrator' in (res.stderr + res.stdout).lower())
res = subprocess.run([sys.executable, str(ROOT / 'vpn' / 'aevora-riseup-helper.py'), 'down'],
                     capture_output=True, text=True)
assert res.returncode != 0
spec = importlib.util.spec_from_file_location('aevora_riseup_helper_test', ROOT / 'vpn' / 'aevora-riseup-helper.py')
helper_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper_mod)
assert helper_mod.host_rules('abc', ['1.2.3.4'], ['5.6.7.8'], [443], ['9.9.9.9'], 'wlan0').count('aevora-riseup:abc') == 1
assert 'meta nfproto ipv6 drop' in helper_mod.guard_rules('abc', ['1.2.3.4'], ['5.6.7.8'], [443], ['9.9.9.9'], 49000)
assert 'policy drop' in helper_mod.guard_rules('abc', ['1.2.3.4'], ['5.6.7.8'], [443], ['9.9.9.9'], 49000)

# --- ensure: launch through helper, isolated API/tunnel/worker verification --
ctl, control, proc, launched, client = make_controller('ok')
result = ctl.ensure()
assert result['state'] == 'PROTECTED' and result['isolated'] is True
assert result['worker_ready'] is True and result['worker_socket'].endswith('worker.sock')
assert result['tunnel'] == 'tun0' and result['tunnel_ip'] == '10.42.0.197'
assert 'isolated namespace' in result['message'] and 'host route and firewall are unchanged' in result['message']
assert len(launched) == 1
command = launched[0]
assert command[0] == str(HELPER) and command[1] == 'daemon'
for flag in ('--uid', '--gid', '--api-port', '--relay-port', '--env-file',
             '--worker-python', '--worker-script', '--app-dir', '--client-id' if False else '--client-pid', '--client-start', '--timeout'):
    assert flag in command, flag
env_path = Path(command[command.index('--env-file') + 1])
assert env_path.is_file() and stat.S_IMODE(env_path.stat().st_mode) == 0o600
assert stat.S_IMODE(env_path.parent.stat().st_mode) == 0o700
for required in ('status', 'relay-start', 'launch-vpn', 'lock-dns', 'start-worker'):
    assert required in control.calls, required
assert client.set_calls == ['Miami'] and ctl.is_active() and ctl.is_owned()
assert result['location'] == 'Miami' and result['server'] == 'vpn22-mia'
assert result['gateway_ip'] == '89.187.173.169'
assert 'California' in command
assert command[command.index('--exclude-location') + 1] == 'California'
assert ctl.poll_status()['state'] == 'PROTECTED'
# Repeated ensure does not launch or select a location again.
result2 = ctl.ensure()
assert result2['state'] == 'PROTECTED' and len(launched) == 1 and client.set_calls == ['Miami']
# Worker socket path exposed for remote session.
assert ctl._worker_socket == '/run/aevora-riseup/user/worker.sock'

# --- fail closed: missing helper, missing app, host-wide running session -----
missing_helper = str(Path(TEMP) / 'no-helper')
ctl_missing, control_missing, proc_missing, launched_missing, client_missing = make_controller(
    'missing-helper', helper_path=missing_helper)
error = expect(RiseupAppError, ctl_missing.ensure)
assert 'isolated RiseupVPN helper is not installed' in str(error)
assert 'does not fall back to host-wide' in str(error)
assert launched_missing == [] and not ctl_missing.is_active()

prompts = []
ctl_app, control_app, proc_app, launched_app, client_app = make_controller(
    'missing-app', detect=detect_linux(installed=False))
error = expect(RiseupAppError, ctl_app.ensure, prompt=lambda kind, msg: prompts.append((kind, msg)))
assert getattr(error, 'download_needed', False) is True
assert RISEUP_DOWNLOAD_URLS['linux'] in str(error)
assert prompts and prompts[0][0] == 'download' and launched_app == []

ctl_running, control_running, proc_running, launched_running, client_running = make_controller(
    'host-running', detect=detect_linux(running=True))
error = expect(RiseupAppError, ctl_running.ensure)
assert 'already running on the host outside Aevora isolation' in str(error)
assert launched_running == [] and control_running.quit_calls == 0

# --- fail closed: helper exits, launch failure, API never connects, no tunnel
proc_dead = FakeProc()
proc_dead.returncode = 1
ctl_dead, control_dead, _, launched_dead, client_dead = make_controller(
    'helper-dead', proc=proc_dead, control=FakeControl())
error = expect(RiseupAppError, ctl_dead.ensure)
assert 'could not start' in str(error) and not ctl_dead.is_active()

ctl_lf, control_lf, proc_lf, launched_lf, client_lf = make_controller('launch-fail')
control_lf.fail_launch = True
error = expect(RiseupAppError, ctl_lf.ensure)
assert 'could not launch' in str(error).lower() or 'did not launch' in str(error).lower()
assert control_lf.quit_calls >= 1 and not ctl_lf.is_active()

ctl_nc, control_nc, proc_nc, launched_nc, client_nc = make_controller(
    'no-connect', connect_timeout=0.3,
    client=FakeApiClient(FakeControl(), connect_works=False))
control_nc = ctl_nc._control_fn
client_nc.control = control_nc
error = expect(RiseupAppError, ctl_nc.ensure)
assert 'did not connect' in str(error)
assert control_nc.quit_calls >= 1 and not ctl_nc.is_active()

ctl_nt, control_nt, proc_nt, launched_nt, client_nt = make_controller('no-tunnel')
control_nt.tunnel_up = False
error = expect(RiseupAppError, ctl_nt.ensure)
assert 'tunnel or torrent worker could not be verified' in str(error)
assert control_nt.quit_calls >= 1 and not ctl_nt.is_active()

ctl_fw, control_fw, proc_fw, launched_fw, client_fw = make_controller('worker-fail')
control_fw.fail_worker = True
error = expect(RiseupAppError, ctl_fw.ensure)
assert 'tunnel or torrent worker could not be verified' in str(error)
assert control_fw.quit_calls >= 1 and not ctl_fw.is_active()

ctl_ld, control_ld, proc_ld, launched_ld, client_ld = make_controller('lock-fail')
control_ld.fail_lock = True
error = expect(RiseupAppError, ctl_ld.ensure)
assert 'lock bootstrap DNS' in str(error)
assert control_ld.quit_calls >= 1 and not ctl_ld.is_active()

# --- protection loss pauses, recovery rebinds worker on tunnel change -------
ctl, control, proc, launched, client = make_controller('reconnect')
assert ctl.ensure()['state'] == 'PROTECTED'
ctl._schedule_recovery = lambda: None
client.api_state = 'off'
lost = ctl.poll_status()
assert lost['state'] == 'RECONNECTING' and 'Torrents paused' in lost['message']
client.api_state = 'on'
control.tunnel_ip = '10.42.0.59'
control.worker_ready = False
before_worker = control.start_worker_calls
restored = ctl.poll_status()
assert restored['state'] == 'PROTECTED' and restored['tunnel_ip'] == '10.42.0.59'
assert control.start_worker_calls == before_worker + 1
# Recovery path when API is off; client.start restores the tunnel.
client.api_state = 'off'
control.tunnel_up = False
control.worker_ready = False
client.restore_tunnel = True
ok, err = ctl._recover_once()
assert ok is True, err
assert len(client.set_calls) >= 2
# Helper process exit is fatal/error, not a fake protected state.
proc.returncode = 1
dead = ctl.poll_status()
assert dead['state'] == 'ERROR' and not ctl.is_active()
assert 'stopped unexpectedly' in dead['message']

# --- disconnect closes the isolated session and removes runtime -------------
ctl, control, proc, launched, client = make_controller('disconnect')
assert ctl.ensure()['state'] == 'PROTECTED'
runtime_dir = Path(ctl._runtime_dir)
assert runtime_dir.is_dir()
disc = ctl.disconnect()
assert disc['owned'] is True and disc['disconnected'] is True
assert control.quit_calls == 1 and proc.terminated
assert not ctl.is_active()
assert ctl._status_dict()['state'] == 'OFF'
assert not runtime_dir.exists()

# --- VpnController default Linux backend uses the isolated controller --------
vc = VpnController(settings=settings_file('vpndefault'), platform='linux', launch=lambda cmd: FakeProc(),
                   helper_path=str(HELPER), worker_script=str(WORKER),
                   worker_python=sys.executable, app_dir=str(APPDIR))
assert vc.backend() == 'riseup-app'
assert isinstance(vc.riseup, RiseupIsolatedController) and vc.riseup.isolated is True
vc.riseup.helper_path = str(HELPER)
assert vc.riseup_helper_installed() is True
vc.active_backend = 'riseup-app'
assert vc.uses_worker_session() is True
vc.active_backend = None
vc.riseup.gateway_fetcher = fake_discovery
vc.riseup.profile.memory_path = Path(TEMP) / 'vc-vpn-servers.json'
vc.riseup._control_fn = FakeControl()
vc.riseup._client_factory = lambda **kw: FakeApiClient(vc.riseup._control_fn)
vc.riseup._detect_fn = detect_linux()
vc.riseup.helper_path = str(HELPER)
vc.riseup.worker_script = str(WORKER)
vc.riseup.app_dir = str(APPDIR)
vc.riseup._launch_fn = lambda cmd: FakeProc()
vc.riseup._readiness_fn = lambda: True
vc.riseup.setup_timeout = 1.0
vc.riseup.connect_timeout = 1.0
vc.riseup.client_timeout = 0.5
assert vc.ensure_protected() == 'PROTECTED'
assert vc.active_backend == 'riseup-app' and vc.status.get('worker_ready') is True
assert vc.poll_status() == 'PROTECTED' and vc.worker_socket.endswith('worker.sock')
vc.disconnect()
assert vc.state == 'OFF' and vc.active_backend is None

# --- Transfers uses the remote worker session for isolated RiseupVPN ---------
import transfers as transfers_mod


class FakeRemoteStatus:
    paused = False
    errc = SimpleNamespace(value=lambda: 0)
    is_seeding = False
    is_finished = False
    name = 'Isolated Test'
    has_metadata = True
    progress = 0.0
    download_rate = 0
    upload_rate = 0
    total_wanted = 0
    total_wanted_done = 0
    download_payload_rate = 0
    num_seeds = 0
    num_peers = 0
    all_time_upload = 0
    all_time_download = 0
    num_complete = 0
    num_incomplete = 0


class FakeRemoteHandle:
    def __init__(self):
        self.paused = False
        self.pauses = 0
        self.resumes = 0

    def status(self):
        return FakeRemoteStatus()

    def set_max_connections(self, n):
        pass

    def set_max_uploads(self, n):
        pass

    def pause(self):
        self.pauses += 1
        self.paused = True

    def resume(self):
        self.resumes += 1
        self.paused = False

    def remove(self):
        pass


class FakeWorkerSession:
    remote = True

    def __init__(self):
        self.added = []
        self.settings = []
        self.handle = FakeRemoteHandle()

    def add_remote(self, source, source_type, save_path):
        self.added.append((source, source_type, save_path))
        return self.handle

    def apply_settings(self, settings):
        self.settings.append(settings)

    def remove_torrent(self, h):
        pass

    def shutdown(self):
        pass


class StubIsolatedController:
    def __init__(self, auto=True):
        self.protected = True
        self.state = 'OFF'
        self.process = None
        self.settings = settings_file('stub-isolated')
        self.ensured = 0
        self.disconnects = 0
        self.opened = 0
        self.auto = auto
        self.session = FakeWorkerSession()

    def backend(self):
        return 'riseup-app'

    def protected_mode(self):
        return self.protected

    def ensure_protected(self, parent=None):
        self.ensured += 1
        self.state = 'PROTECTED'
        return 'PROTECTED'

    def uses_worker_session(self):
        return True

    def open_worker_session(self):
        self.opened += 1
        return self.session

    def auto_disconnect(self):
        return self.auto

    def poll_status(self):
        return self.state

    def disconnect(self):
        self.disconnects += 1
        self.state = 'OFF'

    def shutdown(self):
        self.disconnects += 1
        self.state = 'OFF'


t = Transfers(None)
t.vpn.timer.stop()
try:
    magnet = 'magnet:?xt=urn:btih:' + ('d' * 40) + '&dn=RC16+Isolated+Test'
    p = parameters(magnet)
    folder = os.path.join(TEMP, 'isolated-downloads')
    os.makedirs(folder)
    stub = StubIsolatedController(auto=True)
    t.vpn_controller = stub
    t.session = None
    t.session_kind = None
    t.jobs.clear()
    t.tree.clear()
    h = t.start(p, folder, 'Isolated Test', source=magnet)
    assert stub.ensured == 1 and stub.opened == 1
    assert t._session_kind() == 'riseup-app' and t.session is stub.session
    assert stub.session.remote is True and len(stub.session.added) == 1
    assert stub.session.added[0][1] == 'magnet'
    assert 'isolated namespace protection active' in t.option_note.text()
    # Server switching pauses and resumes the same remote handle (partial files stay).
    t._last_vpn_state = 'PROTECTED'
    stub.state = 'SWITCHING'
    t._check_vpn()
    assert stub.session.handle.pauses == 1 and id(h) in t._vpn_paused_ids
    assert 'switching' in t.option_note.text().lower() and 'partial files' in t.option_note.text().lower()
    stub.state = 'PROTECTED'
    t._check_vpn()
    assert stub.session.handle.resumes == 1 and not stub.session.handle.paused
    assert 'partial files preserved' in t.option_note.text().lower()
    # Loss pauses the remote handle, restoration resumes it.
    t._last_vpn_state = 'PROTECTED'
    stub.state = 'RECONNECTING'
    t._check_vpn()
    assert stub.session.handle.pauses == 2 and id(h) in t._vpn_paused_ids
    stub.state = 'PROTECTED'
    t._check_vpn()
    assert stub.session.handle.resumes == 2
    # Downloads summary shows the actual connected server.
    stub.state = 'PROTECTED'
    stub.status = {'location': 'Montreal', 'server': 'vpn10-mtl', 'gateway_ip': '199.58.83.11'}
    t._update_vpn_summary('Protected — VPN and kill switch active')
    assert 'Server: Montreal' in t.vpn_summary.text() and 'vpn10-mtl' in t.vpn_summary.text()
    t.finish(next(iter(t.jobs)), 'Complete')
    assert stub.disconnects == 1
finally:
    t.deleteLater()

# --- dynamic discovery, preferred/excluded profile and local reliability ----
class FakeResponse:
    def __init__(self, data):
        self.data = data
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False
    def read(self, limit=-1):
        return self.data


class FakeOpener:
    def __init__(self, payload):
        self.payload = payload
    def open(self, request, timeout=8.0):
        return FakeResponse(__import__('json').dumps(self.payload).encode())


gateway_payload = {
    'locations': {'Miami': {'country_code': 'US', 'state': 'FL'},
                  'San Francisco': {'country_code': 'US', 'state': 'CA'},
                  'Montreal': {'country_code': 'CA', 'state': 'QC'}},
    'gateways': [
        {'host': 'vpn22-mia', 'ip_address': '89.187.173.169', 'location': 'Miami',
         'capabilities': {'transport': [{'type': 'openvpn', 'ports': [443, 1194]}]}},
        {'host': 'bad-ip', 'ip_address': 'not-an-ip', 'location': 'Miami',
         'capabilities': {'transport': [{'type': 'openvpn', 'ports': [443]}]}},
        {'host': 'vpn03-sfo', 'ip_address': '198.51.100.20', 'location': 'San Francisco',
         'capabilities': {'transport': [{'type': 'openvpn', 'ports': [443]}]}},
        {'host': 'vpn22-mia', 'ip_address': '89.187.173.169', 'location': 'Miami',
         'capabilities': {'transport': [{'type': 'openvpn', 'ports': [443, 1194]}]}},
        {'host': 'vpn10-mtl', 'ip_address': '199.58.83.11', 'location': 'Montreal',
         'capabilities': {'transport': [{'type': 'openvpn', 'ports': [443]}]}},
    ],
}
discovered = discover_riseup_gateways(opener=FakeOpener(gateway_payload))
assert len(discovered['gateways']) == 3
mia = next(g for g in discovered['gateways'] if g['host'] == 'vpn22-mia')
assert mia['ip'] == '89.187.173.169' and mia['ports'] == [443, 1194]
assert all(g['host'] != 'bad-ip' for g in discovered['gateways'])
assert DEFAULT_PREFERRED_LOCATIONS == ('Miami', 'Montreal')
assert DEFAULT_EXCLUDED_LOCATIONS == ('California',)
assert is_excluded_location('California', 'US') is True
assert is_excluded_location('San Francisco', 'US') is True
assert is_excluded_location('california', 'US') is True
assert is_excluded_location('Miami', 'US') is False
assert parse_location_list('Miami, Montreal; miami') == ['Miami', 'Montreal']
for bad_list in ('Miami; $(id)', 'bad/location', 'x' * 80):
    try:
        parse_location_list(bad_list)
        raise AssertionError('invalid location accepted')
    except ValueError:
        pass
profile = GatewayProfile(settings_file('profile'), memory_path=Path(TEMP) / 'memory.json')
assert profile.preferred() == ['Miami', 'Montreal']
assert profile.excluded() == ['California']
rows = profile.allowed_locations(fake_discovery())
assert [r['location'] for r in rows] == ['Miami', 'Montreal', 'Amsterdam', 'New York City', 'Paris', 'Seattle']
assert profile.choose_location(fake_discovery()) == 'Miami'
assert profile.choose_location(fake_discovery(), current='Miami') == 'Montreal'
assert profile.choose_location(fake_discovery(), pinned='California') == 'Miami'
assert profile.choose_location(fake_discovery(), pinned='Montreal') == 'Montreal'
profile.record_success('Montreal', 'vpn10-mtl', '199.58.83.11', rate_bps=600000)
profile.record_failure('Miami', 'vpn22-mia', 'slow torrent speed', cooldown=60)
profile2 = GatewayProfile(settings_file('profile'), memory_path=Path(TEMP) / 'memory.json')
summary = {name: count for name, count, _ts in profile2.memory_summary()}
assert summary.get('Montreal') == 1
preferred, excluded = profile2.set_profile('Montreal, Miami', ['California', 'San Francisco'])
assert preferred == ['Montreal', 'Miami'] and excluded == ['California', 'San Francisco']
assert is_excluded_location('San Francisco', 'US', profile2.excluded()) is True

# Helper-side gateway allowlist also filters excluded locations and fails closed.
orig_urlopen = helper_mod.urllib.request.urlopen
try:
    helper_mod.urllib.request.urlopen = lambda req, timeout=20: FakeResponse(
        __import__('json').dumps(gateway_payload).encode())
    ips, ports = helper_mod.fetch_gateways(['California'])
    assert '89.187.173.169' in ips and '199.58.83.11' in ips
    assert '198.51.100.20' not in ips and ports == [443, 1194]
    try:
        helper_mod.fetch_gateways(['Miami', 'San Francisco', 'Montreal'])
        raise AssertionError('all-excluded helper allowlist did not fail closed')
    except RuntimeError as exc:
        assert 'excluded locations' in str(exc)
finally:
    helper_mod.urllib.request.urlopen = orig_urlopen

# No allowed locations must fail closed before launching the helper.
ctl_none, control_none, proc_none, launched_none, client_none = make_controller('no-allowed')
ctl_none.profile.set_profile(['Miami'], ['Miami', 'Montreal', 'New York City', 'Seattle',
                                         'Amsterdam', 'Paris', 'California'])
err_none = expect(RiseupAppError, ctl_none.ensure)
assert 'excluded by your VPN location profile' in str(err_none)
assert launched_none == [] and not ctl_none.is_active()


def wait_switch(controller, timeout=4.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        controller.poll_status()
        if not controller._switch_inflight and controller._state in ('PROTECTED', 'ERROR'):
            return
        time.sleep(0.02)
    raise AssertionError('switch did not finish: state=%r message=%r' % (controller._state, controller._message))


# Manual switching selects only allowed locations and records reliable servers.
ctl_sw, control_sw, proc_sw, launched_sw, client_sw = make_controller(
    'smart-switch', poor_dwell=0, poor_grace=0, switch_cooldown=60,
    switch_window=600, max_switches=2)
assert ctl_sw.ensure()['location'] == 'Miami'
assert ctl_sw.request_switch('California') is False
assert 'excluded' in ctl_sw._message.lower()
assert ctl_sw.request_switch('Montreal') is True
wait_switch(ctl_sw)
assert ctl_sw._state == 'PROTECTED' and ctl_sw._location == 'Montreal'
assert ctl_sw._gateway_host == 'vpn10-mtl' and ctl_sw._gateway_ip == '199.58.83.11'
assert ctl_sw._status_dict()['server'] == 'vpn10-mtl'
assert client_sw.set_calls == ['Miami', 'Montreal']
reliable = {row[0] for row in ctl_sw.profile.memory_summary()}
assert {'Miami', 'Montreal'} <= reliable

# A connected excluded gateway is stopped and replaced inside the namespace.
ctl_ex, control_ex, proc_ex, launched_ex, client_ex = make_controller('excluded-detect')
assert ctl_ex.ensure()['location'] == 'Miami'
client_ex.forced_host = 'vpn03-sfo'
initial_stop = client_ex.stop_calls
status_ex = ctl_ex.poll_status()
assert client_ex.stop_calls >= initial_stop + 1
assert status_ex['state'] in ('RECONNECTING', 'SWITCHING', 'PROTECTED')
wait_switch(ctl_ex)
assert ctl_ex._state == 'PROTECTED' and ctl_ex._location != 'California'
assert ctl_ex._location in ('Miami', 'Montreal')

# Poor torrent health triggers one switch, respects cooldown and stops repeating.
poor = {'active_torrents': 1, 'rate_bps': 10000, 'seeds': 0, 'peers': 0}
ctl_poor, control_poor, proc_poor, launched_poor, client_poor = make_controller(
    'poor-health', poor_dwell=0, poor_grace=0, switch_cooldown=120,
    switch_window=600, max_switches=2)
assert ctl_poor.ensure()['location'] == 'Miami'
assert ctl_poor.report_health(poor) is False
assert ctl_poor.report_health(poor) is True
wait_switch(ctl_poor)
assert ctl_poor._state == 'PROTECTED' and ctl_poor._location == 'Montreal'
assert ctl_poor.report_health(poor) is False
assert ctl_poor._switch_inflight is False and ctl_poor._location == 'Montreal'
assert ctl_poor.report_health({'active_torrents': 1, 'rate_bps': 4000000, 'seeds': 20, 'peers': 40}) is False
ctl_dwell, control_dwell, proc_dwell, launched_dwell, client_dwell = make_controller(
    'poor-dwell', poor_dwell=60, poor_grace=0, switch_cooldown=0)
assert ctl_dwell.ensure()['location'] == 'Miami'
for _ in range(3):
    assert ctl_dwell.report_health(poor) is False
assert ctl_dwell._switch_inflight is False and ctl_dwell._location == 'Miami'
ctl_max, control_max, proc_max, launched_max, client_max = make_controller(
    'poor-max', poor_dwell=0, poor_grace=0, switch_cooldown=0,
    switch_window=600, max_switches=1)
assert ctl_max.ensure()['location'] == 'Miami'
assert ctl_max.report_health(poor) is False and ctl_max.report_health(poor) is True
wait_switch(ctl_max)
assert ctl_max._location == 'Montreal'
assert ctl_max.report_health(poor) is False and ctl_max.report_health(poor) is False
assert ctl_max._switch_inflight is False and ctl_max._location == 'Montreal'

# --- smart selection connection race and all-gateway fallback ----------------
class FallbackApiClient(FakeApiClient):
    def __init__(self, control, bad_locations=(), race_locations=()):
        super().__init__(control)
        self.bad_locations = set(bad_locations)
        self.race_locations = set(race_locations)
        self.current_location = 'Miami'

    def set_location(self, label, timeout=None):
        self.set_calls.append(label)
        self.current_location = label
        self.forced_host = None
        if label in self.bad_locations or label in self.race_locations:
            self.api_state = 'failed'
            return
        self.api_state = 'on'
        if self.restore_tunnel:
            self.control.tunnel_up = True

    def start(self):
        self.start_calls += 1
        if self.current_location in self.bad_locations:
            self.api_state = 'failed'
            return
        if self.current_location in self.race_locations and self.stop_calls <= 0:
            self.api_state = 'failed'
            return
        self.api_state = 'on'
        if self.restore_tunnel:
            self.control.tunnel_up = True


# /vpn/gw/set triggers RiseupVPN's own delayed stop/start race. A clean explicit
# stop then start must recover the same selected location.
ctl_race, control_race, proc_race, launched_race, client_race = make_controller(
    'smart-race', connect_timeout=1.5, gateway_timeout=1.5,
    connect_retry_delay=0.05, connect_restart_after=0.5,
    client=FallbackApiClient(FakeControl(), race_locations={'Miami'}))
control_race = ctl_race._control_fn
client_race.control = control_race
client_race.restore_tunnel = True
race_result = ctl_race.ensure()
assert race_result['state'] == 'PROTECTED' and race_result['location'] == 'Miami'
assert client_race.set_calls == ['Miami']
assert client_race.stop_calls >= 1 and client_race.start_calls >= 1

# Initial ensure tries every permitted location in preference order (Miami,
# Montreal and beyond), never California, and succeeds on a later gateway.
ctl_fb, control_fb, proc_fb, launched_fb, client_fb = make_controller(
    'smart-fallback', connect_timeout=0.25, gateway_timeout=0.25,
    connect_retry_delay=0.05, connect_restart_after=0.2,
    client=FallbackApiClient(FakeControl(),
                             bad_locations={'Miami', 'Montreal', 'Amsterdam', 'New York City'}))
control_fb = ctl_fb._control_fn
client_fb.control = control_fb
fb_result = ctl_fb.ensure()
assert fb_result['state'] == 'PROTECTED' and fb_result['location'] == 'Paris'
assert client_fb.set_calls == ['Miami', 'Montreal', 'Amsterdam', 'New York City', 'Paris']
assert 'California' not in client_fb.set_calls

# Switching also rotates through every allowed location, not only three.
ctl_swfb, control_swfb, proc_swfb, launched_swfb, client_swfb = make_controller(
    'smart-switch-fallback', connect_timeout=0.25, gateway_timeout=0.25,
    connect_retry_delay=0.05, connect_restart_after=0.2,
    client=FallbackApiClient(FakeControl()))
control_swfb = ctl_swfb._control_fn
client_swfb.control = control_swfb
assert ctl_swfb.ensure()['location'] == 'Miami'
client_swfb.bad_locations = {'Montreal', 'Amsterdam', 'New York City', 'Paris'}
client_swfb.set_calls.clear()
assert ctl_swfb.request_switch('Montreal') is True
wait_switch(ctl_swfb)
assert ctl_swfb._state == 'PROTECTED' and ctl_swfb._location == 'Seattle'
assert client_swfb.set_calls == ['Montreal', 'Amsterdam', 'New York City', 'Paris', 'Seattle']
assert 'California' not in client_swfb.set_calls

# Recovery also rotates through permitted locations after failures.
ctl_recfb, control_recfb, proc_recfb, launched_recfb, client_recfb = make_controller(
    'smart-recover-fallback', connect_timeout=0.25, gateway_timeout=0.25,
    connect_retry_delay=0.05, connect_restart_after=0.2,
    client=FallbackApiClient(FakeControl()))
control_recfb = ctl_recfb._control_fn
client_recfb.control = control_recfb
assert ctl_recfb.ensure()['location'] == 'Miami'
client_recfb.bad_locations = {'Miami', 'Montreal'}
client_recfb.api_state = 'off'
cli_set = len(client_recfb.set_calls)
ok, err = ctl_recfb._recover_once()
assert ok is True, err
assert ctl_recfb._state == 'PROTECTED' and ctl_recfb._location == 'Amsterdam'
assert client_recfb.set_calls[cli_set:] == ['Miami', 'Montreal', 'Amsterdam']
assert 'California' not in client_recfb.set_calls

# --- configurable VPN failure mode consent and Transfers migration --------
vc_fm = VpnController(settings=settings_file('failure-mode'), platform='linux', launch=lambda cmd: FakeProc(),
                      helper_path=str(HELPER), worker_script=str(WORKER),
                      worker_python=sys.executable, app_dir=str(APPDIR))
assert vc_fm.failure_mode() == 'pause' and not vc_fm.failure_mode_consent()
err = expect(VpnError, vc_fm.set_failure_mode, 'continue')
assert 'consent' in str(err).lower() and 'public IP' in str(err)
assert vc_fm.failure_mode() == 'pause'
vc_fm.set_failure_mode('continue', confirmed=True)
assert vc_fm.failure_mode() == 'continue' and vc_fm.failure_mode_consent() is True
vc_fm.settings.remove('vpn/failureModeConsent')
assert vc_fm.failure_mode() == 'pause'
vc_fm.set_failure_mode('pause')
assert vc_fm.failure_mode() == 'pause' and not vc_fm.failure_mode_consent()

# The settings UI warns explicitly about public IP exposure and requires Yes.
panel_fm = vpn_mod.VpnPanel(vc_fm)
panel_fm.timer.stop()
assert panel_fm.failure_combo.findData('pause') >= 0
assert panel_fm.failure_combo.findData('continue') >= 0
warn_calls = []
orig_warning = vpn_mod.QMessageBox.warning
try:
    def cancel_warning(parent, title, text, *args, **kwargs):
        warn_calls.append(text)
        return vpn_mod.QMessageBox.StandardButton.Cancel
    vpn_mod.QMessageBox.warning = cancel_warning
    idx = panel_fm.failure_combo.findData('continue')
    panel_fm.failure_combo.setCurrentIndex(idx)
    assert warn_calls and 'public IP' in warn_calls[-1] and 'consent' in warn_calls[-1].lower()
    assert vc_fm.failure_mode() == 'pause' and panel_fm.failure_combo.currentData() == 'pause'

    def consent_warning(parent, title, text, *args, **kwargs):
        warn_calls.append(text)
        return vpn_mod.QMessageBox.StandardButton.Yes
    vpn_mod.QMessageBox.warning = consent_warning
    panel_fm.failure_combo.setCurrentIndex(idx)
    assert vc_fm.failure_mode() == 'continue' and vc_fm.failure_mode_consent() is True
    vc_fm.set_failure_mode('pause')
finally:
    vpn_mod.QMessageBox.warning = orig_warning
    panel_fm.deleteLater()

helper_src_idem = (ROOT / 'vpn' / 'aevora-riseup-helper.py').read_text()
assert 'if self._pid_alive(self.worker_pid):' in helper_src_idem
assert 'Worker rebind failed; restarting worker' in helper_src_idem


class FallbackHandle:
    def __init__(self, name='Torrent'):
        self.name = name
        self.paused = False
        self.pauses = 0
        self.resumes = 0
        self.removed = False

    def status(self):
        return SimpleNamespace(name=self.name, paused=self.paused)

    def pause(self):
        self.pauses += 1
        self.paused = True

    def resume(self):
        self.resumes += 1
        self.paused = False

    def remove(self):
        self.removed = True


class FallbackRemoteHandle(FallbackHandle):
    pass


class FallbackRemoteSession:
    remote = True

    def __init__(self):
        self.added = []
        self.handles = []
        self.removed = []
        self.settings = []

    def add_remote(self, source, source_type, save_path):
        h = FallbackRemoteHandle(source)
        self.added.append((source, source_type, save_path))
        self.handles.append(h)
        return h

    def remove_torrent(self, h):
        h.remove()
        self.removed.append(h)

    def apply_settings(self, settings):
        self.settings.append(settings)

    def shutdown(self):
        pass


class FallbackLocalHandle(FallbackHandle):
    def set_max_connections(self, n):
        pass

    def set_max_uploads(self, n):
        pass


class FallbackLocalSession:
    remote = False

    def __init__(self):
        self.added = []
        self.handles = []
        self.settings = []

    def add_torrent(self, p):
        h = FallbackLocalHandle(p.name)
        self.added.append(p)
        self.handles.append(h)
        return h

    def remove_torrent(self, h):
        h.remove()

    def apply_settings(self, settings):
        self.settings.append(settings)


class StubContinueController(StubIsolatedController):
    def __init__(self):
        super().__init__(auto=True)
        self.mode = 'continue'
        self.remote_sessions = []

    def failure_mode(self):
        return self.mode

    def open_worker_session(self):
        self.opened += 1
        session = FallbackRemoteSession()
        self.remote_sessions.append(session)
        self.session = session
        return session


t = Transfers(None)
t.vpn.timer.stop()
t.timer.stop()
try:
    stub = StubContinueController()
    t.vpn_controller = stub
    t.session = None
    t.session_kind = None
    t.jobs.clear()
    t.tree.clear()
    t.resume_sources.clear()
    t._vpn_paused_ids.clear()
    t._failure_unprotected = False
    t._fallback_resume_keys.clear()
    t._last_vpn_state = 'PROTECTED'
    folder = os.path.join(TEMP, 'failure-mode-downloads')
    os.makedirs(folder)
    mag1 = 'magnet:?xt=urn:btih:' + ('e' * 40) + '&dn=RC16+Continue+One'
    mag2 = 'magnet:?xt=urn:btih:' + ('f' * 40) + '&dn=RC16+Continue+Two'
    p1 = parameters(mag1)
    p2 = parameters(mag2)
    t.start(p1, folder, 'Continue One', source=mag1)
    t.start(p2, folder, 'Continue Two', source=mag2)
    keys = list(t.jobs.keys())
    assert len(keys) == 2 and len(stub.remote_sessions) == 1
    old_remote = stub.remote_sessions[0]
    old_handles = list(old_remote.handles)
    assert len(old_handles) == 2
    save_paths = [t.jobs[k][3] for k in keys]
    for i, path in enumerate(save_paths):
        Path(path, 'partial.bin').write_bytes(b'partial-data-%d' % i)
    local = FallbackLocalSession()
    orig_make = transfers_mod.make_session
    transfers_mod.make_session = lambda **opts: local
    try:
        stub.state = 'RECONNECTING'
        t._check_vpn()
        assert t._failure_unprotected is True and t.session is local
        assert t.session_kind == 'unprotected'
        assert len(local.added) == 2 and len(local.handles) == 2
        assert len(old_remote.removed) == 2 and all(h.removed for h in old_handles)
        for key in keys:
            assert t.jobs[key][1] in local.handles
        assert all(not h.paused and h.resumes >= 1 for h in local.handles)
        for i, path in enumerate(save_paths):
            assert Path(path, 'partial.bin').read_bytes() == b'partial-data-%d' % i
        note = t.option_note.text()
        assert 'WITHOUT VPN protection' in note and 'public ip' in note.lower(), note
        assert 'RECONNECTING' in note
        assert 'Unprotected' in t.vpn_summary.text() and 'public ip' in t.vpn_summary.text().lower()
        # A second poll during the same outage does not spawn another session.
        t._check_vpn()
        assert len(local.added) == 2 and len(stub.remote_sessions) == 1
        # VPN reconnect automatically moves both torrents back to the worker.
        stub.state = 'PROTECTED'
        stub.status = {'location': 'Montreal', 'server': 'vpn10-mtl', 'gateway_ip': '199.58.83.11'}
        t._check_vpn()
        assert t._failure_unprotected is False and t.session_kind == 'riseup-app'
        assert t.session is stub.remote_sessions[1] and len(stub.remote_sessions) == 2
        restored_remote = stub.remote_sessions[1]
        assert len(restored_remote.added) == 2 and len(restored_remote.handles) == 2
        assert all(h.removed for h in local.handles)
        for key in keys:
            assert t.jobs[key][1] in restored_remote.handles
        for i, path in enumerate(save_paths):
            assert Path(path, 'partial.bin').read_bytes() == b'partial-data-%d' % i
        restored_note = t.option_note.text()
        assert 'VPN protection restored' in restored_note and 'Montreal' in restored_note
        assert 'partial files preserved' in restored_note
        assert 'Protected' in t.vpn_summary.text()
    finally:
        transfers_mod.make_session = orig_make
finally:
    t.jobs.clear()
    t.deleteLater()

print('PASS isolated_helper_static_safety_and_installers')
print('PASS smart_vpn_discovery_profile_switch_exclusion_recovery')
print('PASS smart_vpn_connection_race_and_all_gateway_fallback')
print('PASS vpn_failure_modes_consent_unprotected_continue_restore')
print('PASS isolated_controller_ensure_launch_api_tunnel_worker')
print('PASS isolated_controller_fail_closed_missing_helper_app_host_session')
print('PASS isolated_controller_fail_closed_helper_launch_api_tunnel_worker_dns')
print('PASS isolated_controller_reconnect_worker_rebind_helper_exit')
print('PASS isolated_controller_disconnect_and_runtime_cleanup')
print('PASS vpncontroller_default_isolated_and_worker_ready')
print('PASS transfers_isolated_riseup_remote_worker_session')
print('RC16 isolated RiseupVPN controller tests passed')
