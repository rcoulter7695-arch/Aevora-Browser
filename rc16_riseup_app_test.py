# Copyright © 2026 Randall Coulter — GPL-3.0
"""RC16 RiseupVPN installed-app integration tests.

These tests use a fake local HTTP server that follows RiseupVPN's official
Linux web API and token file, fake process/route/tunnel probes and an
injected launcher.  They verify detection, official links, token safety,
launch, automatic connect, manual fallback, ownership (never disconnect a
user-started session), fail-closed behavior, automatic reconnect and Linux
ransom session options.

They do NOT claim a live RiseupVPN/EndeavourOS leak test was performed.  The
live network/firewall test checklist is in VPN.md.
"""
import os
import stat
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent
TEMP = tempfile.mkdtemp(prefix='aevora-rc16-riseup-')
os.environ['XDG_DATA_HOME'] = TEMP
os.environ['XDG_CONFIG_HOME'] = TEMP
os.environ['XDG_CACHE_HOME'] = TEMP
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import QSettings
app = QApplication(['AevoraRC16RiseupTest'])
from riseup_app import (RiseupAppController, RiseupAppError, RiseupApiClient,
                        RiseupApiError, RiseupAuthError, detect_riseup_app,
                        official_download_url, parse_web_api_args, read_auth_token,
                        vpn_route_interfaces, RISEUP_DOWNLOAD_URLS, RISEUP_API_HOST)
from vpn import VpnController, VpnError, RISEUP_DOWNLOAD_URLS as VPN_RISEUP_URLS
from transfers import Transfers, parameters


def expect(exc, fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except exc as error:
        return error
    raise AssertionError('Expected %s' % exc.__name__)


class FakeState:
    def __init__(self):
        self.lock = threading.Lock()
        self.state = 'off'
        self.start_works = True
        self.start_calls = 0
        self.stop_calls = 0
        self.quit_calls = 0
        self.status_calls = 0
        self.on_quit = None
        self.token = 'R' * 40
        self.status_override = None


class ReuseHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True


class FakeRiseupServer:
    def __init__(self, port=0, state=None):
        self.state = state or FakeState()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, code, body=''):
                data = str(body).encode('utf-8')
                self.send_response(code)
                self.send_header('Content-Type', 'text/plain; charset=utf-8')
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                if data:
                    self.wfile.write(data)

            def do_GET(self):
                st = outer.state
                if self.headers.get('X-Auth-Token') != st.token:
                    self._send(401, '401 - Unauthorized')
                    return
                if self.path == '/vpn/status':
                    with st.lock:
                        st.status_calls += 1
                        value = st.status_override if st.status_override is not None else st.state
                    self._send(200, value)
                elif self.path == '/vpn/start':
                    with st.lock:
                        st.start_calls += 1
                        if st.start_works:
                            st.state = 'on'
                    self._send(200, '')
                elif self.path == '/vpn/stop':
                    with st.lock:
                        st.stop_calls += 1
                        st.state = 'off'
                    self._send(200, '')
                elif self.path == '/vpn/quit':
                    with st.lock:
                        st.quit_calls += 1
                        st.state = 'off'
                        callback = st.on_quit
                    if callback is not None:
                        try:
                            callback()
                        except Exception:
                            pass
                    self._send(200, '')
                else:
                    self._send(404, 'not found')

        self.httpd = ReuseHTTPServer(('127.0.0.1', port), Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def start(self):
        self.thread.start()
        return self

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)


def write_token(directory, token='R' * 40, mode=0o600):
    os.makedirs(directory, exist_ok=True)
    path = Path(directory) / 'bitmask-token'
    path.write_text(token)
    os.chmod(path, mode)
    return str(path)


def settings_file(name):
    return QSettings(os.path.join(TEMP, name + '.ini'), QSettings.Format.IniFormat)


EXE = Path(TEMP) / 'riseup-vpn'
EXE.write_bytes(b'#!/bin/sh\nexit 0\n')
os.chmod(EXE, 0o755)
HELPER = Path(TEMP) / 'bitmask-root'
HELPER.write_bytes(b'#!/bin/sh\nexit 0\n')
os.chmod(HELPER, 0o755)
WIN_EXE = Path(TEMP) / 'RiseupVPN.exe'
WIN_EXE.write_bytes(b'MZ fake test executable')


