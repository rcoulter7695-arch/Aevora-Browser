# Copyright © 2026 Randall Coulter — GPL-3.0
"""RC16 PrivadoVPN installed-app integration tests.

These tests use a fake local HTTP MCP server that follows the official
PrivadoVPN tools (vpn_connect, vpn_disconnect, vpn_get_status, echo),
a fake adapter lookup and an injected launcher.  They verify detection,
official links, launch, automatic connect, manual fallback, ownership
(never disconnect a user-started session), fail-closed behavior, automatic
reconnect, adapter checks and Windows torrent session binding.

They do NOT claim a live PrivadoVPN Windows leak test was performed.  The
live network/leak test checklist is in VPN.md.
"""
import json
import os
import socket
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent
TEMP = tempfile.mkdtemp(prefix='aevora-rc16-privado-')
os.environ['XDG_DATA_HOME'] = TEMP
os.environ['XDG_CONFIG_HOME'] = TEMP
os.environ['XDG_CACHE_HOME'] = TEMP
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import QSettings
app = QApplication(['AevoraRC16PrivadoTest'])
from privado_app import (PrivadoAppController, PrivadoAppError, PrivadoMcpClient,
                         PrivadoMcpError, detect_privado_app, launch_privado_app,
                         official_download_url, parse_vpn_status, PRIVADO_DOWNLOAD_URLS,
                         PRIVADO_REQUIRED_TOOLS)
from vpn import VpnController, VpnError, PRIVADO_DOWNLOAD_URLS as VPN_DOWNLOAD_URLS
import vpn as vpn_mod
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
        self.tools = list(PRIVADO_REQUIRED_TOOLS) + ['vpn_list_servers', 'echo', 'ping',
                                                      'vpn_toggle_kill_switch', 'vpn_set_protocol']
        self.connected = False
        self.connect_works = True
        self.connect_calls = 0
        self.connect_names = []
        self.disconnect_calls = 0
        self.status_calls = 0
        self.list_calls = 0
        self.init_calls = 0
        self.ip = '203.0.113.25'
        self.kill_switch = True
        self.sse = False
        self.status_mode = 'json'
        self.status_override = None
        self.require_session = True
        self.require_protocol = True
        self.protocol_version = '2025-03-26'
        self.sessions = set()
        self.mcp_name_headers = []

    def status_text(self):
        if self.status_override is not None:
            return self.status_override
        if self.status_mode == 'text':
            if self.connected:
                return ('PrivadoVPN status\nStatus: Connected\nIP: %s\nKill Switch: %s\n'
                        % (self.ip, 'Enabled' if self.kill_switch else 'Disabled'))
            return 'Status: Disconnected\nIP: -\nKill Switch: Disabled'
        return json.dumps({
            'connected': bool(self.connected),
            'state': 'Connected' if self.connected else 'Disconnected',
            'ip': self.ip if self.connected else '',
            'kill_switch': self.kill_switch,
        })


class ReuseHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


