# Copyright © 2026 Randall Coulter — GPL-3.0
"""PrivadoVPN installed-app protection for Aevora.

This module uses only the official PrivadoVPN controls that the provider
documents for third-party automation:

* Windows app (version 4.1+): the local MCP server built into the app
  (http://127.0.0.1:5801/mcp, localhost only, enabled by the user in
  Settings > Application > MCP Server).  The client uses the standard MCP
  JSON-RPC methods initialize, tools/list and tools/call with the documented
  tools vpn_connect, vpn_disconnect, vpn_get_status and echo.

It does not read PrivadoVPN credentials, inspect app memory, send keyboard or
mouse input, click UI controls, bypass plan limits, or use untrusted VPN
servers.  Linux has no official PrivadoVPN desktop app.  Android has no
official third-party control API and Aevora Android has no torrent engine.

Protection is fail-closed: a torrent starts only after vpn_get_status reports
connected AND a local PrivadoVPN network adapter is present.  If the status
cannot be verified or the connection is lost, torrents pause and Aevora keeps
only the torrent traffic bound to the PrivadoVPN adapter.

The Windows live network/leak test with a real PrivadoVPN installation has
not been completed in RC16.  Automated tests use a fake local MCP server and
fake adapter.  Do not describe this path as live-verified until the checklist
in VPN.md is completed.
"""
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

PRIVADO_DOWNLOAD_URLS = {
    'windows': 'https://privadovpn.com/software/windows',
    'windows_direct': 'https://privadovpn.com/apps/win/Setup_PrivadoVPN_latest.exe',
    'linux': 'https://privadovpn.com/software/',
    'linux_setup_article': 'https://support.privadovpn.com/kb/article/359-linux-openvpn-setup/',
    'android': 'https://play.google.com/store/apps/details?id=io.privado.android',
    'android_apk': 'https://privadovpn.com/apps/android/PrivadoVPN.apk',
    'macos': 'https://privadovpn.com/software/macos',
    'software': 'https://privadovpn.com/software/',
}
PRIVADO_MCP_HOST = '127.0.0.1'
PRIVADO_MCP_PORT = 5801
PRIVADO_MCP_PATH = '/mcp'
PRIVADO_MCP_PROTOCOL = '2024-11-05'
PRIVADO_REQUIRED_TOOLS = ('vpn_connect', 'vpn_disconnect', 'vpn_get_status')
PRIVADO_ALLOWED_TOOLS = frozenset((
    'vpn_connect', 'vpn_disconnect', 'vpn_get_status', 'vpn_list_servers',
    'echo', 'ping', 'vpn_toggle_kill_switch', 'vpn_set_protocol', 'delay',
))
PRIVADO_APP_NAMES = ('PrivadoVPN.exe',)


class PrivadoAppError(RuntimeError):
    def __init__(self, message, download_needed=False):
        super().__init__(message)
        self.download_needed = bool(download_needed)


class PrivadoMcpError(RuntimeError):
    pass


def current_platform():
    if sys.platform.startswith('win') or os.name == 'nt':
        return 'windows'
    if sys.platform == 'darwin':
        return 'macos'
    return 'linux'


def official_download_url(platform=None):
    platform = platform or current_platform()
    return PRIVADO_DOWNLOAD_URLS.get(platform, PRIVADO_DOWNLOAD_URLS['software'])