def win_detect(installed=True, path=None):
    path = str(path if path is not None else (WIN_EXE if installed else ''))
    def detect(platform):
        return {
            'platform': platform,
            'app_supported': False,
            'installed': installed,
            'path': path,
            'running': False,
            'pids': [],
            'api_port': None,
            'official_control': None,
            'control_available': False,
            'download_url': RISEUP_DOWNLOAD_URLS['windows'],
            'note': 'test detection: Windows has no kill switch',
            'manual_only': True,
        }
    return detect


def make_env(server, settings=None, running=False, api_port=None, tunnel='tun0',
             conflicts=None, token=None, mode=0o600, launch_ok=True,
             launch_timeout=1.5, connect_timeout=1.5, readiness_fn=None,
             firewall_cleanup_fn=None):
    """Build fake detect/launch/process/route/tunnel callbacks around server."""
    procs = []
    if running:
        procs.append({'pid': 1234, 'path': str(EXE), 'args': ['riseup-vpn'],
                      'api_port': api_port})
    launch_calls = []
    tunnel_value = {'name': tunnel}
    conflict_value = list(conflicts or [])

    class FakeProc:
        def __init__(self, base_quit):
            self.base_quit = base_quit
        def poll(self):
            return 0 if server.state.quit_calls > self.base_quit else None

    def on_quit():
        procs.clear()
    server.state.on_quit = on_quit

    def launch(path, port):
        launch_calls.append((path, port))
        if not launch_ok:
            return False
        procs.append({'pid': 2000 + len(launch_calls), 'path': path,
                      'args': ['riseup-vpn', '--web-api', '--web-port', str(port)],
                      'api_port': port})
        return FakeProc(server.state.quit_calls)

    def detect(platform):
        port = next((p.get('api_port') for p in procs if p.get('api_port')), None)
        return {
            'platform': platform,
            'app_supported': platform == 'linux',
            'installed': True,
            'path': str(EXE),
            'running': bool(procs),
            'pids': [p.get('pid') for p in procs],
            'api_port': port,
            'official_control': 'web-api',
            'control_available': True,
            'download_url': RISEUP_DOWNLOAD_URLS['linux'],
            'note': 'test detection',
            'manual_only': False,
        }

    token_path = write_token(TEMP + '/token-%d' % time.time_ns(),
                             token if token is not None else server.state.token, mode)
    appctl = RiseupAppController(
        settings or settings_file('appctl-%d' % time.time_ns()),
        platform='linux',
        detect_fn=detect,
        launch_fn=launch,
        tunnel_fn=lambda: tunnel_value['name'],
        route_fn=lambda: list(conflict_value),
        process_fn=lambda: list(procs),
        token_path=token_path,
        port_picker=lambda: server.port,
        launch_timeout=launch_timeout,
        connect_timeout=connect_timeout,
        client_timeout=0.8,
        log_path=os.path.join(TEMP, 'systray.log'),
        readiness_fn=readiness_fn or (lambda: True),
        firewall_cleanup_fn=firewall_cleanup_fn,
    )
    env = SimpleNamespace(appctl=appctl, procs=procs, launch_calls=launch_calls,
                          tunnel=tunnel_value, conflicts=conflict_value,
                          token_path=token_path)
    return env


# --- detection, official links and static safety checks --------------------
linux_missing = detect_riseup_app('linux', candidates=[str(Path(TEMP) / 'missing')],
                                  processes=[], helper_paths=[], iptables=True)
assert linux_missing['app_supported'] is True
assert linux_missing['installed'] is False and linux_missing['running'] is False
assert linux_missing['download_url'] == 'https://help.riseup.net/en/vpn/linux'
assert 'AUR' in linux_missing['note'] and 'iptables' in linux_missing['note']
linux_found = detect_riseup_app('linux', candidates=[str(EXE)], processes=[],
                                helper_paths=[str(HELPER)], iptables=True)
assert linux_found['installed'] is True and linux_found['path'] == str(EXE)
assert linux_found['helpers_installed'] is True
assert 'official local control API' in linux_found['note']
linux_running = detect_riseup_app(
    'linux', candidates=[str(EXE)],
    processes=[{'pid': 50, 'path': str(EXE), 'api_port': 41234}],
    helper_paths=[str(HELPER)], iptables=True)
assert linux_running['running'] is True and linux_running['api_port'] == 41234
assert '127.0.0.1:41234' in linux_running['note']
linux_no_api = detect_riseup_app(
    'linux', candidates=[str(EXE)],
    processes=[{'pid': 51, 'path': str(EXE), 'api_port': None}],
    helper_paths=[str(HELPER)], iptables=True)