class FakePrivadoServer:
    def __init__(self, port=0, state=None):
        self.state = state or FakeState()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, code, obj=None):
                if obj is None:
                    body = b''
                    ctype = None
                elif outer.state.sse and isinstance(obj, dict) and ('result' in obj or 'error' in obj):
                    body = ('event: message\ndata: ' + json.dumps(obj) + '\n\n').encode('utf-8')
                    ctype = 'text/event-stream'
                else:
                    body = json.dumps(obj).encode('utf-8')
                    ctype = 'application/json'
                self.send_response(code)
                if ctype:
                    self.send_header('Content-Type', ctype)
                if code == 200 and 'Mcp-Session-Id' in getattr(self, '_extra_headers', {}):
                    self.send_header('Mcp-Session-Id', self._extra_headers['Mcp-Session-Id'])
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                if body:
                    self.wfile.write(body)

            def do_POST(self):
                self._extra_headers = {}
                if self.path != '/mcp':
                    self._send(404, {'error': 'not found'})
                    return
                try:
                    length = int(self.headers.get('Content-Length', '0'))
                    msg = json.loads(self.rfile.read(length).decode('utf-8'))
                except Exception:
                    self._send(400, {'error': 'bad json'})
                    return
                st = outer.state
                method = msg.get('method', '')
                is_notification = 'id' not in msg
                if method == 'initialize':
                    with st.lock:
                        st.init_calls += 1
                        sid = 'fake-session-%d' % st.init_calls
                        st.sessions.add(sid)
                    self._extra_headers = {'Mcp-Session-Id': sid}
                    resp = {'jsonrpc': '2.0', 'id': msg.get('id'), 'result': {
                        'protocolVersion': st.protocol_version,
                        'capabilities': {'tools': {}},
                        'serverInfo': {'name': 'PrivadoVPN', 'version': '4.2.0'},
                    }}
                    self._send(200, resp)
                    return
                sid = self.headers.get('Mcp-Session-Id', '')
                if method != 'tools/list' and method != 'tools/call':
                    pass
                if st.require_session and (not sid or sid not in st.sessions):
                    self._send(404, {'error': 'session expired'})
                    return
                if st.require_protocol and self.headers.get('MCP-Protocol-Version') != st.protocol_version:
                    self._send(400, {'error': 'missing or wrong protocol header'})
                    return
                if is_notification:
                    self._send(202)
                    return
                rid = msg.get('id')
                if method == 'tools/list':
                    with st.lock:
                        st.list_calls += 1
                        tools = list(st.tools)
                    resp = {'jsonrpc': '2.0', 'id': rid, 'result': {
                        'tools': [{'name': name, 'inputSchema': {'type': 'object'}} for name in tools]}}
                elif method == 'tools/call':
                    params = msg.get('params') or {}
                    name = params.get('name')
                    args = params.get('arguments') or {}
                    with st.lock:
                        st.mcp_name_headers.append(self.headers.get('Mcp-Name', ''))
                        if name not in st.tools:
                            resp = {'jsonrpc': '2.0', 'id': rid, 'result': {
                                'isError': True, 'content': [{'type': 'text', 'text': 'unknown tool'}]}}
                            self._send(200, resp)
                            return
                        if name == 'vpn_get_status':
                            st.status_calls += 1
                            text = st.status_text()
                        elif name == 'vpn_connect':
                            st.connect_calls += 1
                            if st.connect_works:
                                st.connected = True
                                text = json.dumps({'success': True, 'message': 'Connected'})
                            else:
                                text = 'not logged in'
                        elif name == 'vpn_disconnect':
                            st.disconnect_calls += 1
                            st.connected = False
                            text = json.dumps({'success': True, 'message': 'Disconnected'})
                        elif name == 'echo':
                            text = json.dumps({'message': args.get('message', '')})
                        else:
                            text = json.dumps({'ok': True})
                    is_error = (name == 'vpn_connect' and not st.connect_works)
                    resp = {'jsonrpc': '2.0', 'id': rid, 'result': {
                        'isError': is_error,
                        'content': [{'type': 'text', 'text': text}],
                    }}
                else:
                    resp = {'jsonrpc': '2.0', 'id': rid, 'error': {'code': -32601, 'message': 'method not found'}}
                self._send(200, resp)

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