def _registry_candidates():
    """Return candidate PrivadoVPN.exe paths from Windows uninstall keys."""
    found = []
    if os.name != 'nt':
        return found
    try:
        import winreg
    except Exception:
        return found
    locations = (
        (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall'),
        (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall'),
        (winreg.HKEY_CURRENT_USER, r'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall'),
    )
    for hive, path in locations:
        try:
            with winreg.OpenKey(hive, path) as root:
                for index in range(winreg.QueryInfoKey(root)[0]):
                    try:
                        with winreg.OpenKey(root, winreg.EnumKey(root, index)) as key:
                            def value(name):
                                try:
                                    return winreg.QueryValueEx(key, name)[0]
                                except OSError:
                                    return ''
                            display = str(value('DisplayName') or '')
                            if 'privado' not in display.lower():
                                continue
                            icon = str(value('DisplayIcon') or '').split(',')[0].strip().strip('"')
                            if icon.lower().endswith('.exe'):
                                found.append(icon)
                            install = str(value('InstallLocation') or '').strip().strip('"')
                            if install:
                                base = install.rstrip('\\/')
                                found.extend([
                                    base + r'\PrivadoVPN.exe',
                                    base + r'\PrivadoVPN\PrivadoVPN.exe',
                                ])
                    except OSError:
                        continue
        except OSError:
            continue
    return found


def _windows_candidates():
    paths = []
    env = os.environ
    for envname in ('ProgramFiles', 'ProgramFiles(x86)', 'LOCALAPPDATA'):
        base = env.get(envname)
        if not base:
            continue
        for sub in (('PrivadoVPN', 'PrivadoVPN.exe'),
                    ('PrivadoVPN', 'PrivadoVPN', 'PrivadoVPN.exe'),
                    ('Programs', 'PrivadoVPN', 'PrivadoVPN.exe'),
                    ('PrivadoVPN', 'Programs', 'PrivadoVPN.exe')):
            paths.append(os.path.join(base, *sub))
    paths.extend(_registry_candidates())
    return paths


def detect_privado_app(platform=None, candidates=None):
    """Detect the official PrivadoVPN app and describe available controls.

    candidates is for tests: a list of candidate executable paths on Windows.
    """
    platform = platform or current_platform()
    if platform == 'windows':
        paths = list(candidates) if candidates is not None else _windows_candidates()
        found = ''
        for candidate in paths:
            if candidate and os.path.isfile(str(candidate)):
                found = str(candidate)
                break
        if found:
            note = ('PrivadoVPN app detected at %s. Automatic control uses the official '
                    'local MCP server: enable it in PrivadoVPN under Settings > Application > '
                    'MCP Server (default port %d) and click Save.' % (found, PRIVADO_MCP_PORT))
        else:
            note = ('PrivadoVPN app was not found in the standard Windows install locations. '
                    'Install the official app from the official PrivadoVPN Windows page and enable '
                    'its MCP Server (Settings > Application) so Aevora can verify the VPN.')
        return {
            'platform': 'windows',
            'app_supported': True,
            'installed': bool(found),
            'path': found,
            'official_control': 'mcp',
            'control_available': bool(found),
            'download_url': PRIVADO_DOWNLOAD_URLS['windows'],
            'download_direct': PRIVADO_DOWNLOAD_URLS['windows_direct'],
            'note': note,
            'manual_only': False,
        }
    if platform == 'linux':
        return {
            'platform': 'linux',
            'app_supported': False,
            'installed': False,
            'path': '',
            'official_control': None,
            'control_available': False,
            'download_url': PRIVADO_DOWNLOAD_URLS['linux'],
            'download_direct': '',
            'note': ('PrivadoVPN does not offer an official Linux desktop app. Its support page says '
                     'Linux is not supported for Free accounts; Premium Linux setup is manual OpenVPN '
                     '(%s), which Aevora does not automate. Use an official paid WireGuard config '
                     'for isolated torrent protection on Linux, or choose explicit Unprotected mode.'
                     % PRIVADO_DOWNLOAD_URLS['linux_setup_article']),
            'manual_only': True,
        }
    if platform == 'macos':
        return {
            'platform': 'macos',
            'app_supported': False,
            'installed': False,
            'path': '',
            'official_control': 'mcp',
            'control_available': False,
            'download_url': PRIVADO_DOWNLOAD_URLS['macos'],
            'download_direct': '',
            'note': ('PrivadoVPN offers a macOS app with the local MCP server, but Aevora torrent '
                     'protection is not available on macOS. Use explicit Unprotected mode or a '
                     'supported platform.'),
            'manual_only': True,
        }
    return {
        'platform': platform,
        'app_supported': False,
        'installed': False,
        'path': '',
        'official_control': None,
        'control_available': False,
        'download_url': PRIVADO_DOWNLOAD_URLS['software'],
        'download_direct': '',
        'note': 'PrivadoVPN app protection is not available on this platform.',
        'manual_only': True,
    }


def launch_privado_app(path, platform=None):
    """Launch the installed PrivadoVPN app.  Returns True if launch succeeded."""
    platform = platform or current_platform()
    if platform != 'windows' or not path or not os.path.isfile(str(path)):
        return False
    if os.name == 'nt':
        try:
            os.startfile(str(path))
            return True
        except Exception:
            pass
        try:
            flags = (getattr(subprocess, 'DETACHED_PROCESS', 0)
                     | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0))
            subprocess.Popen([str(path)], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             close_fds=True, creationflags=flags)
            return True
        except Exception:
            return False
    return False


def find_privado_adapter(hint_ip=None, platform=None):
    """Find the active PrivadoVPN network adapter IPv4 address on Windows.

    Only an adapter whose name/description contains 'privado' is accepted.
    hint_ip is used only when it equals a local adapter IPv4 address (some
    status formats report a local tunnel address instead of the public IP).
    """
    platform = platform or current_platform()
    if platform != 'windows':
        return None
    try:
        from PyQt6.QtNetwork import QNetworkInterface
    except Exception:
        return None
    hint = (hint_ip or '').strip()
    fallback = None
    try:
        interfaces = QNetworkInterface.allInterfaces()
    except Exception:
        return None
    for iface in interfaces:
        try:
            up = bool(iface.flags() & QNetworkInterface.InterfaceFlag.IsUp)
        except Exception:
            up = False
        if not up:
            continue
        try:
            names = [iface.name() or '', iface.humanReadableName() or '']
        except Exception:
            names = [iface.name() or '']
        is_privado = any('privado' in name.lower() for name in names)
        display = ''
        try:
            display = iface.humanReadableName() or iface.name() or 'PrivadoVPN'
        except Exception:
            display = 'PrivadoVPN'
        for entry in iface.addressEntries():
            try:
                ip = entry.ip().toString()
                if ':' in ip or entry.ip().isLoopback() or entry.ip().isUnspecified():
                    continue
            except Exception:
                continue
            if is_privado:
                return {'name': display, 'ip': ip}
            if hint and ip == hint and fallback is None:
                fallback = {'name': display, 'ip': ip}
    return fallback


def parse_vpn_status(tool_result):
    """Parse vpn_get_status output from either JSON or human-readable text."""
    if isinstance(tool_result, dict) and any(k in tool_result for k in ('data', 'text', 'structured', 'raw')):
        data = tool_result.get('data')
        if data is None:
            data = tool_result.get('structured')
        text = tool_result.get('text') or ''
        raw = tool_result.get('raw') if tool_result.get('raw') is not None else (data if data is not None else text)
    else:
        data = tool_result
        text = tool_result if isinstance(tool_result, str) else ''
        raw = tool_result
    flat = {}
    connected = None
    ip = ''
    kill_switch = None
    state_text = ''

    def norm(key):
        return re.sub(r'[^a-z0-9]+', '_', str(key).lower()).strip('_')

    def flatten(obj, prefix='', out=None):
        if out is None:
            out = {}
        if isinstance(obj, dict):
            for key, value in obj.items():
                nk = norm(key)
                if not nk:
                    continue
                full = (prefix + '_' + nk).strip('_') if prefix else nk
                if isinstance(value, (dict, list)):
                    flatten(value, full, out)
                else:
                    out.setdefault(full, value)
                    out.setdefault(nk, value)
        elif isinstance(obj, list):
            for item in obj:
                flatten(item, prefix, out)
        return out

    def bool_value(value):
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            if value in (0, 1):
                return bool(value)
            return None
        if isinstance(value, str):
            s = value.strip().lower()
            if s in ('true', 'yes', 'on', 'enabled', 'active', '1', 'connected', 'up', 'protected'):
                return True
            if s in ('false', 'no', 'off', 'disabled', 'inactive', '0', 'disconnected', 'down', 'none'):
                return False
        return None

    def state_value(value):
        s = str(value).strip().lower()
        if not s:
            return None
        if any(token in s for token in ('disconnect', 'not connected', 'no connection', 'inactive',
                                         'offline', 'failed', 'error', 'connecting', 'reconnecting',
                                         'initializing', 'starting', 'pending')):
            return False
        if any(token in s for token in ('connected', 'active', 'protected', 'online', 'enabled', 'true')):
            return True
        if s in ('on', 'up'):
            return True
        if s in ('off', 'down'):
            return False
        return None

    ip_pattern = re.compile(r'(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])')

    if isinstance(data, (dict, list)):
        flat = flatten(data)
        for key in ('connected', 'is_connected', 'vpn_connected', 'connection_connected', 'connection'):
            if key in flat and not isinstance(flat[key], (dict, list)):
                b = bool_value(flat[key])
                if b is not None:
                    connected = b
                    break
        if connected is None:
            for key in ('connection_state', 'connection_status', 'vpn_status', 'vpn_state', 'state', 'status'):
                if key in flat and not isinstance(flat[key], (dict, list)):
                    state_text = str(flat[key])
                    b = bool_value(flat[key])
                    if b is None:
                        b = state_value(flat[key])
                    if b is not None:
                        connected = b
                        break
        if connected is None:
            for key, value in flat.items():
                if ('status' in key or 'state' in key) and isinstance(value, str):
                    b = state_value(value)
                    if b is not None:
                        state_text = value
                        connected = b
                        break
        for key, value in flat.items():
            if not isinstance(value, str):
                continue
            if key == 'ip' or key.endswith('_ip') or 'ip_address' in key or key in ('ipv4', 'ipv6'):
                match = ip_pattern.search(value)
                if match:
                    ip = match.group(0)
                    break
        for key, value in flat.items():
            if 'kill' in key:
                b = bool_value(value)
                if b is not None:
                    kill_switch = b
                    break
    if data is not None and not isinstance(data, (dict, list)):
        text = str(data)
    if connected is None and text:
        low = text.lower()
        for line in text.splitlines():
            ll = line.strip().lower()
            if not ll:
                continue
            if 'kill switch' in ll or 'kill_switch' in ll:
                if any(w in ll for w in ('off', 'disabled', 'false', 'no')):
                    kill_switch = False
                elif any(w in ll for w in ('on', 'enabled', 'true', 'yes')):
                    kill_switch = True
            if not ip:
                match = ip_pattern.search(line)
                if match:
                    ip = match.group(0)
            if connected is None and any(k in ll for k in ('connected', 'status', 'state')):
                value = line.split(':', 1)[1] if ':' in line else line
                b = bool_value(value)
                if b is None:
                    b = state_value(value)
                if b is not None:
                    connected = b
                    state_text = line.strip()
        if connected is None:
            match = re.search(r'(?:status|state|connection)\s*[:=]\s*([^\n\r,;]+)', low)
            if match:
                state_text = match.group(1).strip()
                connected = state_value(match.group(1))
        if connected is None:
            if 'not connected' in low or 'disconnected' in low:
                connected = False
            elif re.search(r'\bconnected\b', low):
                connected = True
        if not ip:
            match = ip_pattern.search(text)
            if match:
                ip = match.group(0)
    return {
        'connected': connected,
        'ip': ip,
        'kill_switch': kill_switch,
        'state_text': state_text,
        'raw': raw,
    }


def _parse_rpc_body(body, content_type, request_id=None):
    text = body.decode('utf-8', 'replace').strip() if isinstance(body, (bytes, bytearray)) else str(body or '').strip()
    if not text:
        return None
    ctype = (content_type or '').lower()
    if 'text/event-stream' in ctype or text.startswith('data:') or '\ndata:' in text:
        data_lines = []
        for raw in text.splitlines():
            line = raw.strip()
            if line.startswith('data:'):
                data_lines.append(line[5:].strip())
        candidates = []
        if data_lines:
            candidates.append('\n'.join(data_lines))
            candidates.append(''.join(data_lines))
            candidates.extend(data_lines)
        for candidate in candidates:
            if not candidate:
                continue
            try:
                obj = json.loads(candidate)
            except Exception:
                continue
            if request_id is None:
                return obj
            if isinstance(obj, dict) and obj.get('id') == request_id:
                return obj
        raise PrivadoMcpError('PrivadoVPN MCP event stream had no readable response.')
    try:
        return json.loads(text)
    except Exception:
        raise PrivadoMcpError('PrivadoVPN MCP returned invalid JSON.')


class PrivadoMcpClient:
    """Small standard MCP Streamable HTTP client for the local PrivadoVPN app."""

    def __init__(self, port=PRIVADO_MCP_PORT, timeout=2.0, host=PRIVADO_MCP_HOST, opener=None):
        if host != '127.0.0.1':
            raise ValueError('PrivadoVPN MCP control is localhost-only (127.0.0.1).')
        try:
            port = int(port)
        except Exception:
            raise ValueError('Invalid PrivadoVPN MCP port.')
        if not 1 <= port <= 65535:
            raise ValueError('PrivadoVPN MCP port must be between 1 and 65535.')
        self.host = host
        self.port = port
        self.timeout = float(timeout)
        self.endpoint = 'http://%s:%d%s' % (host, port, PRIVADO_MCP_PATH)
        self._opener = opener or urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self._next_id = 0
        self.session_id = None
        self.protocol_version = PRIVADO_MCP_PROTOCOL
        self._initialized = False

    def _id(self):
        self._next_id += 1
        return self._next_id

    def _headers(self, initialized=False, extra=None):
        headers = {
            'Content-Type': 'application/json',
            'Accept': 'application/json, text/event-stream',
        }
        if self.session_id:
            headers['Mcp-Session-Id'] = self.session_id
        if initialized:
            headers['MCP-Protocol-Version'] = self.protocol_version
        if extra:
            headers.update(extra)
        return headers

    def _post(self, payload, timeout=None, initialized=False, extra_headers=None):
        req = urllib.request.Request(
            self.endpoint, data=json.dumps(payload).encode('utf-8'),
            headers=self._headers(initialized=initialized, extra=extra_headers), method='POST')
        try:
            with self._opener.open(req, timeout=self.timeout if timeout is None else timeout) as resp:
                sid = resp.headers.get('Mcp-Session-Id') or resp.headers.get('mcp-session-id')
                if sid:
                    self.session_id = sid
                body = resp.read(2 * 1024 * 1024)
                return resp.status, resp.headers.get('Content-Type', ''), body
        except urllib.error.HTTPError as exc:
            body = b''
            try:
                body = exc.read(65536)
            except Exception:
                pass
            detail = body.decode('utf-8', 'replace')[:160].strip()
            raise PrivadoMcpError('PrivadoVPN MCP HTTP %s%s' % (exc.code, (': ' + detail) if detail else ''))
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, 'reason', exc)
            raise PrivadoMcpError('PrivadoVPN MCP server is not reachable at %s (%s)' % (self.endpoint, str(reason)[:120]))

    def _rpc_once(self, method, params=None, timeout=None, notification=False, extra_headers=None):
        payload = {'jsonrpc': '2.0', 'method': method}
        if not notification:
            payload['id'] = self._id()
        if params is not None:
            payload['params'] = params
        status, ctype, body = self._post(payload, timeout=timeout,
                                         initialized=self._initialized,
                                         extra_headers=extra_headers)
        if notification:
            return None
        obj = _parse_rpc_body(body, ctype, payload['id'])
        if not isinstance(obj, dict):
            raise PrivadoMcpError('PrivadoVPN MCP response was not a JSON object.')
        if obj.get('error'):
            err = obj['error']
            msg = err.get('message') if isinstance(err, dict) else str(err)
            raise PrivadoMcpError('PrivadoVPN MCP error: %s' % str(msg)[:220])
        if obj.get('id') != payload['id']:
            raise PrivadoMcpError('PrivadoVPN MCP response id did not match.')
        return obj.get('result')

    def _rpc(self, method, params=None, timeout=None, notification=False, extra_headers=None, retry=True):
        try:
            return self._rpc_once(method, params, timeout, notification, extra_headers)
        except PrivadoMcpError as exc:
            if retry and not notification and self._initialized and ('HTTP 404' in str(exc) or 'HTTP 400' in str(exc)):
                self.reset()
                self.initialize(timeout=timeout)
                return self._rpc_once(method, params, timeout, notification, extra_headers)
            raise

    def reset(self):
        self.session_id = None
        self.protocol_version = PRIVADO_MCP_PROTOCOL
        self._initialized = False
        self._next_id = 0

    def initialize(self, timeout=None):
        self._initialized = False
        result = self._rpc_once('initialize', {
            'protocolVersion': self.protocol_version,
            'capabilities': {},
            'clientInfo': {'name': 'Aevora', 'version': '1.0.0-rc16'},
        }, timeout=timeout)
        if isinstance(result, dict):
            version = result.get('protocolVersion')
            if isinstance(version, str) and version:
                self.protocol_version = version
        self._initialized = True
        try:
            self._rpc_once('notifications/initialized', None, timeout=timeout, notification=True)
        except PrivadoMcpError:
            pass
        return result

    def _ensure_initialized(self, timeout=None):
        if not self._initialized:
            self.initialize(timeout=timeout)

    def list_tools(self, timeout=None):
        self._ensure_initialized(timeout)
        result = self._rpc('tools/list', {}, timeout=timeout)
        tools = result.get('tools') if isinstance(result, dict) else None
        if not isinstance(tools, list):
            raise PrivadoMcpError('PrivadoVPN MCP tools/list response was invalid.')
        return [item.get('name') for item in tools
                if isinstance(item, dict) and isinstance(item.get('name'), str)]

    def call_tool(self, name, arguments=None, timeout=None):
        if name not in PRIVADO_ALLOWED_TOOLS:
            raise PrivadoMcpError('PrivadoVPN MCP tool is not allowed: %s' % str(name)[:40])
        self._ensure_initialized(timeout)
        result = self._rpc('tools/call', {'name': name, 'arguments': arguments or {}},
                           timeout=timeout, extra_headers={'Mcp-Name': name})
        if not isinstance(result, dict):
            raise PrivadoMcpError('PrivadoVPN MCP tool response was invalid.')
        text_parts = []
        content = result.get('content')
        if isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and part.get('type') == 'text' and isinstance(part.get('text'), str):
                    text_parts.append(part['text'])
        text = '\n'.join(text_parts)
        data = result.get('structuredContent') if 'structuredContent' in result else None
        if data is None and text.strip():
            try:
                data = json.loads(text)
            except Exception:
                data = None
        if result.get('isError'):
            raise PrivadoMcpError('PrivadoVPN app refused %s: %s' % (name, (text or 'error')[:220]))
        return {'text': text, 'data': data, 'structured': result.get('structuredContent'), 'raw': result}