assert 'without its local control API' in linux_no_api['note']
win_missing = detect_riseup_app('windows', candidates=[str(Path(TEMP) / 'missing.exe')])
assert win_missing['app_supported'] is False and win_missing['installed'] is False
assert win_missing['download_url'] == 'https://riseup.net/en/vpn/windows'
assert 'no kill switch' in win_missing['note']
win_found = detect_riseup_app('windows', candidates=[str(WIN_EXE)])
assert win_found['installed'] is True and win_found['app_supported'] is False
assert win_found['official_control'] is None and win_found['manual_only'] is True
android = detect_riseup_app('android')
assert android['app_supported'] is False and android['download_url'] == 'https://riseup.net/en/vpn/android'
assert android['download_direct'] == 'https://downloads.leap.se/RiseupVPN/android/RiseupVPN-Android-latest.apk'
assert android['package'] == 'se.leap.riseupvpn'
assert official_download_url('linux') == RISEUP_DOWNLOAD_URLS['linux']
assert VPN_RISEUP_URLS['linux'] == RISEUP_DOWNLOAD_URLS['linux']
assert detect_riseup_app('macos')['app_supported'] is False
assert parse_web_api_args(['riseup-vpn', '--web-api', '--web-port', '41234']) == 41234
assert parse_web_api_args(['riseup-vpn', '--web-api']) == 8080
assert parse_web_api_args(['riseup-vpn', '--web-port', '41234']) is None
assert parse_web_api_args(['riseup-vpn', '--web-api', '--web-port=42000']) == 42000
assert parse_web_api_args(['riseup-vpn', '--web-api', '--web-port', '70000']) is None
routes = (
    'Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\n'
    'wlan0\t00000000\t0100A8C0\t0003\t0\t0\t600\t00000000\t0\n'
    'tun0\t00000000\t00000000\t0001\t0\t0\t50\t00000080\t0\n'
    'tun1\t0000A8C0\t00000000\t0001\t0\t0\t50\t00FFFFFF\t0\n'
    'wg0\t00000080\t00000000\t0001\t0\t0\t50\t00000080\t0\n')
assert vpn_route_interfaces(routes) == ['tun0', 'wg0']
# No UI automation or remote API host.
source = (ROOT / 'desktop' / 'riseup_app.py').read_text()
for forbidden in ('pywinauto', 'pyautogui', 'SendKeys', 'keybd_event', 'mouse_event',
                  'xdotool', 'ydotool', 'PIL.ImageGrab', 'uiautomation',
                  '0.0.0.0', "'--start-vpn',", 'bitmask_credentials', 'password'):
    assert forbidden not in source, forbidden
assert "RISEUP_API_HOST = '127.0.0.1'" in source
assert "host != RISEUP_API_HOST" in source
assert "allow_remote_close=True" in source  # quit tolerates os.Exit close
assert "[info['path'], '--web-api', '--web-port', str(port)]" in source

# --- token file safety -----------------------------------------------------
tokdir = TEMP + '/tok-valid'
os.makedirs(tokdir)
tokpath = write_token(tokdir)
assert read_auth_token(tokpath) == 'R' * 40
bad = write_token(TEMP + '/tok-open', mode=0o644)
error = expect(RiseupAuthError, read_auth_token, bad)
assert 'permissions are too open' in str(error)
bad = write_token(TEMP + '/tok-uid', mode=0o600)
os.chmod(bad, 0o600)
expect(RiseupAuthError, read_auth_token, bad, os.getuid() + 1)
bad = write_token(TEMP + '/tok-short', token='short', mode=0o600)
expect(RiseupAuthError, read_auth_token, bad)
expect(RiseupAuthError, read_auth_token, str(Path(TEMP) / 'no-token'))
expect(ValueError, RiseupApiClient, 0)
expect(ValueError, RiseupApiClient, 70000)
expect(ValueError, RiseupApiClient, 41234, host='192.0.2.10')

# --- official API client and status ----------------------------------------
state = FakeState()
server = FakeRiseupServer(state=state).start()
try:
    client = RiseupApiClient(server.port, token_reader=lambda: state.token,
                             timeout=1.0)
    assert client.endpoint == 'http://127.0.0.1:%d' % server.port
    assert client.status() == 'off'
    client.start()
    assert client.status() == 'on' and state.start_calls == 1
    client.stop()
    assert client.status() == 'off' and state.stop_calls == 1
    state.status_override = 'weird'
    expect(RiseupApiError, client.status)
    state.status_override = None
    wrong = RiseupApiClient(server.port, token_reader=lambda: 'W' * 40, timeout=1.0)
    expect(RiseupAuthError, wrong.status)
    client.quit()
    assert state.quit_calls == 1
