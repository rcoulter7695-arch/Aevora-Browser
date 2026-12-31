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
                        RISEUP_ISOLATED_HELPER, RISEUP_DOWNLOAD_URLS)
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


class FakeApiClient:
    def __init__(self, control, status='off', connect_works=True, restore_tunnel=False):
        self.control = control
        self.api_state = status
        self.connect_works = connect_works
        self.restore_tunnel = restore_tunnel
        self.start_calls = 0
        self.stop_calls = 0
        self.host = RISEUP_ISOLATED_HOST

    def status(self):
        return self.api_state

    def start(self):
        self.start_calls += 1
        if self.connect_works:
            self.api_state = 'on'
            if self.restore_tunnel:
                self.control.tunnel_up = True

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
                    client_timeout=0.5, setup_timeout=1.0, port_picker=None)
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
assert client.start_calls == 1 and ctl.is_active() and ctl.is_owned()
assert ctl.poll_status()['state'] == 'PROTECTED'
# Repeated ensure does not launch or start again.
result2 = ctl.ensure()
assert result2['state'] == 'PROTECTED' and len(launched) == 1 and client.start_calls == 1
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
assert client.start_calls >= 2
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
    # Loss pauses the remote handle, restoration resumes it.
    t._last_vpn_state = 'PROTECTED'
    stub.state = 'RECONNECTING'
    t._check_vpn()
    assert stub.session.handle.pauses == 1 and id(h) in t._vpn_paused_ids
    stub.state = 'PROTECTED'
    t._check_vpn()
    assert stub.session.handle.resumes == 1
    t.finish(next(iter(t.jobs)), 'Complete')
    assert stub.disconnects == 1
finally:
    t.deleteLater()

print('PASS isolated_helper_static_safety_and_installers')
print('PASS isolated_controller_ensure_launch_api_tunnel_worker')
print('PASS isolated_controller_fail_closed_missing_helper_app_host_session')
print('PASS isolated_controller_fail_closed_helper_launch_api_tunnel_worker_dns')
print('PASS isolated_controller_reconnect_worker_rebind_helper_exit')
print('PASS isolated_controller_disconnect_and_runtime_cleanup')
print('PASS vpncontroller_default_isolated_and_worker_ready')
print('PASS transfers_isolated_riseup_remote_worker_session')
print('RC16 isolated RiseupVPN controller tests passed')