class PrivadoAppController:
    """Owns PrivadoVPN app detection, launch, official control and ownership.

    owned means Aevora itself called vpn_connect for the current session.
    A session found already connected (started by the user) is never
    disconnected by Aevora.
    """

    def __init__(self, settings, platform=None, client=None, detect_fn=None,
                 launch_fn=None, adapter_fn=None, port=None, clock=None,
                 launch_timeout=18.0, connect_timeout=20.0, client_timeout=1.5):
        self.settings = settings
        self.platform = platform or current_platform()
        self._fixed_client = client is not None
        self._client = client
        self._client_port = None
        self._detect_fn = detect_fn
        self._launch_fn = launch_fn
        self._adapter_fn = adapter_fn
        self._port_override = port
        self.clock = clock or time.monotonic
        self.sleep = time.sleep
        self.launch_timeout = float(launch_timeout)
        self.connect_timeout = float(connect_timeout)
        self.client_timeout = float(client_timeout)
        self._detect_cache = None
        self._detect_time = 0.0
        self._owned = False
        self._active = False
        self._adapter = None
        self._last_status = None
        self._state = 'OFF'
        self._message = ''
        self._user_stopped = False
        self._reconnect_inflight = False
        self._reconnect_owned_pending = False
        self._reconnect_last = 0.0
        self._reconnect_delay = 5.0
        self._reconnect_error = ''
        self._lock = threading.Lock()

    def _setting(self, key, default=None):
        try:
            return self.settings.value(key, default)
        except Exception:
            return default

    def port(self):
        if self._port_override:
            try:
                return int(self._port_override)
            except Exception:
                pass
        raw = self._setting('vpn/privadoMcpPort', PRIVADO_MCP_PORT)
        try:
            value = int(raw)
            if 1 <= value <= 65535:
                return value
        except Exception:
            pass
        return PRIVADO_MCP_PORT

    def set_port(self, port):
        try:
            value = int(port)
        except Exception:
            return False
        if not 1 <= value <= 65535:
            return False
        try:
            self.settings.setValue('vpn/privadoMcpPort', value)
            self.settings.sync()
        except Exception:
            pass
        if not self._fixed_client:
            self._client = None
            self._client_port = None
        return True

    def client(self):
        if self._fixed_client:
            return self._client
        port = self.port()
        if self._client is None or self._client_port != port:
            self._client = PrivadoMcpClient(port=port, timeout=self.client_timeout)
            self._client_port = port
        return self._client

    def detect(self, force=False):
        now = self.clock()
        if not force and self._detect_cache is not None and now - self._detect_time < 3.0:
            return self._detect_cache
        if self._detect_fn is not None:
            info = self._detect_fn(self.platform)
        else:
            info = detect_privado_app(self.platform)
        self._detect_cache = dict(info)
        self._detect_time = now
        return info

    def launch(self):
        info = self.detect(force=True)
        if not info.get('installed') or not info.get('path'):
            return False
        if self._launch_fn is not None:
            try:
                ok = bool(self._launch_fn(info['path'], self.platform))
            except Exception:
                ok = False
        else:
            ok = launch_privado_app(info['path'], self.platform)
        if ok:
            self._user_stopped = False
        return ok

    def adapter(self, hint_ip=None):
        if self._adapter_fn is not None:
            try:
                return self._adapter_fn(hint_ip=hint_ip)
            except TypeError:
                return self._adapter_fn(hint_ip)
        return find_privado_adapter(hint_ip, self.platform)

    def probe(self, timeout=None):
        timeout = self.client_timeout if timeout is None else timeout
        try:
            tools = self.client().list_tools(timeout=timeout)
            missing = [name for name in PRIVADO_REQUIRED_TOOLS if name not in tools]
            return {'reachable': True, 'tools': tools, 'missing': missing, 'error': ''}
        except Exception as exc:
            return {'reachable': False, 'tools': [], 'missing': list(PRIVADO_REQUIRED_TOOLS),
                    'error': str(exc)[:240]}

    def get_status(self, timeout=None):
        timeout = self.client_timeout if timeout is None else timeout
        result = self.client().call_tool('vpn_get_status', {}, timeout=timeout)
        return parse_vpn_status(result)

    def _call_connect(self, timeout=4.0):
        return self.client().call_tool('vpn_connect', {}, timeout=timeout)

    def _call_disconnect(self, timeout=4.0):
        return self.client().call_tool('vpn_disconnect', {}, timeout=timeout)

    def is_active(self):
        return bool(self._active)

    def is_owned(self):
        return bool(self._owned)

    @property
    def adapter_info(self):
        return dict(self._adapter) if isinstance(self._adapter, dict) else None

    def _status_dict(self):
        status = self._last_status or {}
        return {
            'state': self._state,
            'message': self._message,
            'adapter_ip': self._adapter['ip'] if isinstance(self._adapter, dict) else '',
            'adapter_name': self._adapter['name'] if isinstance(self._adapter, dict) else '',
            'ip': status.get('ip') or '',
            'kill_switch': status.get('kill_switch'),
            'owned': bool(self._owned),
        }

    def _fail_inactive(self):
        self._active = False
        self._adapter = None
        self._state = 'OFF'
        self._message = ''
        self._owned = False
        with self._lock:
            self._reconnect_inflight = False
            self._reconnect_owned_pending = False

    def _disconnect_if_owned(self):
        if not self._owned:
            return False
        try:
            self._call_disconnect()
            self._owned = False
            return True
        except Exception:
            self._owned = False
            return False

    def _wait_for_control(self, pump=None):
        deadline = self.clock() + self.launch_timeout
        while self.clock() < deadline:
            if pump is not None:
                try:
                    pump()
                except Exception:
                    pass
            self.sleep(0.25)
            probe = self.probe()
            if probe['reachable']:
                return probe
        return self.probe()

    def ensure(self, prompt=None, pump=None):
        """Launch/connect/verify PrivadoVPN.  Returns a status dict or raises."""
        info = self.detect(force=True)
        if not info.get('app_supported'):
            message = info.get('note') or 'PrivadoVPN app protection is not available on this platform.'
            if info.get('download_url'):
                message += ' Official page: ' + info['download_url']
            raise PrivadoAppError(message, download_needed=False)
        if not info.get('installed'):
            message = ('PrivadoVPN is not installed. Install the official app from '
                       '%s, then enable its MCP Server (Settings > Application) so Aevora '
                       'can verify the VPN. Torrents were not started.'
                       % info.get('download_url', PRIVADO_DOWNLOAD_URLS['software']))
            raise PrivadoAppError(message, download_needed=True)
        was_active = bool(self._active)
        probe = self.probe()
        if not probe['reachable']:
            launched = self.launch()
            if launched:
                probe = self._wait_for_control(pump)
            if not probe['reachable']:
                message = (
                    'PrivadoVPN was launched, but its official local MCP control server is not '
                    'reachable at %s. In PrivadoVPN open Settings > Application, enable "MCP Server" '
                    '(default port %d), click Save, then Retry. You can also connect manually in '
                    'PrivadoVPN. Torrents stay paused until Aevora can verify the VPN connection. '
                    'Official app page: %s'
                    % (self.client().endpoint, self.port(), info.get('download_url', '')))
                retried = False
                if prompt is not None:
                    try:
                        retried = bool(prompt('mcp', message))
                    except Exception:
                        retried = False
                if retried:
                    probe = self.probe()
                if not probe['reachable']:
                    self._fail_inactive()
                    raise PrivadoAppError(message)
        if probe.get('missing'):
            message = ('PrivadoVPN app control is missing required official tools (%s). '
                       'Update PrivadoVPN or import a compatible WireGuard config. '
                       'Torrents were not started.' % ', '.join(probe['missing']))
            self._fail_inactive()
            raise PrivadoAppError(message)
        try:
            status = self.get_status()
        except Exception as exc:
            message = 'Could not read PrivadoVPN status: %s. Torrents stay paused.' % str(exc)[:200]
            self._fail_inactive()
            raise PrivadoAppError(message)
        if status.get('connected'):
            if not was_active and not self._owned:
                self._owned = False
        else:
            try:
                self._call_connect()
                self._owned = True
                self._user_stopped = False
            except Exception as exc:
                message = (
                    'Aevora could not connect PrivadoVPN automatically: %s. Connect manually in '
                    'the PrivadoVPN app, then Retry. Torrents stay paused until the VPN is verified.'
                    % str(exc)[:200])
                retried = False
                if prompt is not None:
                    try:
                        retried = bool(prompt('manual', message))
                    except Exception:
                        retried = False
                if retried:
                    try:
                        status = self.get_status()
                    except Exception as exc2:
                        self._fail_inactive()
                        raise PrivadoAppError('Could not read PrivadoVPN status after manual connect: %s'
                                              % str(exc2)[:160])
                    if not status.get('connected'):
                        self._fail_inactive()
                        raise PrivadoAppError('PrivadoVPN is still not connected. Torrents were not started.')
                    self._owned = False
                else:
                    self._fail_inactive()
                    raise PrivadoAppError(message)
            else:
                deadline = self.clock() + self.connect_timeout
                status = None
                while self.clock() < deadline:
                    if pump is not None:
                        try:
                            pump()
                        except Exception:
                            pass
                    self.sleep(0.25)
                    try:
                        status = self.get_status()
                    except Exception:
                        status = None
                    if status and status.get('connected'):
                        break
                if not (status and status.get('connected')):
                    message = (
                        'PrivadoVPN did not become connected automatically. Connect manually in '
                        'the PrivadoVPN app, then Retry. Torrents stay paused until the VPN is verified.')
                    retried = False
                    if prompt is not None:
                        try:
                            retried = bool(prompt('manual', message))
                        except Exception:
                            retried = False
                    if retried:
                        try:
                            status = self.get_status()
                        except Exception:
                            status = None
                        if status and status.get('connected'):
                            self._owned = False
                        else:
                            self._disconnect_if_owned()
                            self._fail_inactive()
                            raise PrivadoAppError('PrivadoVPN is still not connected. Torrents were not started.')
                    else:
                        self._disconnect_if_owned()
                        self._fail_inactive()
                        raise PrivadoAppError(message)
        adapter = None
        try:
            adapter = self.adapter(hint_ip=status.get('ip'))
        except Exception:
            adapter = None
        if not adapter or not adapter.get('ip'):
            if self._owned:
                self._disconnect_if_owned()
            self._fail_inactive()
            raise PrivadoAppError(
                'PrivadoVPN reports connected, but no active PrivadoVPN network adapter was found. '
                'Aevora cannot isolate torrent traffic, so torrents were not started. Make sure '
                'PrivadoVPN is connected with its VPN adapter active, or import a paid WireGuard '
                'config. Torrents stay paused.')
        self._adapter = {'name': adapter.get('name', 'PrivadoVPN'), 'ip': adapter['ip']}
        self._last_status = status
        self._active = True
        self._user_stopped = False
        self._state = 'PROTECTED'
        self._message = (
            'PrivadoVPN connected' + ((' • IP ' + str(status.get('ip'))) if status.get('ip') else '') +
            ' • torrent traffic bound only to ' + self._adapter['name'] +
            ' (' + self._adapter['ip'] + ')' +
            (' • connected by you; Aevora will not disconnect it' if not self._owned
             else ' • connected by Aevora'))
        return {
            'state': 'PROTECTED',
            'message': self._message,
            'ip': status.get('ip') or '',
            'kill_switch': status.get('kill_switch'),
            'adapter_ip': self._adapter['ip'],
            'adapter_name': self._adapter['name'],
            'owned': bool(self._owned),
            'status': status,
        }

    def _schedule_reconnect(self):
        now = self.clock()
        with self._lock:
            if self._reconnect_inflight:
                return
            if now - self._reconnect_last < self._reconnect_delay:
                return
            self._reconnect_inflight = True
            self._reconnect_last = now

        def worker():
            ok = False
            error = ''
            try:
                self.client().call_tool('vpn_connect', {}, timeout=4.0)
                ok = True
            except Exception as exc:
                error = str(exc)[:160]
            stopped = False
            with self._lock:
                self._reconnect_inflight = False
                if not self._active or self._user_stopped:
                    stopped = True
                elif ok:
                    self._reconnect_owned_pending = True
                else:
                    self._reconnect_error = error
                    self._reconnect_delay = min(30.0, max(1.0, self._reconnect_delay * 2.0))
            if ok and stopped:
                try:
                    self.client().call_tool('vpn_disconnect', {}, timeout=4.0)
                except Exception:
                    pass

        threading.Thread(target=worker, daemon=True, name='aevora-privado-reconnect').start()

    def _lost(self, message, reconnect=True):
        self._state = 'RECONNECTING'
        self._message = message
        if reconnect and not self._user_stopped:
            self._schedule_reconnect()
        return self._status_dict()

    def poll_status(self):
        if not self._active:
            return self._status_dict()
        with self._lock:
            pending_owned = self._reconnect_owned_pending
        try:
            status = self.get_status()
        except Exception as exc:
            return self._lost('PrivadoVPN control is not answering (%s). Torrents paused while '
                              'protection cannot be verified.' % str(exc)[:120])
        if status.get('connected'):
            if pending_owned:
                with self._lock:
                    self._reconnect_owned_pending = False
                if self._active and not self._user_stopped:
                    self._owned = True
            try:
                adapter = self.adapter(hint_ip=status.get('ip'))
            except Exception:
                adapter = None
            if not adapter or not adapter.get('ip'):
                self._last_status = status
                return self._lost('PrivadoVPN reports connected, but its VPN adapter is not '
                                  'available. Torrents paused.', reconnect=False)
            new_adapter = {'name': adapter.get('name', 'PrivadoVPN'), 'ip': adapter['ip']}
            if isinstance(self._adapter, dict) and self._adapter.get('ip') != new_adapter['ip']:
                old_ip = self._adapter.get('ip')
                self._adapter = new_adapter
                self._last_status = status
                self._state = 'ERROR'
                self._message = ('PrivadoVPN adapter address changed (%s to %s). Torrents stopped '
                                 'to prevent leaks; start them again after protection is stable.'
                                 % (old_ip, new_adapter['ip']))
                return self._status_dict()
            self._adapter = new_adapter
            self._last_status = status
            self._state = 'PROTECTED'
            self._message = (
                'PrivadoVPN connected' + ((' • IP ' + str(status.get('ip'))) if status.get('ip') else '') +
                ' • torrent traffic bound only to ' + self._adapter['name'] +
                ' (' + self._adapter['ip'] + ')' +
                (' • connected by you; Aevora will not disconnect it' if not self._owned
                 else ' • connected by Aevora'))
            self._reconnect_delay = 5.0
            self._reconnect_error = ''
            return self._status_dict()
        return self._lost('PrivadoVPN disconnected. Torrents paused; Aevora is reconnecting '
                          'automatically. If this repeats, connect PrivadoVPN manually.')

    def disconnect(self, app_quit=False, auto_disconnect=True):
        """Stop Aevora's protection.  Never disconnect a user-started session."""
        was_active = bool(self._active)
        was_owned = bool(self._owned)
        self._user_stopped = True
        self._active = False
        self._state = 'OFF'
        self._message = ''
        self._last_status = None
        self._adapter = None
        with self._lock:
            self._reconnect_owned_pending = False
        result = {'disconnected': False, 'owned': was_owned, 'left_user_session': False, 'message': ''}
        if was_owned and (not app_quit or auto_disconnect):
            try:
                self._call_disconnect()
                result['disconnected'] = True
            except Exception as exc:
                result['message'] = 'PrivadoVPN disconnect request failed: ' + str(exc)[:160]
        elif was_active and not was_owned:
            result['left_user_session'] = True
        self._owned = False
        return result