finally:
    server.stop()
# Offline API is a clear error.
dead = RiseupApiClient(server.port, token_reader=lambda: 'R' * 40, timeout=0.2)
expect(RiseupApiError, dead.status)

# --- automatic launch, connect, tunnel verification, owned disconnect ------
state = FakeState()
state.state = 'off'
server = FakeRiseupServer(state=state).start()
try:
    env = make_env(server)
    ctl = env.appctl
    result = ctl.ensure()
    assert result['state'] == 'PROTECTED'
    assert env.launch_calls == [(str(EXE), server.port)]
    assert state.start_calls == 1 and state.quit_calls == 0 and state.stop_calls == 0
    assert result['owned'] is True and result['launched'] is True
    assert result['tunnel'] == 'tun0'
    assert 'OS firewall/kill switch' in result['message'] and 'via tun0' in result['message']
    assert ctl.is_active() and ctl.is_owned()
    # Repeated ensure on the live session does not launch or connect again.
    again = ctl.ensure()
    assert again['state'] == 'PROTECTED' and len(env.launch_calls) == 1
    assert state.start_calls == 1
    disc = ctl.disconnect()
    assert disc['disconnected'] is True and disc['owned'] is True
    assert state.quit_calls == 1 and state.stop_calls == 0 and state.state == 'off'
    assert not ctl.is_active() and not ctl.is_owned()
    assert env.launch_calls and env.launch_calls[-1] == (str(EXE), server.port)
finally:
    server.stop()

# --- user-started connected session is never disconnected ------------------
state = FakeState()
state.state = 'on'
server = FakeRiseupServer(state=state).start()
try:
    env = make_env(server, running=True, api_port=server.port)
    ctl = env.appctl
    result = ctl.ensure()
    assert result['state'] == 'PROTECTED' and result['owned'] is False
    assert state.start_calls == 0 and env.launch_calls == []
    assert 'connected by you' in result['message']
    disc = ctl.disconnect()
    assert disc['left_user_session'] is True and disc['disconnected'] is False
    assert state.state == 'on' and state.quit_calls == 0 and state.stop_calls == 0
    assert not ctl.is_active() and not ctl.is_owned()
finally:
    server.stop()

# --- running without the control API fails closed, then manual quit/retry --
state = FakeState()
server = FakeRiseupServer(state=state).start()
try:
    env = make_env(server, running=True, api_port=None)
    prompts = []
    error = expect(RiseupAppError, env.appctl.ensure,
                   prompt=lambda kind, msg: prompts.append((kind, msg)) or False)
    assert prompts and prompts[0][0] == 'api'
    assert 'without its official local control API' in str(error)
    assert env.launch_calls == [] and not env.appctl.is_active()
finally:
    server.stop()

# --- missing app prompts the official Linux download page ------------------
settings = settings_file('missing-app')
missing_detect = lambda platform: {
    'platform': platform, 'app_supported': True, 'installed': False, 'path': '',
    'running': False, 'pids': [], 'api_port': None, 'official_control': 'web-api',
    'control_available': False, 'download_url': RISEUP_DOWNLOAD_URLS['linux'],
    'note': 'not installed', 'manual_only': False,
}
missing_ctl = RiseupAppController(settings, platform='linux', detect_fn=missing_detect,
                                  process_fn=lambda: [], route_fn=lambda: [])
prompts = []
error = expect(RiseupAppError, missing_ctl.ensure,
               prompt=lambda kind, msg: prompts.append((kind, msg)) or False)
assert error.download_needed is True and 'https://help.riseup.net/en/vpn/linux' in str(error)
assert prompts and prompts[0][0] == 'download' and not missing_ctl.is_active()