def free_port():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(('127.0.0.1', 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


class AdapterState:
    def __init__(self, ip='10.88.0.2'):
        self.ip = ip
        self.available = True
        self.hint = None

    def __call__(self, hint_ip=None):
        self.hint = hint_ip
        if not self.available or not self.ip:
            return None
        return {'name': 'PrivadoVPN', 'ip': self.ip}


EXE = Path(TEMP) / 'PrivadoVPN.exe'
EXE.write_bytes(b'MZ fake test executable')


def win_detect(installed=True, path=None):
    path = str(path if path is not None else (EXE if installed else ''))

    def detect(platform):
        return {
            'platform': platform,
            'app_supported': platform == 'windows',
            'installed': installed,
            'path': path,
            'official_control': 'mcp',
            'control_available': installed,
            'download_url': PRIVADO_DOWNLOAD_URLS['windows'],
            'download_direct': PRIVADO_DOWNLOAD_URLS['windows_direct'],
            'note': 'test detection',
            'manual_only': False,
        }
    return detect


def settings_file(name):
    return QSettings(os.path.join(TEMP, name + '.ini'), QSettings.Format.IniFormat)


def make_appctl(server, settings=None, detect=None, launch=None, adapter=None,
                platform='windows', port=None, launch_timeout=4.0, connect_timeout=2.0):
    settings = settings or settings_file('appctl-%d' % time.time_ns())
    client = PrivadoMcpClient(port=port or server.port, timeout=1.0)
    appctl = PrivadoAppController(
        settings, platform=platform, client=client,
        detect_fn=detect or win_detect(True), launch_fn=launch,
        adapter_fn=adapter or AdapterState(), port=port or server.port,
        launch_timeout=launch_timeout, connect_timeout=connect_timeout, client_timeout=1.0)
    return appctl


# --- platform detection, official links and static safety checks -----------
win_missing = detect_privado_app('windows', candidates=[str(Path(TEMP) / 'missing.exe')])
assert win_missing['app_supported'] is True and win_missing['installed'] is False
assert win_missing['official_control'] == 'mcp' and win_missing['path'] == ''
assert win_missing['download_url'] == 'https://privadovpn.com/software/windows'
assert win_missing['download_direct'] == 'https://privadovpn.com/apps/win/Setup_PrivadoVPN_latest.exe'
win_found = detect_privado_app('windows', candidates=[str(Path(TEMP) / 'missing.exe'), str(EXE)])
assert win_found['installed'] is True and win_found['path'] == str(EXE)
assert 'MCP Server' in win_found['note']
linux_info = detect_privado_app('linux')
assert linux_info['app_supported'] is False and linux_info['installed'] is False
assert linux_info['manual_only'] is True
assert 'official Linux desktop app' in linux_info['note']
assert 'Premium' in linux_info['note'] or 'premium' in linux_info['note']
assert linux_info['download_url'].startswith('https://privadovpn.com/')
assert detect_privado_app('macos')['app_supported'] is False
assert PRIVADO_DOWNLOAD_URLS['android'].startswith('https://play.google.com/store/apps/details?id=io.privado.android')
assert PRIVADO_DOWNLOAD_URLS['android_apk'] == 'https://privadovpn.com/apps/android/PrivadoVPN.apk'
assert VPN_DOWNLOAD_URLS['windows'] == PRIVADO_DOWNLOAD_URLS['windows']
assert official_download_url('linux').startswith('https://privadovpn.com/')
# The installed-app path uses no keyboard/mouse/UI automation and no remote host.
source = (ROOT / 'desktop' / 'privado_app.py').read_text()
for forbidden in ('pywinauto', 'pyautogui', 'SendKeys', 'keybd_event', 'mouse_event',
                  'xdotool', 'ydotool', 'PIL.ImageGrab', 'uiautomation', 'pywinauto'):
    assert forbidden not in source, forbidden
assert "host != '127.0.0.1'" in source and "PRIVADO_MCP_HOST = '127.0.0.1'" in source
assert launch_privado_app(str(EXE), 'linux') is False
# Official MCP port can differ from the default; Aevora stores a validated 1-65535 value.
port_settings = settings_file('porttest')
port_ctl = PrivadoAppController(port_settings, platform='windows', detect_fn=win_detect(True))
assert port_ctl.port() == 5801
assert port_ctl.set_port(6123) is True and port_ctl.port() == 6123
assert int(port_settings.value('vpn/privadoMcpPort')) == 6123
assert port_ctl.set_port(0) is False and port_ctl.set_port(70000) is False
assert port_ctl.port() == 6123
expect(ValueError, PrivadoMcpClient, port=5801, host='192.0.2.10')
expect(ValueError, PrivadoMcpClient, port=0)
expect(ValueError, PrivadoMcpClient, port=70000)

# --- status parsing --------------------------------------------------------
parsed = parse_vpn_status({'data': {'connected': True, 'ip': '198.51.100.4', 'kill_switch': True}, 'text': ''})
assert parsed['connected'] is True and parsed['ip'] == '198.51.100.4' and parsed['kill_switch'] is True
parsed = parse_vpn_status({'text': 'Status: Connected\nIP: 198.51.100.5\nKill Switch: Enabled'})
assert parsed['connected'] is True and parsed['ip'] == '198.51.100.5' and parsed['kill_switch'] is True
parsed = parse_vpn_status({'text': 'Status: Disconnected\nIP: -\nKill Switch: Disabled'})
assert parsed['connected'] is False and parsed['kill_switch'] is False
parsed = parse_vpn_status({'data': {'connection': {'status': 'Connected', 'ip_address': '203.0.113.9'},
                                    'features': {'kill_switch': {'enabled': True}}}, 'text': ''})
assert parsed['connected'] is True and parsed['ip'] == '203.0.113.9' and parsed['kill_switch'] is True
assert parse_vpn_status({'data': {'username': 'user', 'app_version': '4.2.0'}, 'text': ''})['connected'] is None
parsed = parse_vpn_status({'text': 'PrivadoVPN is not connected'})
assert parsed['connected'] is False

# --- MCP client: official tools only, JSON and SSE, session handling -------
server = FakePrivadoServer().start()
try:
    client = PrivadoMcpClient(port=server.port, timeout=1.0)
    expect(PrivadoMcpError, client.call_tool, 'run_shell_command', {})
    expect(PrivadoMcpError, client.call_tool, 'vpn_toggle_kill_switch_extra', {})
    tools = client.list_tools()
    for required in PRIVADO_REQUIRED_TOOLS:
        assert required in tools
    echo = client.call_tool('echo', {'message': 'aevora-test'})
    assert 'aevora-test' in echo['text']
    server.state.sse = True
    client2 = PrivadoMcpClient(port=server.port, timeout=1.0)
    assert 'vpn_get_status' in client2.list_tools()
    status = client2.call_tool('vpn_get_status', {})
    assert parse_vpn_status(status)['connected'] is False
    server.state.sse = False
    server.state.status_mode = 'text'
    server.state.connected = True
    client3 = PrivadoMcpClient(port=server.port, timeout=1.0)
    status = parse_vpn_status(client3.call_tool('vpn_get_status', {}))
    assert status['connected'] is True and status['ip'] == '203.0.113.25'
    assert status['kill_switch'] is True
    assert 'vpn_get_status' in server.state.mcp_name_headers
    # Session expiry (HTTP 404) is handled by re-initializing once.
    server.state.sessions.clear()
    assert 'vpn_get_status' in client2.list_tools()
finally:
    server.stop()

# --- automatic launch, connect, verify and owned disconnect ---------------
state = FakeState()
adapter = AdapterState()
port = free_port()
launches = []
holder = {}


def launch_that_starts_server(path, platform):
    launches.append((path, platform))
    holder['server'] = FakePrivadoServer(port=port, state=state).start()
    return True


appctl = make_appctl(None, detect=win_detect(True), launch=launch_that_starts_server,
                     adapter=adapter, port=port, launch_timeout=5.0, connect_timeout=2.0)
try:
    result = appctl.ensure()
    assert launches == [(str(EXE), 'windows')]
    assert state.connect_calls == 1 and result['owned'] is True
    assert result['state'] == 'PROTECTED' and result['adapter_ip'] == '10.88.0.2'
    assert appctl.is_active() and appctl.is_owned()
    assert 'connected by Aevora' in result['message']
    # Re-ensuring while active must not connect again or lose ownership.
    result2 = appctl.ensure()
    assert state.connect_calls == 1 and result2['owned'] is True
    res = appctl.poll_status()
    assert res['state'] == 'PROTECTED' and res['adapter_ip'] == '10.88.0.2'
    # Aevora-started connection is disconnected when protection is disabled.
    disc = appctl.disconnect()
    assert disc['disconnected'] is True and state.disconnect_calls == 1
    assert state.connected is False and not appctl.is_active() and not appctl.is_owned()
finally:
    if 'server' in holder:
        holder['server'].stop()

# --- user-started session: never call vpn_disconnect ----------------------
state = FakeState()
state.connected = True
server = FakePrivadoServer(state=state).start()
try:
    adapter = AdapterState()
    appctl = make_appctl(server, adapter=adapter)
    result = appctl.ensure()
    assert state.connect_calls == 0 and result['owned'] is False
    assert 'connected by you' in result['message']
    disc = appctl.disconnect()
    assert state.disconnect_calls == 0 and disc['left_user_session'] is True
    assert state.connected is True  # independent user session left connected
    # Re-ensure a user session then simulate auto-disconnect after torrents:
    # owned remains False, so disconnect still does nothing.
    result = appctl.ensure()
    assert result['owned'] is False
    disc = appctl.disconnect()
    assert state.disconnect_calls == 0 and state.connected is True
finally:
    server.stop()

# --- missing app gives official download link, no launch or connect -------
state = FakeState()
server = FakePrivadoServer(state=state).start()
try:
    launches = []
    appctl = make_appctl(server, detect=win_detect(False), launch=lambda p, pl: launches.append(p) or True)
    error = expect(PrivadoAppError, appctl.ensure)
    assert error.download_needed is True and 'https://privadovpn.com/software/windows' in str(error)
    assert launches == [] and state.connect_calls == 0 and not appctl.is_active()
finally:
    server.stop()

# --- MCP disabled/unreachable: launch, prompt manual, keep paused ----------
state = FakeState()
port = free_port()
launches = []
prompts = []
appctl = make_appctl(None, detect=win_detect(True), launch=lambda p, pl: launches.append(p) or True,
                     adapter=AdapterState(), port=port, launch_timeout=0.7, connect_timeout=0.6)
error = expect(PrivadoAppError, appctl.ensure, prompt=lambda kind, msg: prompts.append((kind, msg)) or False)
assert launches == [str(EXE)]
assert prompts and prompts[0][0] == 'mcp' and 'MCP Server' in prompts[0][1]
assert 'Torrents stay paused' in str(error) and not appctl.is_active() and state.connect_calls == 0

# --- auto-connect failure: prompt manual; manual connect is user-owned -----
state = FakeState()
state.connect_works = False
server = FakePrivadoServer(state=state).start()
try:
    adapter = AdapterState()
    prompts = []
    appctl = make_appctl(server, adapter=adapter, connect_timeout=0.6)
    error = expect(PrivadoAppError, appctl.ensure,
                   prompt=lambda kind, msg: prompts.append((kind, msg)) or False)
    assert prompts and prompts[0][0] == 'manual'
    assert 'could not connect PrivadoVPN automatically' in str(error)
    assert not appctl.is_active() and not appctl.is_owned()
    assert state.connect_calls == 1 and state.disconnect_calls == 0

    def manual_connect(kind, msg):
        prompts.append((kind, msg))
        state.connected = True  # user connected in PrivadoVPN manually
        return True

    result = appctl.ensure(prompt=manual_connect)
    assert result['state'] == 'PROTECTED' and result['owned'] is False
    assert state.disconnect_calls == 0
    disc = appctl.disconnect()
    assert state.disconnect_calls == 0 and disc['left_user_session'] is True
    assert state.connected is True
finally:
    server.stop()

# --- missing required official tools fails closed --------------------------
state = FakeState()
state.tools = ['vpn_get_status']
server = FakePrivadoServer(state=state).start()
try:
    appctl = make_appctl(server)
    error = expect(PrivadoAppError, appctl.ensure)
    assert 'missing required official tools' in str(error) and 'vpn_connect' in str(error)
    assert state.connect_calls == 0 and not appctl.is_active()
finally:
    server.stop()

# --- adapter missing fails closed; owned connection is restored ------------
state = FakeState()
server = FakePrivadoServer(state=state).start()
try:
    adapter = AdapterState()
    adapter.available = False
    appctl = make_appctl(server, adapter=adapter, connect_timeout=1.0)
    error = expect(PrivadoAppError, appctl.ensure)
    assert 'no active PrivadoVPN network adapter' in str(error)
    assert state.connect_calls == 1 and state.disconnect_calls == 1
    assert state.connected is False and not appctl.is_active()
finally:
    server.stop()

# --- adapter missing while connected (user session) does not disconnect ----
state = FakeState()
state.connected = True
server = FakePrivadoServer(state=state).start()
try:
    adapter = AdapterState()
    adapter.available = False
    appctl = make_appctl(server, adapter=adapter)
    error = expect(PrivadoAppError, appctl.ensure)
    assert 'no active PrivadoVPN network adapter' in str(error)
    assert state.connect_calls == 0 and state.disconnect_calls == 0 and state.connected is True
finally:
    server.stop()

# --- automatic reconnect and pause on loss ---------------------------------
state = FakeState()
state.connected = False
server = FakePrivadoServer(state=state).start()
try:
    adapter = AdapterState()
    appctl = make_appctl(server, adapter=adapter)
    assert appctl.ensure()['owned'] is True
    assert state.connect_calls == 1
    state.connected = False
    lost = appctl.poll_status()
    assert lost['state'] == 'RECONNECTING' and 'disconnected' in lost['message'].lower()
    deadline = time.time() + 4.0
    restored = None
    while time.time() < deadline:
        restored = appctl.poll_status()
        if restored['state'] == 'PROTECTED':
            break
        time.sleep(0.05)
    assert restored['state'] == 'PROTECTED', restored
    assert state.connect_calls >= 2 and restored['owned'] is True
    # MCP control lost: paused state (no fake server calls succeed).
    server.stop()
    lost = appctl.poll_status()
    assert lost['state'] == 'RECONNECTING' and 'not answering' in lost['message'].lower()
    assert appctl.disconnect()['disconnected'] is False  # server is down
    server = FakePrivadoServer(state=state).start()  # ensure finally stop is safe
finally:
    try:
        server.stop()
    except Exception:
        pass

# --- adapter IP change stops protection (fail closed) ----------------------
state = FakeState()
state.connected = True
state.status_mode = 'text'
server = FakePrivadoServer(state=state).start()
try:
    adapter = AdapterState()
    appctl = make_appctl(server, adapter=adapter)
    assert appctl.ensure()['state'] == 'PROTECTED'
    adapter.ip = '10.88.0.9'
    changed = appctl.poll_status()
    assert changed['state'] == 'ERROR' and 'adapter address changed' in changed['message']
    assert changed['adapter_ip'] == '10.88.0.9'
finally:
    server.stop()

# --- unknown/unparseable status fails closed (manual fallback, no start) ---
state = FakeState()
state.status_override = 'Unable to determine status'
server = FakePrivadoServer(state=state).start()
try:
    prompts = []
    appctl = make_appctl(server, connect_timeout=0.5)
    error = expect(PrivadoAppError, appctl.ensure,
                   prompt=lambda kind, msg: prompts.append((kind, msg)) or False)
    assert prompts and prompts[0][0] == 'manual'
    assert 'did not become connected automatically' in str(error)
    assert not appctl.is_active()
finally:
    server.stop()

# --- VpnController: Windows default backend, Protected/Unprotected, links --
state = FakeState()
state.connected = False
server = FakePrivadoServer(state=state).start()
try:
    settings = settings_file('ctl-windows')
    adapter = AdapterState()
    appctl = make_appctl(server, settings=settings, adapter=adapter)
    prompts = []
    ctl = VpnController(settings=settings, platform='windows', privado_app=appctl,
                        prompt=lambda kind, msg: prompts.append((kind, msg)) or False)
    assert ctl.backend() == 'privado-app'
    assert ctl.failure_mode() == 'pause'
    err = expect(VpnError, ctl.set_failure_mode, 'continue', confirmed=True)
    assert 'isolated Linux VPN worker' in str(err)
    panel_win = vpn_mod.VpnPanel(ctl)
    panel_win.timer.stop()
    assert panel_win.failure_combo.findData('continue') == -1
    assert panel_win.failure_combo.findData('pause') >= 0
    panel_win.deleteLater()
    assert ctl.ensure_protected() == 'PROTECTED'
    assert ctl.active_backend == 'privado-app' and ctl.app_adapter_ip() == '10.88.0.2'
    assert ctl.poll_status() == 'PROTECTED' and ctl.state == 'PROTECTED'
    ctl.disconnect()
    assert ctl.state == 'OFF' and ctl.active_backend is None
    assert state.disconnect_calls == 1
    # User disables protection explicitly: no app connect/launch.
    settings.setValue('vpn/unprotected', True)
    settings.sync()
    before = state.connect_calls
    assert ctl.ensure_protected() == 'UNPROTECTED'
    assert state.connect_calls == before
    settings.setValue('vpn/unprotected', False)
    settings.sync()
    # Explicit backend switch to Linux helper on Windows is blocked clearly.
    ctl.set_backend('wireguard')
    assert ctl.backend() == 'wireguard'
    ctl.store = None
finally:
    server.stop()

# --- VpnController: missing app prompts official download URL --------------
server = FakePrivadoServer().start()
try:
    settings = settings_file('ctl-missing')
    appctl = make_appctl(server, settings=settings, detect=win_detect(False))
    prompts = []
    ctl = VpnController(settings=settings, platform='windows', privado_app=appctl,
                        prompt=lambda kind, msg: prompts.append((kind, msg)) or False)
    error = expect(VpnError, ctl.ensure_protected)
    assert 'https://privadovpn.com/software/windows' in str(error)
    assert prompts and prompts[0][0] == 'download'
    assert ctl.state == 'ERROR' and ctl.active_backend is None
finally:
    server.stop()

# --- VpnController: Linux app method is unavailable and fail-closed --------
linux_info = detect_privado_app('linux')
settings = settings_file('ctl-linux')
settings.setValue('vpn/backend', 'privado-app')
settings.sync()
linux_appctl = PrivadoAppController(settings, platform='linux',
                                    detect_fn=lambda platform: detect_privado_app(platform))
linux_ctl = VpnController(settings=settings, platform='linux', privado_app=linux_appctl,
                          prompt=lambda kind, msg: False)
error = expect(VpnError, linux_ctl.ensure_protected)
assert 'official Linux desktop app' in str(error) and 'Torrents were not started' in str(error)
assert linux_ctl.active_backend is None and linux_ctl.state == 'ERROR'

# --- Transfers: app-protected session binding and pause/resume/fail-closed --
import transfers as transfers_mod


class StubAppController:
    def __init__(self, auto=True):
        self.protected = True
        self.state = 'OFF'
        self.process = None
        self.settings = t.settings
        self.ensured = 0
        self.disconnects = 0
        self.fail = False
        self.auto = auto
        self.adapter = '10.88.0.2'

    def backend(self):
        return 'privado-app'

    def protected_mode(self):
        return self.protected

    def ensure_protected(self, parent=None):
        self.ensured += 1
        if self.fail:
            raise VpnError('PrivadoVPN protection could not be established. Torrent not started.')
        self.state = 'PROTECTED'
        return 'PROTECTED'

    def app_adapter_ip(self):
        return self.adapter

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


class FakeAppHandle:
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


class FakeAppSession:
    remote = False

    def __init__(self, opts):
        self.opts = opts
        self.added = []
        self.settings = []
        self.last_handle = None

    def add_torrent(self, p):
        self.last_handle = FakeAppHandle()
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
    session = FakeAppSession(dict(opts))
    created_sessions.append(session)
    return session


transfers_mod.make_session = fake_make_session
t = Transfers(None)
t.vpn.timer.stop()
try:
    magnet = 'magnet:?xt=urn:btih:' + ('b' * 40) + '&dn=RC16+Privado+Test'
    p = parameters(magnet)
    folder = os.path.join(TEMP, 'privado-downloads')
    os.makedirs(folder)
    stub = StubAppController(auto=True)
    t.vpn_controller = stub
    t.session = None
    t.session_kind = None
    t.jobs.clear()
    t.tree.clear()
    # Fail closed: no session and no folder created when protection fails.
    stub.fail = True
    error = expect(VpnError, t.start, p, folder, 'Privado Test', source=magnet)
    assert stub.ensured == 1 and t.session is None and os.listdir(folder) == []
    assert created_sessions == []
    # Protected app start: session is bound only to the adapter and discovery off.
    stub.fail = False
    h = t.start(p, folder, 'Privado Test', source=magnet)
    assert stub.ensured == 2 and len(created_sessions) == 1
    opts = created_opts[-1]
    assert opts['interface'] == '10.88.0.2'
    assert opts['upnp'] is False and opts['natpmp'] is False
    assert opts['lsd'] is False and opts['ipv6'] is False
    assert t._session_kind() == 'privado-app' and t.session is created_sessions[-1]
    assert t.session.added == [p] and len(t.jobs) == 1
    # Protection loss pauses running torrents; resume refused; restore resumes.
    t._last_vpn_state = 'PROTECTED'
    stub.state = 'RECONNECTING'
    t._check_vpn()
    assert h.pauses == 1 and id(h) in t._vpn_paused_ids
    assert 'PrivadoVPN protection is not ready' in t.option_note.text()
    t.tree.setCurrentItem(next(iter(t.jobs.values()))[2])
    t.action('Resume')
    assert h.resumes == 0
    stub.state = 'PROTECTED'
    t._check_vpn()
    assert h.resumes == 1 and not t._vpn_paused_ids and 'restored' in t.option_note.text().lower()
    assert 'PrivadoVPN app connected' in t.vpn_summary.text()
    assert 'not an OS kill switch' in t.vpn_summary.text()
    # Switching to unprotected while a protected torrent is active is refused.
    stub.protected = False
    error = expect(VpnError, t.start, p, folder, 'Protected Switch', source=magnet)
    assert 'VPN-protected torrents' in str(error)
    # Finish last torrent with auto-disconnect enabled calls controller.disconnect.
    t.finish(next(iter(t.jobs)), 'Complete')
    assert stub.disconnects == 1
    # With auto-disconnect disabled, finish leaves the connection alone.
    t.jobs.clear(); t.tree.clear(); t.session = None; t.session_kind = None
    stub.protected = True
    stub.auto = False
    stub.ensured = 0
    stub.disconnects = 0
    stub.state = 'OFF'
    h2 = t.start(p, folder, 'Privado Test 2', source=magnet)
    assert stub.ensured == 1 and len(created_sessions) == 2
    t.finish(next(iter(t.jobs)), 'Complete')
    assert stub.disconnects == 0
    # Adapter IP change during active torrent stops torrents (fail closed).
    t.jobs.clear(); t.tree.clear(); t.session = None; t.session_kind = None
    stub.auto = True
    stub.disconnects = 0
    h3 = t.start(p, folder, 'Privado Test 3', source=magnet)
    t._last_vpn_state = 'PROTECTED'
    stub.state = 'ERROR'
    t._check_vpn()
    assert 'VPN protection failed' in t.option_note.text()
    assert t.session is None and t.session_kind is None
    assert stub.disconnects >= 1
finally:
    transfers_mod.make_session = orig_make
    t.deleteLater()

print('PASS privado_platform_detection_and_official_links')
print('PASS privado_mcp_client_official_tools_json_sse_session')
print('PASS privado_status_parsing_variants')
print('PASS privado_auto_launch_connect_verify_owned_disconnect')
print('PASS privado_user_session_never_disconnected')
print('PASS privado_missing_app_official_download_prompt')
print('PASS privado_mcp_unreachable_manual_prompt_paused')
print('PASS privado_auto_connect_failure_manual_fallback')
print('PASS privado_missing_tools_fail_closed')
print('PASS privado_adapter_missing_fail_closed')
print('PASS privado_auto_reconnect_and_adapter_change')
print('PASS privado_unparseable_status_fail_closed')
print('PASS privado_controller_windows_linux_and_unprotected')
print('PASS privado_transfers_adapter_binding_pause_resume_fail_closed')
print('RC16 PrivadoVPN app tests passed: detection, links, MCP, launch, connect, ownership, fail-closed, reconnect, isolation binding')