# --- unsupported Windows/macOS detection fails closed ----------------------
for platform in ('windows', 'macos'):
    fallback = win_detect(True) if platform == 'windows' else None
    unsupported = RiseupAppController(
        settings_file('unsupported-' + platform), platform=platform,
        detect_fn=fallback or (lambda p: detect_riseup_app(p, candidates=[])),
        process_fn=lambda: [], route_fn=lambda: [])
    prompts = []
    error = expect(RiseupAppError, unsupported.ensure,
                   prompt=lambda kind, msg: prompts.append((kind, msg)) or False)
    if platform == 'windows':
        assert 'no kill switch' in str(error) and RISEUP_DOWNLOAD_URLS['windows'] in str(error)
    assert not unsupported.is_active()

# --- active conflicting VPN is not touched; retry after it disconnects -----
state = FakeState()
server = FakeRiseupServer(state=state).start()
try:
    env = make_env(server, conflicts=['wg0'])
    prompts = []
    error = expect(RiseupAppError, env.appctl.ensure,
                   prompt=lambda kind, msg: prompts.append((kind, msg)) or False)
    assert prompts and prompts[0][0] == 'conflict' and 'wg0' in prompts[0][1]
    assert 'Another VPN' in str(error) and 'wg0' in str(error)
    assert env.launch_calls == [] and not env.appctl.is_active()

    def clear_conflict(kind, msg):
        prompts.append((kind, msg))
        env.conflicts.clear()
        return True
    result = env.appctl.ensure(prompt=clear_conflict)
    assert result['state'] == 'PROTECTED' and env.launch_calls
    env.appctl.disconnect()
finally:
    server.stop()

# --- automatic connect failure prompts manual; manual connect is user-owned -
state = FakeState()
state.start_works = False
server = FakeRiseupServer(state=state).start()
try:
    env = make_env(server, connect_timeout=0.5)
    prompts = []
    error = expect(RiseupAppError, env.appctl.ensure,
                   prompt=lambda kind, msg: prompts.append((kind, msg)) or False)
    assert prompts and prompts[0][0] == 'manual' and 'did not become connected' in str(error)
    assert not env.appctl.is_active() and state.quit_calls >= 1  # cleanup launched app

    def manual_connect(kind, msg):
        prompts.append((kind, msg))
        state.state = 'on'  # user connected in the RiseupVPN tray
        return True
    # A fresh launch/ensure after the failed cleanup.
    state.quit_calls = 0
    env = make_env(server, connect_timeout=0.5)
    result = env.appctl.ensure(prompt=manual_connect)
    assert result['state'] == 'PROTECTED' and result['owned'] is False
    assert prompts and prompts[-1][0] == 'manual'
    disc = env.appctl.disconnect()
    assert disc['left_user_session'] is True and state.state == 'on'
    assert state.quit_calls == 0 and state.stop_calls == 0
finally:
    server.stop()

# --- launch failure / no route / bad token all fail closed -----------------
state = FakeState()
server = FakeRiseupServer(state=state).start()
try:
    env = make_env(server, launch_ok=False)
    error = expect(RiseupAppError, env.appctl.ensure)
    assert 'could not be launched' in str(error) and not env.appctl.is_active()
finally:
    server.stop()

state = FakeState()
server = FakeRiseupServer(state=state).start()
try:
    env = make_env(server, tunnel='')
    error = expect(RiseupAppError, env.appctl.ensure)
    assert 'no active VPN route' in str(error)
    assert not env.appctl.is_active()
    assert state.quit_calls >= 1  # started session/app cleaned up
finally:
    server.stop()

state = FakeState()
server = FakeRiseupServer(state=state).start()
try:
    env = make_env(server, token='S' * 40, mode=0o600)  # file mismatch server token
    error = expect(RiseupAppError, env.appctl.ensure)
    assert 'not reachable' in str(error) or 'Could not read RiseupVPN status' in str(error)
    assert not env.appctl.is_active()
finally:
    server.stop()

# --- startup readiness gate: no /vpn/start before backend init ------------
logp = os.path.join(TEMP, 'readiness.log')
Path(logp).write_text('{"message":"Updating status in context"}\n', encoding='utf-8')
clock_state = SimpleNamespace(now=100.0)
ready_ctl = RiseupAppController(
    settings_file('ready-log'), platform='linux', log_path=logp,
    clock=lambda: clock_state.now, launch_timeout=1.0, startup_delay=0.1)
ready_ctl.sleep = lambda seconds: setattr(clock_state, 'now', clock_state.now + seconds)
ready_ctl._launch_log_offset = os.path.getsize(logp)  # stale marker is ignored
ok, note = ready_ctl._wait_for_initialization()
assert ok is False and 'in time' in note
with open(logp, 'a', encoding='utf-8') as handle:
    handle.write('{"message":"Updating status in context"}\n')
assert ready_ctl._wait_for_initialization() == (True, '')
Path(logp).write_text('{"message":"Could not initialize bitmask"}\n', encoding='utf-8')
ready_ctl._launch_log_offset = 0
ok, note = ready_ctl._wait_for_initialization()
assert ok is False and 'could not initialize' in note.lower()

# readiness failure on a launched app fails closed without calling start ----
state = FakeState()
server = FakeRiseupServer(state=state).start()
try:
    env = make_env(server, readiness_fn=lambda: False)
    prompts = []
    error = expect(RiseupAppError, env.appctl.ensure,
                   prompt=lambda kind, msg: prompts.append((kind, msg)) or False)
    assert prompts and prompts[0][0] == 'manual'
    assert 'could not verify' in str(error).lower()
    assert state.start_calls == 0 and not env.appctl.is_active()
    assert state.quit_calls >= 1  # launched app cleaned up
finally:
    server.stop()

# --- failed startup with crashed app explicitly stops RiseupVPN firewall ----
class DeadProc:
    def poll(self):
        return -9

state = FakeState()
server = FakeRiseupServer(state=state).start()
try:
    cleanup_calls = []
    env = make_env(server, connect_timeout=0.8,
                   firewall_cleanup_fn=lambda: cleanup_calls.append('stop') or True)
    orig_launch = env.appctl._launch_fn
    def crashed_launch(path, port):
        orig_launch(path, port)
        return DeadProc()
    env.appctl._launch_fn = crashed_launch
    state.start_works = False
    error = expect(RiseupAppError, env.appctl.ensure,
                   prompt=lambda kind, msg: False)
    assert 'not reachable' in str(error).lower() or 'exited' in str(error).lower()
    assert cleanup_calls == ['stop']
    assert not env.appctl.is_active() and not env.appctl.is_owned()
finally:
    server.stop()

# --- automatic reconnect relaunches only an Aevora-owned session -----------
state = FakeState()
server = FakeRiseupServer(state=state).start()
try:
    env = make_env(server, connect_timeout=1.5)
    ctl = env.appctl
    assert ctl.ensure()['state'] == 'PROTECTED' and ctl.is_owned()
    assert len(env.launch_calls) == 1
    state.state = 'starting'  # OpenVPN built-in reconnecting; no relaunch yet
    lost = ctl.poll_status()
    assert lost['state'] == 'RECONNECTING' and 'reconnecting' in lost['message'].lower()
    time.sleep(0.1)
    assert len(env.launch_calls) == 1 and state.start_calls == 1
    state.state = 'off'  # OpenVPN process gone: Aevora relaunches its own app
    lost = ctl.poll_status()
    assert lost['state'] == 'RECONNECTING'
    deadline = time.time() + 9.0
    restored = None
    while time.time() < deadline:
        restored = ctl.poll_status()
        if restored['state'] == 'PROTECTED':
            break
        time.sleep(0.05)
    assert restored['state'] == 'PROTECTED', restored
    assert restored['owned'] is True
    assert len(env.launch_calls) >= 2 and state.start_calls >= 2
    ctl.disconnect()
finally:
    server.stop()

# --- user-started session loss is not restarted or disconnected ------------
state = FakeState()
state.state = 'on'
server = FakeRiseupServer(state=state).start()
try:
    env = make_env(server, running=True, api_port=server.port)
    ctl = env.appctl
    assert ctl.ensure()['owned'] is False
    state.state = 'off'
    lost = ctl.poll_status()
    assert lost['state'] == 'RECONNECTING' and 'Reconnect in RiseupVPN' in lost['message']
    time.sleep(0.2)
    assert env.launch_calls == [] and state.start_calls == 0 and state.quit_calls == 0
    assert ctl.disconnect()['left_user_session'] is True
finally:
    server.stop()

# --- API control loss is fail-closed; shutdown option leaves owned session -
state = FakeState()
server = FakeRiseupServer(state=state).start()
try:
    env = make_env(server, tunnel='tun0')
    ctl = env.appctl
    assert ctl.ensure()['state'] == 'PROTECTED'
    state.state = 'on'
    disc = ctl.disconnect(app_quit=True, auto_disconnect=False)
    assert disc['left_connected'] is True and disc['disconnected'] is False
    assert state.state == 'on' and state.quit_calls == 0 and state.stop_calls == 0
finally:
    server.stop()

# --- VpnController: Linux default Riseup, Protected/Unprotected, missing ---
state = FakeState()
server = FakeRiseupServer(state=state).start()
try:
    settings = settings_file('ctl-linux')
    env = make_env(server, settings=settings)
    prompts = []
    ctl = VpnController(settings=settings, platform='linux', riseup_app=env.appctl,
                        prompt=lambda kind, msg: prompts.append((kind, msg)) or False)
    assert ctl.backend() == 'riseup-app'
    assert ctl.ensure_protected() == 'PROTECTED'
    assert ctl.active_backend == 'riseup-app' and ctl.state == 'PROTECTED'
    assert ctl.status.get('tunnel') == 'tun0'
    assert ctl.poll_status() == 'PROTECTED'
    ctl.disconnect()
    assert ctl.state == 'OFF' and ctl.active_backend is None
    assert state.quit_calls == 1
    # Explicit disable: no launch/start.
    settings.setValue('vpn/unprotected', True)
    settings.sync()
    before = (state.start_calls, len(env.launch_calls))
    assert ctl.ensure_protected() == 'UNPROTECTED'
    assert (state.start_calls, len(env.launch_calls)) == before
    settings.setValue('vpn/unprotected', False)
    settings.sync()
finally:
    server.stop()

missing_settings = settings_file('ctl-missing')
missing_appctl = RiseupAppController(missing_settings, platform='linux', detect_fn=missing_detect,
                                     process_fn=lambda: [], route_fn=lambda: [])
prompts = []
ctl = VpnController(settings=missing_settings, platform='linux', riseup_app=missing_appctl,
                    prompt=lambda kind, msg: prompts.append((kind, msg)) or False)
error = expect(VpnError, ctl.ensure_protected)
assert 'https://help.riseup.net/en/vpn/linux' in str(error)
assert prompts and prompts[0][0] == 'download' and ctl.state == 'ERROR'

win_settings = settings_file('ctl-windows-riseup')
win_settings.setValue('vpn/backend', 'riseup-app')
win_settings.sync()
win_ctl = VpnController(settings=win_settings, platform='windows', riseup_app=RiseupAppController(
    win_settings, platform='windows', detect_fn=win_detect(True),
    process_fn=lambda: [], route_fn=lambda: []), prompt=lambda kind, msg: False)
error = expect(VpnError, win_ctl.ensure_protected)
assert 'no kill switch' in str(error) and 'Torrents were not started' in str(error)
assert win_ctl.active_backend is None and win_ctl.state == 'ERROR'

# --- Transfers: Riseup session options, pause/resume, fail-closed ----------
import transfers as transfers_mod


class StubRiseupController:
    def __init__(self, auto=True):
        self.protected = True
        self.state = 'OFF'
        self.process = None
        self.settings = t.settings
        self.ensured = 0
        self.disconnects = 0
        self.fail = False
        self.auto = auto

    def backend(self):
        return 'riseup-app'

    def protected_mode(self):
        return self.protected

    def ensure_protected(self, parent=None):
        self.ensured += 1
        if self.fail:
            raise VpnError('RiseupVPN protection could not be established. Torrent not started.')
        self.state = 'PROTECTED'
        return 'PROTECTED'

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


class FakeRiseupHandle:
    def __init__(self):
        self.paused = False
        self.pauses = 0
        self.resumes = 0

    def set_max_connections(self, n):
        self.mc = n

    def set_max_uploads(self, n):
        self.mu = n

    def status(self):
        return SimpleNamespace(paused=self.paused)

    def pause(self):
        self.pauses += 1
        self.paused = True

    def resume(self):
        self.resumes += 1
        self.paused = False


class FakeRiseupSession:
    remote = False

    def __init__(self, opts):
        self.opts = opts
        self.added = []
        self.settings = []
        self.last_handle = None

    def add_torrent(self, p):
        self.last_handle = FakeRiseupHandle()
        self.added.append(p)
        return self.last_handle

    def remove_torrent(self, h):
        pass

    def apply_settings(self, s):
        self.settings.append(s)


created_opts = []
created_sessions = []
orig_make = transfers_mod.make_session


def fake_make_session(**opts):
    created_opts.append(dict(opts))
    session = FakeRiseupSession(dict(opts))
    created_sessions.append(session)
    return session


transfers_mod.make_session = fake_make_session
t = Transfers(None)
t.vpn.timer.stop()
try:
    magnet = 'magnet:?xt=urn:btih:' + ('c' * 40) + '&dn=RC16+Riseup+Test'
    p = parameters(magnet)
    folder = os.path.join(TEMP, 'riseup-downloads')
    os.makedirs(folder)
    stub = StubRiseupController(auto=True)
    t.vpn_controller = stub
    t.session = None
    t.session_kind = None
    t.jobs.clear()
    t.tree.clear()
    # Fail closed.
    stub.fail = True
    error = expect(VpnError, t.start, p, folder, 'Riseup Test', source=magnet)
    assert stub.ensured == 1 and t.session is None and os.listdir(folder) == []
    assert created_sessions == []
    # Protected Riseup session: discovery/IPv6 off, no adapter interface pin.
    stub.fail = False
    h = t.start(p, folder, 'Riseup Test', source=magnet)
    assert stub.ensured == 2 and len(created_sessions) == 1
    opts = created_opts[-1]
    assert opts['upnp'] is False and opts['natpmp'] is False
    assert opts['lsd'] is False and opts['ipv6'] is False
    assert opts['interface'] == ''  # system default route through RiseupVPN tun
    assert t._session_kind() == 'riseup-app' and t.session is created_sessions[-1]
    assert 'RiseupVPN app protection active' in t.option_note.text()
    # Loss pauses, Resume refused, restoration resumes.
    t._last_vpn_state = 'PROTECTED'
    stub.state = 'RECONNECTING'
    t._check_vpn()
    assert h.pauses == 1 and id(h) in t._vpn_paused_ids
    assert 'RiseupVPN protection is not ready' in t.option_note.text()
    t.tree.setCurrentItem(next(iter(t.jobs.values()))[2])
    t.action('Resume')
    assert h.resumes == 0
    stub.state = 'PROTECTED'
    t._check_vpn()
    assert h.resumes == 1 and 'restored' in t.option_note.text().lower()
    # Switching to unprotected while protected is refused.
    stub.protected = False
    error = expect(VpnError, t.start, p, folder, 'Riseup Switch', source=magnet)
    assert 'VPN-protected torrents' in str(error)
    # Auto-disconnect after last torrent.
    t.finish(next(iter(t.jobs)), 'Complete')
    assert stub.disconnects == 1
    # Auto-disconnect off leaves connection alone.
    t.jobs.clear(); t.tree.clear(); t.session = None; t.session_kind = None
    stub.protected = True
    stub.auto = False
    stub.ensured = 0
    stub.disconnects = 0
    stub.state = 'OFF'
    t.start(p, folder, 'Riseup Test 2', source=magnet)
    assert stub.ensured == 1 and len(created_sessions) == 2
    t.finish(next(iter(t.jobs)), 'Complete')
    assert stub.disconnects == 0
    # ERROR stops the session fail-closed.
    t.jobs.clear(); t.tree.clear(); t.session = None; t.session_kind = None
    stub.auto = True
    stub.disconnects = 0
    t.start(p, folder, 'Riseup Test 3', source=magnet)
    t._last_vpn_state = 'PROTECTED'
    stub.state = 'ERROR'
    t._check_vpn()
    assert 'VPN protection failed' in t.option_note.text()
    assert t.session is None and t.session_kind is None
finally:
    transfers_mod.make_session = orig_make
    t.deleteLater()

print('PASS riseup_detection_official_links_and_static_safety')
print('PASS riseup_token_file_safety_and_route_parser')
print('PASS riseup_api_client_official_endpoints')
print('PASS riseup_auto_launch_connect_verify_owned_disconnect')
print('PASS riseup_user_session_never_disconnected')
print('PASS riseup_running_without_api_fails_closed')
print('PASS riseup_missing_app_official_download_prompt')
print('PASS riseup_windows_android_fail_closed')
print('PASS riseup_conflicting_vpn_not_touched')
print('PASS riseup_manual_fallback_user_owned')
print('PASS riseup_launch_route_token_fail_closed')
print('PASS riseup_failed_startup_firewall_cleanup')
print('PASS riseup_auto_reconnect_owned_only')
print('PASS riseup_shutdown_auto_disconnect_option')
print('PASS riseup_controller_linux_default_unprotected_missing_windows')
print('PASS riseup_transfers_pause_resume_autodisconnect_fail_closed')
print('RC16 RiseupVPN app tests passed: detection, links, API, token, launch, connect, ownership, fail-closed, reconnect, transfers')
