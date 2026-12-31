# Copyright © 2026 Randall Coulter — GPL-3.0
"""RiseupVPN installed-app protection for Aevora (Linux).

This module uses only the official RiseupVPN Linux application and the
control interface documented by LEAP for its desktop client:

* Launch the separately installed ``riseup-vpn`` app with ``--web-api`` and
  a private ``--web-port``.  The official desktop GUI ignores
  ``--start-vpn on`` because its C++ entry point sets ``SkipLaunch=true``, so
  the documented local web API is required for automatic control.
* The API listens on localhost for Aevora; it checks the random 40-character
  token that RiseupVPN writes to ``$TMPDIR/bitmask-token`` (mode 0600).
  Aevora only reads a regular, user-owned token file with no group/world
  permissions and only connects to 127.0.0.1.
* ``/vpn/status`` reports on/off/starting/stopping/failed;
  ``/vpn/start``, ``/vpn/stop`` and ``/vpn/quit`` are the only mutations.

RiseupVPN's Linux client starts its own iptables firewall before OpenVPN and
keeps it active while reconnecting: IPv4 traffic is rejected on the default
device except to Riseup gateways/local network, and IPv6 is rejected.  That
host firewall is the OS-level kill switch for Aevora's torrents.  Aevora also
requires the API to report ``on`` and an active default/half-default VPN route
before torrents start.  If protection is lost, torrents pause immediately.

The official Windows client has no kill switch and no Linux web-API token;
the Android client has no third-party control API and Aevora Android has no
torrent engine.  Both platforms fail closed and only receive detection and
official download links.  Aevora never bundles RiseupVPN, uses a partnership,
uses UI automation, or reads credentials.

The Linux live test with a real RiseupVPN package/network and user-approved
pkexec firewall activation has not been performed on the build host.
Automated tests use a fake local HTTP API, fake token, fake route probe and
injected launcher.
"""
import http.client
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

RISEUP_DOWNLOAD_URLS = {
    'linux': 'https://help.riseup.net/en/vpn/linux',
    'linux_aur': 'https://aur.archlinux.org/packages/riseup-vpn',
    'windows': 'https://riseup.net/en/vpn/windows',
    'windows_direct': 'https://downloads.leap.se/RiseupVPN/windows/RiseupVPN-win-latest.exe',
    'android': 'https://riseup.net/en/vpn/android',
    'android_apk': 'https://downloads.leap.se/RiseupVPN/android/RiseupVPN-Android-latest.apk',
    'android_package': 'se.leap.riseupvpn',
}
RISEUP_TOKEN_NAME = 'bitmask-token'
RISEUP_API_HOST = '127.0.0.1'
RISEUP_ISOLATED_HOST = '10.213.254.2'
RISEUP_ISOLATED_HELPER = '/usr/local/libexec/aevora-riseup-helper'
RISEUP_ISOLATED_CONTROL = '/run/aevora-riseup/control.sock'
WORKER_RUNTIME_DIR = '/usr/local/libexec/aevora-worker-runtime'
WORKER_PYTHON_INSTALLED = WORKER_RUNTIME_DIR + '/bin/python3.12'
WORKER_APP_DIR = WORKER_RUNTIME_DIR + '/app'
RISEUP_API_STATES = frozenset(('on', 'off', 'starting', 'stopping', 'failed'))
RISEUP_LINUX_BINARIES = (
    '/usr/bin/riseup-vpn',
    '/usr/local/bin/riseup-vpn',
    '/opt/riseup-vpn/riseup-vpn',
)
RISEUP_LINUX_HELPERS = (
    '/usr/bin/bitmask-root',
    '/usr/sbin/bitmask-root',
    '/usr/local/sbin/bitmask-root',
)
VPN_ROUTE_PREFIXES = (
    'tun', 'tap', 'wg', 'ppp', 'proton', 'privado', 'mullvad', 'nord',
    'tailscale', 'ipsec', 'utun',
)
RISEUP_WINDOWS_NOTES = (
    'The official RiseupVPN Windows app has no kill switch and its local control '
    'API/token is Linux-only. Aevora detects it and provides the official link, '
    'but does not start protected torrents with it. On Windows use the PrivadoVPN '
    'app method or explicit Unprotected mode; on Linux use RiseupVPN.'
)


class RiseupAppError(RuntimeError):
    def __init__(self, message, download_needed=False):
        super().__init__(message)
        self.download_needed = bool(download_needed)


class RiseupApiError(RuntimeError):
    pass


class RiseupAuthError(RiseupApiError):
    pass


def _proc_starttime(pid):
    try:
        text = Path('/proc/%d/stat' % int(pid)).read_text()
        tail = text[text.rfind(')') + 2:].split()
        return tail[19]
    except Exception:
        return '0'


def current_platform():
    if sys.platform.startswith('win') or os.name == 'nt':
        return 'windows'
    if sys.platform == 'darwin':
        return 'macos'
    if sys.platform.startswith('linux'):
        return 'linux'
    return 'linux'


def official_download_url(platform=None):
    platform = platform or current_platform()
    return RISEUP_DOWNLOAD_URLS.get(platform, RISEUP_DOWNLOAD_URLS['linux'])


def default_token_path():
    base = os.environ.get('TMPDIR') or tempfile.gettempdir() or '/tmp'
    return os.path.join(base, RISEUP_TOKEN_NAME)


def default_log_path():
    """RiseupVPN Linux log path (pkg/config/unix.go + pkg/config/gui.go)."""
    home = os.environ.get('HOME') or os.path.expanduser('~')
    return os.path.join(home, '.config', 'leap', 'systray.log')


def read_auth_token(path=None, uid=None):
    """Read RiseupVPN's local API token only from a safe, user-owned file."""
    path = path or default_token_path()
    try:
        st = os.stat(path)
    except OSError as exc:
        raise RiseupAuthError('RiseupVPN control token is missing or unreadable (%s).' % str(exc)[:120])
    if not stat.S_ISREG(st.st_mode):
        raise RiseupAuthError('RiseupVPN control token is not a regular file.')
    if uid is None and hasattr(os, 'getuid'):
        uid = os.getuid()
    if uid is not None and st.st_uid != uid:
        raise RiseupAuthError('RiseupVPN control token is owned by another user.')
    if st.st_mode & 0o077:
        raise RiseupAuthError('RiseupVPN control token permissions are too open (expected 0600).')
    if st.st_size < 20 or st.st_size > 256:
        raise RiseupAuthError('RiseupVPN control token has an unexpected size.')
    try:
        with open(path, 'r', encoding='ascii') as handle:
            token = handle.read(512).strip()
    except (OSError, UnicodeError) as exc:
        raise RiseupAuthError('Could not read RiseupVPN control token: %s' % str(exc)[:120])
    if not re.fullmatch(r'[A-Za-z0-9]{20,128}', token):
        raise RiseupAuthError('RiseupVPN control token has an unexpected format.')
    return token


def _linux_binary(candidates=None, which=None):
    if candidates is not None:
        for item in candidates:
            if item and os.path.isfile(str(item)):
                return str(item)
        return ''
    for path in RISEUP_LINUX_BINARIES:
        if os.path.isfile(path):
            return path
    finder = which or shutil.which
    try:
        found = finder('riseup-vpn')
    except Exception:
        found = None
    return str(found) if found else ''


def _windows_registry_candidates():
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
                            display = str(value('DisplayName') or '').lower()
                            if 'riseup' not in display:
                                continue
                            icon = str(value('DisplayIcon') or '').split(',')[0].strip().strip('"')
                            if icon.lower().endswith('.exe'):
                                found.append(icon)
                            install = str(value('InstallLocation') or '').strip().strip('"')
                            if install:
                                base = install.rstrip('\\/')
                                found.extend([
                                    base + r'\RiseupVPN.exe',
                                    base + r'\riseup-vpn.exe',
                                    base + r'\RiseupVPN\RiseupVPN.exe',
                                    base + r'\RiseupVPN\riseup-vpn.exe',
                                ])
                    except OSError:
                        continue
        except OSError:
            continue
    return found


def _windows_candidates():
    paths = []
    env = os.environ
    for envname in ('ProgramFiles(x86)', 'ProgramFiles', 'LOCALAPPDATA'):
        base = env.get(envname)
        if not base:
            continue
        for sub in (('RiseupVPN', 'RiseupVPN.exe'),
                    ('RiseupVPN', 'riseup-vpn.exe'),
                    ('Programs', 'RiseupVPN', 'RiseupVPN.exe'),
                    ('Programs', 'RiseupVPN', 'riseup-vpn.exe')):
            paths.append(os.path.join(base, *sub))
    paths.extend(_windows_registry_candidates())
    return paths


def parse_web_api_args(args):
    """Return the official web API port if args enable --web-api."""
    enabled = False
    port = None
    args = list(args or [])
    for index, arg in enumerate(args):
        if arg == '--web-api':
            enabled = True
        elif arg == '--web-port' and index + 1 < len(args):
            try:
                port = int(args[index + 1])
            except (TypeError, ValueError):
                port = None
        elif isinstance(arg, str) and arg.startswith('--web-port='):
            try:
                port = int(arg.split('=', 1)[1])
            except (TypeError, ValueError):
                port = None
    if not enabled:
        return None
    if port is None:
        port = 8080
    return port if 1 <= port <= 65535 else None


def _is_riseup_command(args):
    if not args:
        return False
    base = os.path.basename(str(args[0])).lower()
    return base in ('riseup-vpn', 'riseupvpn', 'riseup-vpn.launcher')


def _in_host_netns(pid):
    """Return False only when the process is provably in another net namespace."""
    try:
        own_ns = os.stat('/proc/self/ns/net').st_ino
        proc_ns = os.stat('/proc/%d/ns/net' % pid).st_ino
    except OSError:
        return True
    return own_ns == proc_ns


def list_riseup_processes():
    """Find host RiseupVPN GUI processes on Linux from /proc (no subprocesses).

    Processes inside Aevora's isolated network namespace are not host sessions
    and must not block the controller from adding another torrent.
    """
    if not sys.platform.startswith('linux'):
        return []
    found = []
    try:
        names = os.listdir('/proc')
    except OSError:
        return found
    own = os.getpid()
    for name in names:
        if not name.isdigit():
            continue
        pid = int(name)
        if pid == own:
            continue
        try:
            with open('/proc/%d/cmdline' % pid, 'rb') as handle:
                raw = handle.read(65536)
        except OSError:
            continue
        args = [part.decode('utf-8', 'replace') for part in raw.split(b'\x00') if part]
        if not _is_riseup_command(args):
            continue
        if not _in_host_netns(pid):
            continue
        found.append({
            'pid': pid,
            'args': args,
            'path': args[0],
            'api_port': parse_web_api_args(args),
        })
    found.sort(key=lambda item: item['pid'])
    return found


def detect_riseup_app(platform=None, candidates=None, which=None, processes=None,
                      helper_paths=None, iptables=None):
    """Detect RiseupVPN and describe available official controls."""
    platform = platform or current_platform()
    if platform == 'linux':
        found = _linux_binary(candidates, which)
        procs = list(processes) if processes is not None else list_riseup_processes()
        if not found and procs:
            found = str(procs[0].get('path') or '')
        running = bool(procs)
        api_port = next((p.get('api_port') for p in procs if p.get('api_port')), None)
        helper = ''
        if helper_paths is not None:
            for item in helper_paths:
                if item and os.path.isfile(str(item)):
                    helper = str(item)
                    break
        else:
            for path in RISEUP_LINUX_HELPERS:
                if os.path.isfile(path):
                    helper = path
                    break
        ipt = bool(iptables) if iptables is not None else bool(shutil.which('iptables'))
        if found:
            if running and api_port:
                note = ('RiseupVPN app detected at %s and running with its official local control '
                        'API on 127.0.0.1:%d.' % (found, api_port))
            elif running:
                note = ('RiseupVPN app detected at %s but running without its local control API. '
                        'Quit RiseupVPN, then start torrent protection again so Aevora can control '
                        'and verify it.' % found)
            else:
                note = ('RiseupVPN app detected at %s. Start a protected torrent to launch it with '
                        'its official local control API. RiseupVPN will ask for administrator '
                        'authorization through pkexec for its firewall and OpenVPN helper when it '
                        'connects.' % found)
            missing = []
            if not helper:
                missing.append('bitmask-root helper')
            if not ipt:
                missing.append('iptables')
            if missing:
                note += (' Missing: ' + ', '.join(missing) + '. Install the official RiseupVPN '
                         'package with its dependencies from the official Linux page.')
        else:
            note = ('RiseupVPN app was not found. Install the official package from %s '
                    '(Arch/Manjaro AUR: riseup-vpn or riseup-vpn-git; Debian: sudo apt install '
                    'riseup-vpn; Ubuntu: LEAP PPA). Aevora does not bundle RiseupVPN. The official '
                    'Linux app includes the firewall/kill switch and needs python, openvpn, '
                    'iptables, polkit/pkexec and its bitmask-root helper.' % RISEUP_DOWNLOAD_URLS['linux'])
        return {
            'platform': 'linux',
            'app_supported': True,
            'installed': bool(found),
            'path': found,
            'running': running,
            'pids': [p.get('pid') for p in procs],
            'api_port': api_port,
            'official_control': 'web-api',
            'control_available': bool(found),
            'helpers_installed': bool(helper),
            'helper_path': helper,
            'iptables_available': ipt,
            'download_url': RISEUP_DOWNLOAD_URLS['linux'],
            'download_aur': RISEUP_DOWNLOAD_URLS['linux_aur'],
            'note': note,
            'manual_only': False,
        }
    if platform == 'windows':
        paths = list(candidates) if candidates is not None else _windows_candidates()
        found = ''
        for candidate in paths:
            if candidate and os.path.isfile(str(candidate)):
                found = str(candidate)
                break
        if found:
            note = ('RiseupVPN for Windows was detected at %s. ' % found) + RISEUP_WINDOWS_NOTES
        else:
            note = ('RiseupVPN for Windows was not found. ' + RISEUP_WINDOWS_NOTES +
                    ' Official page: ' + RISEUP_DOWNLOAD_URLS['windows'])
        return {
            'platform': 'windows',
            'app_supported': False,
            'installed': bool(found),
            'path': found,
            'running': False,
            'pids': [],
            'api_port': None,
            'official_control': None,
            'control_available': False,
            'download_url': RISEUP_DOWNLOAD_URLS['windows'],
            'download_direct': RISEUP_DOWNLOAD_URLS['windows_direct'],
            'note': note,
            'manual_only': True,
        }
    if platform == 'android':
        return {
            'platform': 'android',
            'app_supported': False,
            'installed': False,
            'path': '',
            'running': False,
            'pids': [],
            'api_port': None,
            'official_control': None,
            'control_available': False,
            'download_url': RISEUP_DOWNLOAD_URLS['android'],
            'download_direct': RISEUP_DOWNLOAD_URLS['android_apk'],
            'package': RISEUP_DOWNLOAD_URLS['android_package'],
            'note': ('Aevora Android has no torrent engine or VPN panel and RiseupVPN Android has '
                     'no documented third-party connect API. This platform fails closed; use a '
                     'supported desktop torrent setup. Official page: %s'
                     % RISEUP_DOWNLOAD_URLS['android']),
            'manual_only': True,
        }
    return {
        'platform': platform,
        'app_supported': False,
        'installed': False,
        'path': '',
        'running': False,
        'pids': [],
        'api_port': None,
        'official_control': None,
        'control_available': False,
        'download_url': official_download_url(platform),
        'note': 'RiseupVPN app protection is not available on %s.' % platform,
        'manual_only': True,
    }


def vpn_route_interfaces(route_text=None):
    """Return active Linux interfaces with a default or /1 VPN route."""
    if route_text is None:
        try:
            with open('/proc/net/route', 'r', encoding='ascii', errors='replace') as handle:
                route_text = handle.read()
        except OSError:
            return []
    names = set()
    for line in str(route_text).splitlines()[1:]:
        parts = line.split()
        if len(parts) < 8:
            continue
        iface, dest, flags, mask = parts[0], parts[1], parts[3], parts[7]
        try:
            flag_value = int(flags, 16)
        except (TypeError, ValueError):
            continue
        if not (flag_value & 0x1):
            continue
        low = iface.lower()
        if not any(low.startswith(prefix) for prefix in VPN_ROUTE_PREFIXES):
            continue
        if mask in ('00000000', '00000080') or dest in ('00000000', '00000080'):
            names.add(iface)
    return sorted(names)


class RiseupApiClient:
    """Small client for RiseupVPN's official Linux local web API."""

    def __init__(self, port, token_reader=None, timeout=2.0, host=RISEUP_API_HOST, opener=None):
        try:
            port = int(port)
        except (TypeError, ValueError):
            raise ValueError('RiseupVPN API port must be an integer')
        if not 1 <= port <= 65535:
            raise ValueError('RiseupVPN API port must be between 1 and 65535')
        if host != RISEUP_API_HOST and host != RISEUP_ISOLATED_HOST:
            raise ValueError('RiseupVPN API is localhost or the isolated relay only')
        self.host = host
        self.port = port
        self.timeout = float(timeout)
        self._token_reader = token_reader or read_auth_token
        self._opener = opener or urllib.request.build_opener(urllib.request.ProxyHandler({}))

    @property
    def endpoint(self):
        return 'http://%s:%d' % (self.host, self.port)

    def _request(self, path, timeout=None, allow_remote_close=False):
        token = self._token_reader()
        request = urllib.request.Request(
            self.endpoint + path,
            headers={'X-Auth-Token': token, 'Accept': 'text/plain'},
            method='GET',
        )
        try:
            with self._opener.open(request, timeout=self.timeout if timeout is None else timeout) as response:
                code = getattr(response, 'status', 200)
                body = response.read(4096).decode('utf-8', 'replace')
                if code != 200:
                    raise RiseupApiError('RiseupVPN API returned HTTP %s.' % code)
                return body
        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                raise RiseupAuthError('RiseupVPN rejected the local control token.')
            raise RiseupApiError('RiseupVPN API returned HTTP %s.' % exc.code)
        except urllib.error.URLError as exc:
            reason = exc.reason
            if allow_remote_close and isinstance(reason, (ConnectionResetError, BrokenPipeError,
                                                          http.client.RemoteDisconnected)):
                return ''
            raise RiseupApiError('RiseupVPN control is not reachable: %s' % str(reason)[:140])
        except (ConnectionResetError, BrokenPipeError, http.client.RemoteDisconnected) as exc:
            if allow_remote_close:
                return ''
            raise RiseupApiError('RiseupVPN control connection closed: %s' % str(exc)[:140])
        except (TimeoutError, socket.timeout) as exc:
            raise RiseupApiError('RiseupVPN control timed out: %s' % str(exc)[:140])
        except OSError as exc:
            raise RiseupApiError('RiseupVPN control is not reachable: %s' % str(exc)[:140])

    def status(self, timeout=None):
        body = self._request('/vpn/status', timeout=timeout)
        state = body.strip().lower()
        if state not in RISEUP_API_STATES:
            raise RiseupApiError('RiseupVPN returned an unknown status.')
        return state

    def start(self, timeout=None):
        return self._request('/vpn/start', timeout=timeout)

    def stop(self, timeout=None):
        return self._request('/vpn/stop', timeout=timeout)

    def quit(self, timeout=None):
        # /vpn/quit calls os.Exit(0) before writing a response in some builds.
        return self._request('/vpn/quit', timeout=timeout, allow_remote_close=True)


class RiseupIsolatedController:
    """Production Linux RiseupVPN protection in an isolated network namespace.

    The root helper creates a fixed tagged namespace/veth/nftables kill switch,
    starts the official RiseupVPN app and a user-owned API relay inside it,
    and starts the torrent worker bound to the tunnel address.  The host
    default route and host firewall are not changed for normal traffic.
    There is no silent host-wide fallback: if the helper, namespace, API,
    tunnel or worker cannot be verified, the controller fails closed.
    """
    isolated = True

    def __init__(self, settings, platform=None, helper_path=None, worker_script=None,
                 app_dir=None, worker_python=None, privilege_prefix=None,
                 detect_fn=None, control_fn=None, launch_fn=None, clock=None,
                 client_factory=None,
                 launch_timeout=25.0, connect_timeout=45.0, client_timeout=1.5,
                 setup_timeout=65.0, log_path=None, readiness_fn=None,
                 startup_delay=2.0, token_reader=None, token_path=None,
                 port_picker=None, control_path=None, process_fn=None,
                 session_timeout=43200):
        self.settings = settings
        self.platform = platform or current_platform()
        self.helper_path = helper_path or RISEUP_ISOLATED_HELPER
        self.worker_script = worker_script or '/usr/local/libexec/aevora-vpn-worker.py'
        self.worker_python = worker_python or WORKER_PYTHON_INSTALLED
        self.app_dir = app_dir or WORKER_APP_DIR
        self.privilege_prefix = ['pkexec'] if privilege_prefix is None else list(privilege_prefix)
        self._detect_fn = detect_fn
        self._control_fn = control_fn
        self._launch_fn = launch_fn
        self._client_factory = client_factory
        self._process_fn = process_fn
        self._token_reader = token_reader
        self._token_path = token_path
        self._port_picker = port_picker
        self._readiness_fn = readiness_fn
        self.clock = clock or time.monotonic
        self.sleep = time.sleep
        self.launch_timeout = float(launch_timeout)
        self.connect_timeout = float(connect_timeout)
        self.client_timeout = float(client_timeout)
        self.setup_timeout = float(setup_timeout)
        self.startup_delay = float(startup_delay)
        self.session_timeout = int(session_timeout)
        self.log_path = default_log_path() if log_path is None else str(log_path)
        self.control_path = control_path or RISEUP_ISOLATED_CONTROL
        self._detect_cache = None
        self._detect_time = 0.0
        self._active = False
        self._owned = False
        self._launched = False
        self._user_stopped = False
        self._process = None
        self._runtime_dir = None
        self._env_file = None
        self._helper_log = None
        self._api_port = None
        self._relay_port = None
        self._client = None
        self._client_key = None
        self._worker_socket = ''
        self._tunnel = ''
        self._tunnel_ip = ''
        self._last_status = {}
        self._state = 'OFF'
        self._message = ''
        self._launch_log_offset = 0
        self._recover_inflight = False
        self._recover_last = 0.0
        self._recover_delay = 5.0
        self._recover_error = ''
        self._lock = threading.Lock()

    def detect(self, force=False):
        now = self.clock()
        if not force and self._detect_cache is not None and now - self._detect_time < 3.0:
            return self._detect_cache
        if self._detect_fn is not None:
            info = dict(self._detect_fn(self.platform))
        else:
            info = detect_riseup_app(self.platform)
        info['isolated'] = True
        info['isolated_helper_installed'] = self.helper_installed()
        info['isolated_helper_path'] = self.helper_path
        self._detect_cache = info
        self._detect_time = now
        return info

    def worker_runtime_installed(self):
        try:
            if not os.path.isfile(self.worker_python) or not os.access(self.worker_python, os.X_OK):
                return False
            if not os.path.isfile(self.worker_script):
                return False
            if not os.path.isdir(self.app_dir):
                return False
            module = Path(self.app_dir) / 'libtorrent'
            return module.is_dir() and any(
                item.is_file() and item.name.endswith('.so') for item in module.iterdir())
        except OSError:
            return False

    def helper_installed(self):
        return (os.path.isfile(self.helper_path) and os.access(self.helper_path, os.X_OK)
                and self.worker_runtime_installed())

    def is_active(self):
        return bool(self._active)

    def is_owned(self):
        return bool(self._owned)

    def _status_dict(self):
        return {
            'state': self._state,
            'message': self._message,
            'tunnel': self._tunnel,
            'tunnel_ip': self._tunnel_ip,
            'api_port': self._api_port,
            'relay_port': self._relay_port,
            'worker_socket': self._worker_socket,
            'worker_ready': bool(self._worker_socket and self._active and self._state == 'PROTECTED'),
            'owned': bool(self._owned),
            'launched': bool(self._launched),
            'isolated': True,
            'status': dict(self._last_status),
        }

    def _read_token(self):
        if self._token_reader is not None:
            return self._token_reader()
        return read_auth_token(self._token_path)

    def _client_for(self):
        port = int(self._relay_port or 0)
        key = (port, self._api_port)
        if self._client is None or self._client_key != key:
            if self._client_factory is not None:
                try:
                    self._client = self._client_factory(port=port, token_reader=self._read_token,
                                                        timeout=self.client_timeout,
                                                        host=RISEUP_ISOLATED_HOST)
                except TypeError:
                    self._client = self._client_factory(port)
            else:
                self._client = RiseupApiClient(port, token_reader=self._read_token,
                                               timeout=self.client_timeout,
                                               host=RISEUP_ISOLATED_HOST)
            self._client_key = key
        return self._client

    def _control(self, request, timeout=2.0):
        if self._control_fn is not None:
            try:
                result = self._control_fn(request, timeout)
                return result if isinstance(result, dict) else None
            except Exception:
                return None
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            sock.settimeout(timeout)
            sock.connect(self.control_path)
            sock.sendall((json.dumps(request) + '\n').encode('utf-8'))
            raw = b''
            while b'\n' not in raw and len(raw) < 1024 * 1024:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                raw += chunk
            if not raw.strip():
                return None
            result = json.loads(raw.split(b'\n', 1)[0].decode('utf-8'))
            return result if isinstance(result, dict) else None
        except Exception:
            return None
        finally:
            sock.close()

    def _make_runtime_dir(self):
        base = os.environ.get('XDG_RUNTIME_DIR')
        if not base or not os.path.isdir(base):
            base = tempfile.gettempdir()
        runtime = Path(tempfile.mkdtemp(prefix='aevora-riseup-', dir=base))
        os.chmod(runtime, 0o700)
        self._runtime_dir = str(runtime)
        env_file = runtime / 'env.txt'
        keep = ('HOME', 'TMPDIR', 'DISPLAY', 'WAYLAND_DISPLAY', 'XDG_RUNTIME_DIR',
                'DBUS_SESSION_BUS_ADDRESS', 'XAUTHORITY', 'LANG', 'LC_ALL', 'USER',
                'LOGNAME', 'SHELL', 'PATH')
        lines = []
        for key in keep:
            value = os.environ.get(key)
            if value and '\n' not in value and '\x00' not in value and len(value) < 4096:
                lines.append('%s=%s' % (key, value))
        env_file.write_text('\n'.join(lines) + '\n', encoding='utf-8')
        os.chmod(env_file, 0o600)
        self._env_file = str(env_file)
        return runtime

    def _helper_log_tail(self, limit=400):
        if not self._helper_log:
            return ''
        try:
            data = Path(self._helper_log).read_text(errors='replace')[-2000:]
            lines = [line.strip() for line in data.splitlines() if line.strip()]
            return ' '.join(lines[-3:])[-limit:]
        except OSError:
            return ''

    def _cleanup_runtime(self):
        if self._runtime_dir:
            try:
                shutil.rmtree(self._runtime_dir, ignore_errors=True)
            except Exception:
                pass
        self._runtime_dir = None
        self._env_file = None
        self._helper_log = None

    def _fail_inactive(self):
        self._active = False
        self._owned = False
        self._launched = False
        self._tunnel = ''
        self._tunnel_ip = ''
        self._worker_socket = ''
        self._state = 'OFF'
        self._message = ''
        self._last_status = {}
        self._client = None
        self._client_key = None

    def _cleanup_failed(self):
        try:
            self._control({'cmd': 'quit'}, timeout=20)
        except Exception:
            pass
        proc = self._process
        self._process = None
        if proc is not None:
            try:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=4)
                    except Exception:
                        proc.kill()
            except Exception:
                pass
        self._cleanup_runtime()
        self._fail_inactive()

    def _pick_port(self):
        if self._port_picker is not None:
            return int(self._port_picker())
        for _ in range(30):
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                sock.bind((RISEUP_API_HOST, 0))
                port = sock.getsockname()[1]
            finally:
                sock.close()
            if port >= 1024 and port not in (6061, 8080):
                return port
        return 43117

    def _log_offset(self):
        if not self.log_path:
            return 0
        try:
            return os.path.getsize(self.log_path)
        except OSError:
            return 0

    def _log_text_since(self, offset):
        if not self.log_path:
            return '', False
        try:
            with open(self.log_path, 'rb') as handle:
                handle.seek(0, os.SEEK_END)
                size = handle.tell()
                if size < offset:
                    offset = 0
                handle.seek(offset)
                data = handle.read(65536)
            return data.decode('utf-8', 'replace'), True
        except OSError:
            return '', False

    def _pump(self, pump):
        if pump is not None:
            try:
                pump()
            except Exception:
                pass

    def _wait_control_ready(self, pump=None):
        deadline = self.clock() + self.setup_timeout
        last_error = ''
        while self.clock() < deadline:
            self._pump(pump)
            if self._process is not None:
                code = self._process.poll()
                if code is not None:
                    tail = self._helper_log_tail()
                    if code in (126, 127):
                        last_error = 'administrator authorization was cancelled or pkexec failed'
                    else:
                        last_error = 'helper exited with code %s' % code
                    if tail:
                        last_error += ': ' + tail
                    break
            response = self._control({'cmd': 'status'}, timeout=0.6)
            if response and response.get('ok'):
                return response
            last_error = (response or {}).get('error') or last_error or 'isolated helper control is not ready'
            self.sleep(0.2)
        return {'ok': False, 'error': last_error or 'isolated helper did not become ready in time'}

    def _wait_for_api(self, pump=None, timeout=None):
        deadline = self.clock() + (self.launch_timeout if timeout is None else float(timeout))
        last_error = ''
        while self.clock() < deadline:
            self._pump(pump)
            if self._process is not None and self._process.poll() is not None:
                last_error = 'isolated helper exited before the VPN API started'
                break
            try:
                state = self._client_for().status()
                return {'reachable': True, 'state': state, 'error': ''}
            except RiseupAuthError as exc:
                last_error = str(exc)
            except Exception as exc:
                last_error = str(exc)[:160]
            self.sleep(0.2)
        return {'reachable': False, 'state': '', 'error': last_error or 'control API not reachable in the isolated namespace'}

    def _wait_for_initialization(self, pump=None):
        if self._readiness_fn is not None:
            try:
                result = self._readiness_fn()
            except Exception as exc:
                return False, str(exc)[:160]
            if result is False or result is None:
                return False, 'the app did not finish initializing'
            if isinstance(result, str):
                return False, result[:160]
            return True, ''
        start = self.clock()
        deadline = start + min(max(self.launch_timeout, 1.0), 10.0)
        while self.clock() < deadline:
            self._pump(pump)
            text, exists = self._log_text_since(self._launch_log_offset)
            if exists:
                if 'Updating status in context' in text:
                    return True, ''
                if 'Could not initialize bitmask' in text:
                    return False, 'RiseupVPN could not initialize its VPN backend'
                if 'Could not acquire PID' in text:
                    return False, 'RiseupVPN reports another instance is already running'
            elif self.clock() - start >= self.startup_delay:
                return True, ''
            self.sleep(0.1)
        return False, 'RiseupVPN did not finish starting in time'

    def _start_worker(self, pump=None, timeout=20.0):
        deadline = self.clock() + timeout
        last_error = 'the isolated torrent worker did not start'
        while self.clock() < deadline:
            self._pump(pump)
            response = self._control({'cmd': 'start-worker'}, timeout=12.0)
            if response and response.get('ok'):
                with self._lock:
                    self._worker_socket = str(response.get('socket') or '')
                    self._tunnel_ip = str(response.get('tunnel_ip') or '')
                return response
            last_error = (response or {}).get('error') or last_error
            if 'No active VPN tunnel' not in last_error and 'socket did not appear' not in last_error:
                break
            self.sleep(0.5)
        return {'ok': False, 'error': last_error}

    def _status_request(self, request, timeout=2.0):
        return self._control(request, timeout)

    def ensure(self, prompt=None, pump=None):
        info = self.detect(force=True)
        if self.platform != 'linux' or not info.get('app_supported'):
            message = info.get('note') or 'The isolated RiseupVPN method is available on Linux only.'
            self._fail_inactive()
            raise RiseupAppError(message + ' Torrents were not started.')
        if not info.get('installed'):
            message = ('RiseupVPN is not installed. Install the official app from %s, then start '
                       'torrent protection again. Aevora does not bundle RiseupVPN. Torrents were '
                       'not started.' % info.get('download_url', RISEUP_DOWNLOAD_URLS['linux']))
            self._fail_inactive()
            if prompt is not None:
                prompt('download', message)
            raise RiseupAppError(message, download_needed=True)
        if not self.helper_installed():
            message = ('The isolated RiseupVPN helper is not installed. Open Downloads → VPN protection '
                       'and choose "Install Riseup helper…" (administrator approval is needed once). '
                       'Aevora does not fall back to host-wide VPN protection. Torrents were not started.')
            self._fail_inactive()
            raise RiseupAppError(message)
        if not self.worker_runtime_installed():
            message = ('The installed isolated torrent worker runtime is missing or incomplete. '
                       'Open Downloads → VPN settings and choose "Install Riseup helper…" to '
                       'install or upgrade it. Torrents were not started.')
            self._fail_inactive()
            raise RiseupAppError(message)
        if info.get('running'):
            message = ('RiseupVPN is already running on the host outside Aevora isolation. Quit that '
                       'RiseupVPN session and try again; Aevora does not attach to or stop a session you '
                       'started. Torrents were not started.')
            self._fail_inactive()
            raise RiseupAppError(message)
        if self._active or (self._process is not None and self._process.poll() is None):
            res = self.poll_status()
            if res.get('state') == 'PROTECTED':
                return res
            self.disconnect()

        self._user_stopped = False
        self._recover_error = ''
        runtime = self._make_runtime_dir()
        api_port = self._pick_port()
        relay_port = self._pick_port()
        while relay_port == api_port:
            relay_port = self._pick_port()
        self._api_port = api_port
        self._relay_port = relay_port
        env_file = self._env_file
        self._helper_log = str(runtime / 'helper.log')
        args = [self.helper_path, 'daemon',
                '--uid', str(os.getuid()), '--gid', str(os.getgid()),
                '--api-port', str(api_port), '--relay-port', str(relay_port),
                '--env-file', env_file, '--worker-python', self.worker_python,
                '--worker-script', self.worker_script, '--app-dir', self.app_dir,
                '--client-pid', str(os.getpid()),
                '--client-start', _proc_starttime(os.getpid()),
                '--timeout', str(self.session_timeout)]
        command = self.privilege_prefix + args
        log_handle = None
        try:
            if self._launch_fn is not None:
                self._process = self._launch_fn(command)
            else:
                log_handle = open(self._helper_log, 'wb')
                self._process = subprocess.Popen(command, stdin=subprocess.DEVNULL,
                                                 stdout=log_handle, stderr=subprocess.STDOUT,
                                                 start_new_session=True, close_fds=True)
        except Exception as exc:
            self._cleanup_runtime()
            self._fail_inactive()
            raise RiseupAppError('Could not start the isolated RiseupVPN helper: ' + str(exc)[:160])
        finally:
            if log_handle is not None:
                try:
                    log_handle.close()
                except Exception:
                    pass

        ready = self._wait_control_ready(pump)
        if not ready.get('ok'):
            error = ready.get('error') or 'isolated helper did not start'
            self._cleanup_failed()
            raise RiseupAppError('Isolated RiseupVPN helper could not start: ' + error[:300] + '. Torrents were not started.')
        helper_state = ready.get('state') or {}
        if helper_state.get('relay_port'):
            self._relay_port = int(helper_state['relay_port'])
        response = self._control({'cmd': 'relay-start'}, timeout=8.0)
        if not response or not response.get('ok'):
            error = (response or {}).get('error') or 'API relay did not start'
            self._cleanup_failed()
            raise RiseupAppError('Isolated RiseupVPN API relay failed: ' + error[:200] + '. Torrents were not started.')
        self._launch_log_offset = self._log_offset()
        response = self._control({'cmd': 'launch-vpn'}, timeout=10.0)
        if not response or not response.get('ok'):
            error = (response or {}).get('error') or 'RiseupVPN did not launch'
            self._cleanup_failed()
            raise RiseupAppError('RiseupVPN could not launch in the isolated namespace: ' + error[:200] + '. Torrents were not started.')
        probe = self._wait_for_api(pump)
        if not probe.get('reachable'):
            error = probe.get('error') or 'API not reachable'
            self._cleanup_failed()
            raise RiseupAppError('RiseupVPN control API is not reachable in the isolated namespace: ' + error[:200] + '. Torrents were not started.')
        initialized, note = self._wait_for_initialization(pump)
        if not initialized:
            self._cleanup_failed()
            raise RiseupAppError('RiseupVPN did not finish starting in the isolated namespace: ' + (note or 'unknown') + '. Torrents were not started.')
        try:
            self._client_for().start()
        except Exception as exc:
            self._cleanup_failed()
            raise RiseupAppError('Could not connect RiseupVPN in the isolated namespace: ' + str(exc)[:160] + '. Torrents were not started.')
        deadline = self.clock() + min(self.connect_timeout, 60.0)
        state = ''
        start_attempts = 1
        last_start = self.clock()
        while self.clock() < deadline:
            self._pump(pump)
            if self._process is not None and self._process.poll() is not None:
                break
            try:
                state = self._client_for().status()
            except Exception:
                state = ''
            if state == 'on':
                break
            # The installed RiseupVPN app can accept /vpn/start while its
            # backend is still initializing and report off/failed.  Retry the
            # documented start request after the backend is ready instead of
            # treating the first transient refusal as a hard failure.
            now = self.clock()
            if state in ('off', 'failed') and start_attempts < 6 and now - last_start >= 2.5:
                try:
                    self._client_for().start()
                except Exception:
                    pass
                start_attempts += 1
                last_start = now
            self.sleep(0.25)
        if state != 'on':
            self._cleanup_failed()
            raise RiseupAppError('RiseupVPN did not connect inside the isolated namespace in time. Torrents were not started.')
        locked = self._control({'cmd': 'lock-dns'}, timeout=8.0)
        if not locked or not locked.get('ok'):
            error = (locked or {}).get('error') or 'DNS lock failed'
            self._cleanup_failed()
            raise RiseupAppError('Could not lock bootstrap DNS inside the isolated namespace: ' + error[:200] + '. Torrents were not started.')
        worker = self._start_worker(pump, timeout=20.0)
        if not worker.get('ok'):
            error = worker.get('error') or 'worker did not start'
            self._cleanup_failed()
            raise RiseupAppError('RiseupVPN reports connected, but the isolated tunnel or torrent worker could not be verified: ' + error[:200] + '. Torrents were not started.')
        hs = self._control({'cmd': 'status'}, timeout=2.0) or {}
        info2 = hs.get('state') or {}
        self._tunnel = str(info2.get('tunnel') or 'tun0')
        self._active = True
        self._owned = True
        self._launched = True
        self._state = 'PROTECTED'
        self._message = ('RiseupVPN connected in an isolated namespace • kill switch active inside the '
                         'namespace • VPN route via ' + self._tunnel + ' (' + self._tunnel_ip + ') • '
                         'host route and firewall are unchanged')
        self._last_status = {'state': 'on', 'api_port': self._api_port,
                             'relay_port': self._relay_port, 'namespace': 'aevora-riseup'}
        self._recover_delay = 5.0
        self._recover_error = ''
        return self._status_dict()

    def _lost(self, message, reconnect=True):
        self._state = 'RECONNECTING' if reconnect else 'ERROR'
        self._message = message
        automatic = bool(reconnect and self._launched and self._owned and not self._user_stopped)
        if automatic:
            self._message = message + ' Aevora is reconnecting automatically.'
            self._schedule_recovery()
        return self._status_dict()

    def _schedule_recovery(self):
        if not (self._launched and self._owned):
            return
        now = self.clock()
        with self._lock:
            if self._recover_inflight:
                return
            if now - self._recover_last < self._recover_delay:
                return
            self._recover_inflight = True
            self._recover_last = now

        def worker():
            ok = False
            error = ''
            try:
                ok, error = self._recover_once()
            except Exception as exc:
                error = str(exc)[:160]
            with self._lock:
                self._recover_inflight = False
                if not ok:
                    self._recover_error = error
                    self._recover_delay = min(30.0, max(1.0, self._recover_delay * 2.0))

        threading.Thread(target=worker, daemon=True, name='aevora-riseup-isolated-recover').start()

    def _recover_once(self):
        if not self._active or self._user_stopped:
            return False, 'stopped'
        hs = self._control({'cmd': 'status'}, timeout=2.0)
        if not hs or not hs.get('ok'):
            return False, 'isolated helper is not answering'
        info = hs.get('state') or {}
        pids = info.get('pids_alive') or {}
        if not pids.get('relay'):
            relay = self._control({'cmd': 'relay-start'}, timeout=8.0)
            if not relay or not relay.get('ok'):
                return False, 'API relay could not restart'
        if not pids.get('vpn'):
            launched = self._control({'cmd': 'launch-vpn'}, timeout=10.0)
            if not launched or not launched.get('ok'):
                return False, 'RiseupVPN could not be relaunched'
            probe = self._wait_for_api(timeout=min(self.launch_timeout, 20.0))
            if not probe.get('reachable'):
                return False, probe.get('error') or 'API did not return'
            ready, note = self._wait_for_initialization()
            if not ready:
                return False, note or 'app did not initialize'
        try:
            status = self._client_for().status()
        except Exception as exc:
            return False, 'control API not answering: ' + str(exc)[:120]
        start_issued = False
        deadline = self.clock() + 45.0
        while self.clock() < deadline and self._active and not self._user_stopped:
            hs = self._control({'cmd': 'status'}, timeout=2.0)
            if hs and hs.get('ok'):
                info = hs.get('state') or {}
                if (info.get('tunnel') and info.get('tunnel_ip') and status == 'on'):
                    res = self._start_worker(timeout=15.0)
                    if res.get('ok'):
                        with self._lock:
                            self._tunnel = str(info.get('tunnel') or self._tunnel or 'tun0')
                        return True, ''
                    return False, res.get('error') or 'worker did not bind'
            try:
                status = self._client_for().status()
            except Exception as exc:
                return False, 'control API not answering: ' + str(exc)[:120]
            # While RiseupVPN reports 'on' it may still be establishing the tunnel and
            # retrying gateways itself. Do not stop/start it during that window.
            if status in ('off', 'failed'):
                if not start_issued:
                    self._control({'cmd': 'cleanup-stale-tun'}, timeout=10.0)
                    try:
                        self._client_for().start()
                        start_issued = True
                    except Exception:
                        pass
            self.sleep(0.5)
        return False, 'RiseupVPN did not reconnect in time'

    def poll_status(self):
        if not self._active:
            return self._status_dict()
        if self._process is not None:
            try:
                if self._process.poll() is not None:
                    self._cleanup_runtime()
                    self._fail_inactive()
                    self._state = 'ERROR'
                    self._message = ('The isolated RiseupVPN helper stopped unexpectedly. Torrents stopped; '
                                     'protection is not active.')
                    return self._status_dict()
            except Exception:
                pass
        hs = self._control({'cmd': 'status'}, timeout=1.5)
        if not hs or not hs.get('ok'):
            return self._lost('The isolated RiseupVPN helper is not answering. Torrents paused while protection cannot be verified.')
        info = hs.get('state') or {}
        pids = info.get('pids_alive') or {}
        if not pids.get('vpn') or not pids.get('relay'):
            return self._lost('RiseupVPN or its isolated API relay stopped. Torrents paused while protection is restored.')
        try:
            status = self._client_for().status()
        except Exception as exc:
            return self._lost('RiseupVPN control is not answering in the isolated namespace (%s). Torrents paused while protection cannot be verified.' % str(exc)[:120])
        if status == 'on':
            tunnel = str(info.get('tunnel') or '')
            tunnel_ip = str(info.get('tunnel_ip') or '')
            if not tunnel or not tunnel_ip:
                return self._lost('RiseupVPN reports connected, but no active isolated VPN tunnel was found. Torrents paused while protection cannot be verified.')
            if not info.get('worker_ready') or tunnel_ip != self._tunnel_ip:
                worker = self._start_worker(timeout=15.0)
                if not worker.get('ok'):
                    return self._lost('RiseupVPN tunnel is up, but the isolated torrent worker is not ready. Torrents paused while protection cannot be verified.')
                with self._lock:
                    self._tunnel = tunnel
                    self._tunnel_ip = tunnel_ip
            self._state = 'PROTECTED'
            self._tunnel = tunnel
            self._tunnel_ip = tunnel_ip
            self._message = ('RiseupVPN connected in an isolated namespace • kill switch active inside the '
                             'namespace • VPN route via ' + tunnel + ' (' + tunnel_ip + ') • '
                             'host route and firewall are unchanged')
            self._last_status = {'state': status, 'api_port': self._api_port,
                                 'relay_port': self._relay_port, 'namespace': 'aevora-riseup'}
            self._recover_delay = 5.0
            self._recover_error = ''
            return self._status_dict()
        if status in ('starting', 'stopping'):
            return self._lost('RiseupVPN is reconnecting in the isolated namespace. Torrents paused; they resume only after the tunnel and worker are verified.')
        return self._lost('RiseupVPN disconnected inside the isolated namespace. Torrents paused; they resume only after protection is restored.')

    def disconnect(self, app_quit=False, auto_disconnect=True):
        was_active = bool(self._active)
        self._user_stopped = True
        if was_active or self._process is not None:
            try:
                self._control({'cmd': 'quit'}, timeout=20.0)
            except Exception:
                pass
        proc = self._process
        self._process = None
        if proc is not None:
            try:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except Exception:
                        proc.kill()
            except Exception:
                pass
        self._cleanup_runtime()
        self._fail_inactive()
        self._state = 'OFF'
        self._message = 'VPN protection is off. Aevora closed the isolated RiseupVPN session it started.'
        result = {'owned': True, 'disconnected': was_active,
                  'message': 'isolated namespace removed'}
        if not was_active:
            result['disconnected'] = False
        return result

    def shutdown(self, app_quit=True, auto_disconnect=True):
        return self.disconnect(app_quit=app_quit, auto_disconnect=auto_disconnect)

    def launch(self, api_port=None):
        return False


class RiseupAppController:
    """Owns RiseupVPN detection, launch, official API control and ownership.

    ``_owned`` means Aevora called /vpn/start for the current session.
    ``_launched`` means Aevora launched the RiseupVPN process.  A session the
    user started/connected independently is never stopped or quit by Aevora.
    """

    def __init__(self, settings, platform=None, client_factory=None, detect_fn=None,
                 launch_fn=None, tunnel_fn=None, route_fn=None, process_fn=None,
                 token_reader=None, token_path=None, port_picker=None, clock=None,
                 launch_timeout=25.0, connect_timeout=45.0, client_timeout=1.5,
                 log_path=None, readiness_fn=None, startup_delay=2.0,
                 firewall_cleanup_fn=None):
        self.settings = settings
        self.platform = platform or current_platform()
        self._client_factory = client_factory
        self._detect_fn = detect_fn
        self._launch_fn = launch_fn
        self._tunnel_fn = tunnel_fn
        self._route_fn = route_fn
        self._process_fn = process_fn
        self._token_reader = token_reader
        self._token_path = token_path
        self._port_picker = port_picker
        self.clock = clock or time.monotonic
        self.sleep = time.sleep
        self.launch_timeout = float(launch_timeout)
        self.connect_timeout = float(connect_timeout)
        self.client_timeout = float(client_timeout)
        self.log_path = default_log_path() if log_path is None else str(log_path)
        self._readiness_fn = readiness_fn
        self._firewall_cleanup_fn = firewall_cleanup_fn
        self.startup_delay = float(startup_delay)
        self._launch_log_offset = 0
        self._detect_cache = None
        self._detect_time = 0.0
        self._launched = False
        self._owned = False
        self._active = False
        self._process = None
        self._api_port = None
        self._client = None
        self._client_port = None
        self._tunnel = ''
        self._last_status = {}
        self._state = 'OFF'
        self._message = ''
        self._user_stopped = False
        self._reconnect_inflight = False
        self._reconnect_owned_pending = False
        self._reconnect_last = 0.0
        self._reconnect_delay = 5.0
        self._reconnect_error = ''
        self._lock = threading.Lock()

    def detect(self, force=False):
        now = self.clock()
        if not force and self._detect_cache is not None and now - self._detect_time < 3.0:
            return self._detect_cache
        if self._detect_fn is not None:
            info = self._detect_fn(self.platform)
        else:
            info = detect_riseup_app(self.platform)
        self._detect_cache = dict(info)
        self._detect_time = now
        return info

    def _read_token(self):
        if self._token_reader is not None:
            return self._token_reader()
        return read_auth_token(self._token_path)

    def _make_client(self, port):
        if self._client_factory is not None:
            try:
                return self._client_factory(port=port, token_reader=self._read_token,
                                            timeout=self.client_timeout)
            except TypeError:
                return self._client_factory(port)
        return RiseupApiClient(port, token_reader=self._read_token, timeout=self.client_timeout)

    def _client_for(self, port=None):
        port = int(port if port is not None else self._api_port or 0)
        if not self._client or self._client_port != port:
            self._client = self._make_client(port)
            self._client_port = port
        return self._client

    def _pick_port(self):
        if self._port_picker is not None:
            return int(self._port_picker())
        for _ in range(20):
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                sock.bind((RISEUP_API_HOST, 0))
                port = sock.getsockname()[1]
            finally:
                sock.close()
            if port >= 1024 and port not in (6061, 8080):
                return port
        return 43117

    def _processes(self):
        if self._process_fn is not None:
            try:
                return list(self._process_fn())
            except Exception:
                return []
        return list_riseup_processes()

    def _vpn_routes(self):
        if self._route_fn is not None:
            try:
                return list(self._route_fn())
            except Exception:
                return []
        return vpn_route_interfaces()

    def _tunnel_interface(self):
        if self._tunnel_fn is not None:
            try:
                value = self._tunnel_fn()
            except Exception:
                value = ''
            return str(value or '')
        routes = self._vpn_routes()
        return routes[0] if routes else ''

    def launch(self, api_port=None):
        info = self.detect(force=True)
        if not info.get('installed') or not info.get('path'):
            return False
        if self.platform != 'linux':
            return False
        if info.get('running') and not self._launched:
            return False
        port = int(api_port or self._pick_port())
        self._launch_log_offset = self._log_size()
        launched = None
        if self._launch_fn is not None:
            try:
                launched = self._launch_fn(info['path'], port)
            except Exception:
                launched = None
        else:
            try:
                launched = subprocess.Popen(
                    [info['path'], '--web-api', '--web-port', str(port)],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)
            except Exception:
                launched = None
        if not launched:
            return False
        self._process = launched if hasattr(launched, 'poll') else None
        self._launched = True
        self._api_port = port
        self._client = None
        self._client_port = None
        return True

    def _process_alive(self):
        proc = self._process
        if proc is None or not hasattr(proc, 'poll'):
            return None
        try:
            return proc.poll() is None
        except Exception:
            return None

    def probe(self, timeout=None, port=None):
        try:
            state = self._client_for(port).status(timeout=timeout)
            return {'reachable': True, 'state': state, 'error': ''}
        except Exception as exc:
            return {'reachable': False, 'state': '', 'error': str(exc)[:200]}

    def _wait_for_api(self, port, pump=None, timeout=None):
        deadline = self.clock() + (self.launch_timeout if timeout is None else float(timeout))
        last_error = ''
        while self.clock() < deadline:
            if pump is not None:
                try:
                    pump()
                except Exception:
                    pass
            if self._process_alive() is False:
                last_error = 'RiseupVPN exited before its control API started'
                break
            probe = self.probe(port=port)
            if probe['reachable']:
                return probe
            last_error = probe.get('error', '')
            self.sleep(0.2)
        return {'reachable': False, 'state': '', 'error': last_error or 'control API not reachable'}

    def _log_size(self):
        if not self.log_path:
            return 0
        try:
            return os.path.getsize(self.log_path)
        except OSError:
            return 0

    def _log_since(self, offset):
        if not self.log_path:
            return '', False
        try:
            with open(self.log_path, 'rb') as handle:
                handle.seek(0, os.SEEK_END)
                size = handle.tell()
                if size < offset:
                    offset = 0
                handle.seek(offset)
                data = handle.read(65536)
            return data.decode('utf-8', 'replace'), True
        except OSError:
            return '', False

    def _wait_for_initialization(self, pump=None):
        """Wait until RiseupVPN's web API is safe to call /vpn/start.

        Upstream starts the web API before InitializeBitmaskContext finishes;
        calling /vpn/start while ctx.bm is still nil can crash the Go process.
        The app logs "Updating status in context" after ctx.bm is ready.
        """
        if self._readiness_fn is not None:
            try:
                result = self._readiness_fn()
            except Exception as exc:
                return False, str(exc)[:160]
            if result is False or result is None:
                return False, 'the app did not finish initializing'
            if isinstance(result, str):
                return False, result[:160]
            return True, ''
        start = self.clock()
        deadline = start + min(max(self.launch_timeout, 1.0), 8.0)
        while self.clock() < deadline:
            if pump is not None:
                try:
                    pump()
                except Exception:
                    pass
            if self._process_alive() is False:
                return False, 'RiseupVPN exited before finishing initialization'
            text, exists = self._log_since(self._launch_log_offset)
            if exists:
                if 'Updating status in context' in text:
                    return True, ''
                if 'Could not initialize bitmask' in text:
                    return False, 'RiseupVPN could not initialize its VPN backend'
                if 'Could not acquire PID' in text:
                    return False, 'RiseupVPN reports another instance is already running'
            elif self.clock() - start >= self.startup_delay:
                # Log unavailable: allow start only after a short init grace period.
                return True, ''
            self.sleep(0.1)
        return False, 'RiseupVPN did not finish starting in time'

    def is_active(self):
        return bool(self._active)

    def is_owned(self):
        return bool(self._owned)

    def _status_dict(self):
        status = self._last_status or {}
        return {
            'state': self._state,
            'message': self._message,
            'tunnel': self._tunnel,
            'api_port': self._api_port,
            'owned': bool(self._owned),
            'launched': bool(self._launched),
            'status': dict(status),
        }

    def _fail_inactive(self):
        self._active = False
        self._tunnel = ''
        self._state = 'OFF'
        self._message = ''
        with self._lock:
            self._reconnect_inflight = False
            self._reconnect_owned_pending = False

    def _clear_api(self):
        self._api_port = None
        self._client = None
        self._client_port = None
        self._process = None
        self._launched = False

    def _wait_process_exit(self, timeout=6.0):
        proc = self._process
        if proc is None or not hasattr(proc, 'poll'):
            return True
        deadline = self.clock() + float(timeout)
        while self.clock() < deadline:
            try:
                if proc.poll() is not None:
                    return True
            except Exception:
                return True
            self.sleep(0.1)
        return False

    def _quit_launched(self):
        """Quit the app Aevora launched; returns (ok, message)."""
        error = ''
        if self._api_port:
            try:
                self._client_for(self._api_port).quit()
            except Exception as exc:
                error = str(exc)[:160]
        exited = self._wait_process_exit()
        if not exited:
            return False, error or 'RiseupVPN did not exit after the quit request'
        self._clear_api()
        return True, ''

    def _stop_api(self, quit_app=False):
        if quit_app and self._launched:
            ok, error = self._quit_launched()
            if ok:
                return True, ''
            # Fall back to the official stop endpoint so the firewall/tunnel
            # are torn down even if the GUI process did not exit.
            if self._api_port and self._client_for(self._api_port).stop() is not None:
                return True, error
            return False, error
        self._client_for(self._api_port).stop()
        return True, ''

    def _stop_helper_firewall(self):
        """Remove RiseupVPN's host firewall after an abnormal cleanup."""
        if self._firewall_cleanup_fn is not None:
            try:
                return bool(self._firewall_cleanup_fn())
            except Exception:
                return False
        helper = next((path for path in RISEUP_LINUX_HELPERS
                       if os.path.isfile(path)), '')
        pkexec = shutil.which('pkexec')
        if not helper or not pkexec:
            return False
        try:
            result = subprocess.run([pkexec, helper, 'firewall', 'stop'],
                                    capture_output=True, text=True, timeout=20)
            return result.returncode == 0
        except Exception:
            return False

    def _cleanup_failed(self):
        owned = bool(self._owned)
        launched = bool(self._launched)
        active = bool(self._active)
        process = self._process
        real_process = isinstance(process, subprocess.Popen)
        stopped = False
        if owned:
            self._owned = False
            try:
                stopped, _ = self._stop_api(quit_app=launched)
            except Exception:
                stopped = False
        elif launched and not active:
            try:
                stopped, _ = self._quit_launched()
            except Exception:
                stopped = False
        clean_exit = False
        if process is not None and hasattr(process, 'poll'):
            try:
                clean_exit = process.poll() == 0
            except Exception:
                clean_exit = False
        self._clear_api()
        # If official quit/stop did not confirm a clean exit, explicitly remove
        # RiseupVPN's firewall so a failed startup cannot leave normal internet
        # blocked. Torrents were not started on this failure path.
        if ((owned and launched) or (launched and not active)) and not (stopped and clean_exit):
            if self._firewall_cleanup_fn is not None or real_process:
                self._stop_helper_firewall()

    def _detect_existing_api(self, info):
        port = info.get('api_port')
        if port:
            return int(port)
        for proc in self._processes():
            if proc.get('api_port'):
                return int(proc['api_port'])
        return None

    def ensure(self, prompt=None, pump=None):
        """Launch/connect/verify RiseupVPN.  Returns a status dict or raises."""
        info = self.detect(force=True)
        if not info.get('app_supported'):
            message = info.get('note') or 'RiseupVPN app protection is not available on this platform.'
            if info.get('download_url'):
                message += ' Official page: ' + info['download_url']
            self._fail_inactive()
            raise RiseupAppError(message, download_needed=False)
        if not info.get('installed'):
            message = ('RiseupVPN is not installed. Install the official app from %s, then start '
                       'torrent protection again. Aevora does not bundle RiseupVPN. Torrents were '
                       'not started.' % info.get('download_url', RISEUP_DOWNLOAD_URLS['linux']))
            self._fail_inactive()
            if prompt is not None:
                prompt('download', message)
            raise RiseupAppError(message, download_needed=True)

        was_active = bool(self._active)
        existing_port = self._detect_existing_api(info)
        running = bool(info.get('running')) or bool(self._processes())
        just_launched = False
        if running and not existing_port:
            message = ('RiseupVPN is already running without its official local control API '
                       '(for example, it was started from the desktop menu). Aevora cannot control '
                       'or verify that session, so torrents stay paused. Quit RiseupVPN, then start '
                       'torrent protection again, or use another protection method. Official page: '
                       + info.get('download_url', RISEUP_DOWNLOAD_URLS['linux']))
            retried = False
            if prompt is not None:
                retried = bool(prompt('api', message))
            if retried:
                info = self.detect(force=True)
                existing_port = self._detect_existing_api(info)
                running = bool(info.get('running')) or bool(self._processes())
            if not existing_port:
                self._fail_inactive()
                raise RiseupAppError('RiseupVPN is still running without its official local control '
                                     'API. Quit RiseupVPN and try again. Torrents were not started.')

        if existing_port:
            self._api_port = int(existing_port)
            probe = self.probe(port=self._api_port)
            if not probe['reachable']:
                probe = self._wait_for_api(self._api_port, pump, timeout=min(3.0, self.launch_timeout))
            if not probe['reachable']:
                message = ('RiseupVPN is running, but its local control API at 127.0.0.1:%d is not '
                           'answering (%s). Quit RiseupVPN, then start torrent protection again. '
                           'Torrents stay paused until the VPN can be verified.'
                           % (self._api_port, probe.get('error', '')[:160]))
                retried = bool(prompt('api', message)) if prompt is not None else False
                if retried:
                    probe = self._wait_for_api(self._api_port, pump, timeout=min(3.0, self.launch_timeout))
                if not probe['reachable']:
                    self._clear_api()
                    self._fail_inactive()
                    raise RiseupAppError(message)
        else:
            conflicts = self._vpn_routes()
            if conflicts:
                message = ('Another VPN appears to be active (%s). RiseupVPN routes all system '
                           'traffic and would conflict with that existing VPN session, so Aevora '
                           'did not start it. Disconnect the other VPN, then Retry. Torrents were '
                           'not started.' % ', '.join(conflicts))
                retried = bool(prompt('conflict', message)) if prompt is not None else False
                if retried:
                    conflicts = self._vpn_routes()
                if conflicts:
                    self._fail_inactive()
                    raise RiseupAppError('Another VPN is still active (%s). Torrents were not '
                                         'started.' % ', '.join(conflicts))
            port = self._pick_port()
            if not self.launch(api_port=port):
                self._fail_inactive()
                raise RiseupAppError('RiseupVPN is installed but could not be launched with its '
                                     'official local control API. You can open RiseupVPN and '
                                     'connect manually, but Aevora cannot verify it; torrents stay '
                                     'paused. Official page: ' + info.get('download_url', ''))
            just_launched = True
            probe = self._wait_for_api(port, pump)
            if not probe['reachable']:
                message = ('RiseupVPN was launched, but its local control API did not become '
                           'reachable at 127.0.0.1:%d (%s). Connect manually in RiseupVPN, then '
                           'Retry. Torrents stay paused until Aevora can verify the VPN. Official '
                           'page: %s'
                           % (port, probe.get('error', '')[:160], info.get('download_url', '')))
                retried = bool(prompt('manual', message)) if prompt is not None else False
                if retried:
                    fresh = self.detect(force=True)
                    port2 = self._detect_existing_api(fresh) or port
                    self._api_port = int(port2)
                    probe = self.probe(port=port2)
                if not probe['reachable']:
                    self._cleanup_failed()
                    self._fail_inactive()
                    raise RiseupAppError('RiseupVPN control is still not reachable. Torrents were '
                                         'not started.')
            self._api_port = int(port)

        client = self._client_for(self._api_port)
        try:
            status = client.status()
        except Exception as exc:
            self._cleanup_failed()
            self._fail_inactive()
            raise RiseupAppError('Could not read RiseupVPN status: %s. Torrents stay paused.'
                                 % str(exc)[:200])

        if status != 'on':
            conflicts = self._vpn_routes()
            if conflicts:
                message = ('Another VPN appears to be active (%s) while RiseupVPN is not connected. '
                           'Disconnect it, then Retry. Torrents stay paused.'
                           % ', '.join(conflicts))
                retried = bool(prompt('conflict', message)) if prompt is not None else False
                if retried:
                    conflicts = self._vpn_routes()
                    try:
                        status = client.status()
                    except Exception:
                        status = ''
                if conflicts:
                    self._cleanup_failed()
                    self._fail_inactive()
                    raise RiseupAppError('Another VPN is still active (%s). Torrents were not '
                                         'started.' % ', '.join(conflicts))

        def wait_for_on(timeout):
            deadline = self.clock() + float(timeout)
            last = ''
            while self.clock() < deadline:
                if pump is not None:
                    try:
                        pump()
                    except Exception:
                        pass
                self.sleep(0.25)
                try:
                    last = client.status()
                except Exception:
                    last = ''
                if last == 'on':
                    return 'on'
                if self._process_alive() is False:
                    return last or 'off'
            return last

        manual_connected = False
        if status in ('off', 'failed') and self._launched:
            ready, note = self._wait_for_initialization(pump)
            if not ready:
                if self._process_alive() is False:
                    message = ('RiseupVPN exited before it finished starting (%s). Torrents '
                               'were not started.' % note)
                    self._cleanup_failed()
                    self._fail_inactive()
                    raise RiseupAppError(message)
                message = ('RiseupVPN is running, but Aevora could not verify that it finished '
                           'starting (%s). Connect in RiseupVPN, then Retry. Torrents stay '
                           'paused until the VPN is verified. Official page: %s'
                           % (note, info.get('download_url', '')))
                retried = bool(prompt('manual', message)) if prompt is not None else False
                if retried:
                    try:
                        status = client.status()
                    except Exception:
                        status = ''
                    if status == 'on':
                        manual_connected = True
                    else:
                        self._cleanup_failed()
                        self._fail_inactive()
                        raise RiseupAppError('RiseupVPN is still not connected. Torrents were '
                                             'not started.')
                else:
                    self._cleanup_failed()
                    self._fail_inactive()
                    raise RiseupAppError(message)
        if status in ('off', 'failed') and not manual_connected:
            try:
                client.start()
                self._owned = True
                self._user_stopped = False
            except Exception as exc:
                message = ('Aevora could not connect RiseupVPN automatically: %s. Approve any '
                           'administrator/polkit prompt, connect manually in RiseupVPN, then Retry. '
                           'Torrents stay paused until the VPN is verified.' % str(exc)[:160])
                retried = bool(prompt('manual', message)) if prompt is not None else False
                if retried:
                    try:
                        status = client.status()
                    except Exception:
                        status = ''
                    if status == 'on':
                        manual_connected = True
                    else:
                        self._cleanup_failed()
                        self._fail_inactive()
                        raise RiseupAppError('RiseupVPN is still not connected. Torrents were not '
                                             'started.')
                else:
                    self._cleanup_failed()
                    self._fail_inactive()
                    raise RiseupAppError(message)
            else:
                status = wait_for_on(self.connect_timeout)
                if status != 'on':
                    message = ('RiseupVPN did not become connected automatically. Approve any '
                               'administrator/polkit prompt, connect in RiseupVPN, then Retry. '
                               'Torrents stay paused until the VPN is verified. Official page: %s'
                               % info.get('download_url', ''))
                    retried = bool(prompt('manual', message)) if prompt is not None else False
                    if retried:
                        try:
                            status = client.status()
                        except Exception:
                            status = ''
                        if status == 'on':
                            manual_connected = True
                        else:
                            self._cleanup_failed()
                            self._fail_inactive()
                            raise RiseupAppError('RiseupVPN is still not connected. Torrents were '
                                                 'not started.')
                    else:
                        self._cleanup_failed()
                        self._fail_inactive()
                        raise RiseupAppError(message)
        elif status in ('starting', 'stopping'):
            status = wait_for_on(self.connect_timeout)
            if status == 'off' and self._owned:
                try:
                    client.start()
                    status = wait_for_on(self.connect_timeout)
                except Exception:
                    pass
            if status != 'on':
                message = ('RiseupVPN did not finish connecting. Connect in RiseupVPN, then Retry. '
                           'Torrents stay paused until the VPN is verified.')
                retried = bool(prompt('manual', message)) if prompt is not None else False
                if retried:
                    try:
                        status = client.status()
                    except Exception:
                        status = ''
                    if status == 'on':
                        manual_connected = True
                    else:
                        self._cleanup_failed()
                        self._fail_inactive()
                        raise RiseupAppError('RiseupVPN is still not connected. Torrents were not '
                                             'started.')
                else:
                    self._cleanup_failed()
                    self._fail_inactive()
                    raise RiseupAppError(message)

        if manual_connected:
            self._owned = False

        if status != 'on':
            self._cleanup_failed()
            self._fail_inactive()
            raise RiseupAppError('RiseupVPN is not connected. Torrents were not started.')

        tunnel = self._tunnel_interface()
        if not tunnel:
            if self._owned:
                self._owned = False
                try:
                    self._stop_api(quit_app=self._launched)
                except Exception:
                    pass
            elif just_launched and not was_active:
                try:
                    self._quit_launched()
                except Exception:
                    pass
            self._clear_api()
            self._fail_inactive()
            raise RiseupAppError(
                'RiseupVPN reports connected, but no active VPN route was found. Aevora cannot '
                'verify that torrent traffic uses the RiseupVPN tunnel, so torrents were not '
                'started. Check RiseupVPN, then Retry. Torrents stay paused.')

        self._owned = bool(self._owned and not manual_connected)
        self._tunnel = tunnel
        self._last_status = {'state': status, 'api_port': self._api_port}
        self._active = True
        self._user_stopped = False
        self._state = 'PROTECTED'
        self._message = (
            'RiseupVPN connected • OS firewall/kill switch active (managed by RiseupVPN) • '
            'VPN route via ' + tunnel +
            (' • connected by you; Aevora will not disconnect it' if not self._owned
             else ' • connected by Aevora'))
        self._reconnect_delay = 5.0
        self._reconnect_error = ''
        return {
            'state': 'PROTECTED',
            'message': self._message,
            'tunnel': tunnel,
            'api_port': self._api_port,
            'owned': bool(self._owned),
            'launched': bool(self._launched),
            'status': dict(self._last_status),
        }

    def _reconnect_once(self):
        if not (self._launched and self._owned):
            return False, 'connect RiseupVPN manually'
        port = self._api_port
        if not port:
            return False, 'RiseupVPN control port is unknown'
        try:
            state = self._client_for(port).status()
        except Exception:
            state = None
        if state in ('on', 'starting'):
            return True, ''
        # Restart only the app Aevora launched, which cleans its firewall and
        # OpenVPN process through the official quit handler, then reconnect.
        try:
            ok, error = self._quit_launched()
        except Exception as exc:
            ok, error = False, str(exc)[:160]
        if not ok:
            return False, error or 'could not restart RiseupVPN'
        info = self.detect(force=True)
        if info.get('running'):
            return False, 'RiseupVPN is still running; quit it and connect manually'
        port2 = self._pick_port()
        self._api_port = port2
        if not self.launch(api_port=port2):
            self._clear_api()
            return False, 'could not relaunch RiseupVPN'
        probe = self._wait_for_api(port2, None)
        if not probe.get('reachable'):
            self._cleanup_failed()
            return False, probe.get('error') or 'RiseupVPN control did not start'
        ready, note = self._wait_for_initialization()
        if not ready:
            self._cleanup_failed()
            return False, 'RiseupVPN did not finish starting: ' + (note or 'unknown')
        try:
            self._client_for(port2).start()
        except Exception as exc:
            self._cleanup_failed()
            return False, 'could not reconnect RiseupVPN: ' + str(exc)[:120]
        deadline = self.clock() + min(self.connect_timeout, 20.0)
        while self.clock() < deadline:
            if self._user_stopped or not self._active:
                return False, 'stopped'
            self.sleep(0.25)
            try:
                status = self._client_for(port2).status()
            except Exception:
                status = None
            if status == 'on':
                return True, ''
        return False, 'RiseupVPN did not reconnect in time'

    def _schedule_reconnect(self):
        if not (self._launched and self._owned):
            return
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
                ok, error = self._reconnect_once()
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
                    self._stop_api(quit_app=self._launched)
                except Exception:
                    pass

        threading.Thread(target=worker, daemon=True, name='aevora-riseup-reconnect').start()

    def _lost(self, message, reconnect=True):
        self._state = 'RECONNECTING'
        self._message = message
        automatic = bool(reconnect and self._launched and self._owned and not self._user_stopped)
        if automatic:
            self._schedule_reconnect()
            self._message = message + ' Aevora is reconnecting automatically.'
        elif reconnect and not (self._launched and self._owned):
            self._message = message + ' Reconnect in RiseupVPN or restart torrent protection.'
        return self._status_dict()

    def poll_status(self):
        if not self._active:
            return self._status_dict()
        with self._lock:
            pending_owned = self._reconnect_owned_pending
        try:
            state = self._client_for(self._api_port).status()
        except Exception as exc:
            return self._lost('RiseupVPN control is not answering (%s). Torrents paused while '
                              'protection cannot be verified.' % str(exc)[:120])
        if state == 'on':
            tunnel = self._tunnel_interface()
            if not tunnel:
                return self._lost('RiseupVPN reports connected, but no active VPN route was found. '
                                  'Torrents paused while protection cannot be verified.')
            if pending_owned:
                with self._lock:
                    self._reconnect_owned_pending = False
                if self._active and not self._user_stopped:
                    self._owned = True
            self._tunnel = tunnel
            self._last_status = {'state': state, 'api_port': self._api_port}
            self._state = 'PROTECTED'
            self._message = (
                'RiseupVPN connected • OS firewall/kill switch active (managed by RiseupVPN) • '
                'VPN route via ' + tunnel +
                (' • connected by you; Aevora will not disconnect it' if not self._owned
                 else ' • connected by Aevora'))
            self._reconnect_delay = 5.0
            self._reconnect_error = ''
            return self._status_dict()
        if state in ('starting', 'stopping'):
            return self._lost('RiseupVPN is reconnecting. Torrents paused; they resume only after '
                              'the tunnel is verified.')
        return self._lost('RiseupVPN disconnected. Torrents paused; they resume only after '
                          'protection is restored.')

    def disconnect(self, app_quit=False, auto_disconnect=True):
        """Stop Aevora's protection.  Never disconnect a user-started session."""
        was_active = bool(self._active)
        was_owned = bool(self._owned)
        was_launched = bool(self._launched)
        self._user_stopped = True
        self._active = False
        self._state = 'OFF'
        self._message = ''
        self._tunnel = ''
        self._last_status = {}
        with self._lock:
            self._reconnect_owned_pending = False
        result = {'disconnected': False, 'owned': was_owned, 'left_user_session': False,
                  'launched': was_launched, 'left_connected': False, 'message': ''}
        if was_owned and (not app_quit or auto_disconnect):
            try:
                if was_launched:
                    ok, error = self._quit_launched()
                    if ok:
                        result['disconnected'] = True
                    else:
                        try:
                            self._client_for(self._api_port).stop()
                            result['disconnected'] = True
                            result['message'] = 'RiseupVPN quit failed (%s); the VPN was stopped ' \
                                                'through the official API.' % (error or 'unknown')
                        except Exception as exc2:
                            result['message'] = 'RiseupVPN disconnect failed: %s' % str(exc2)[:160]
                else:
                    self._client_for(self._api_port).stop()
                    result['disconnected'] = True
            except Exception as exc:
                result['message'] = 'RiseupVPN disconnect failed: ' + str(exc)[:160]
            self._clear_api()
        elif was_active and not was_owned:
            result['left_user_session'] = True
            # Leave the user's app/session untouched, but forget our handle.
            self._clear_api()
        elif was_owned and app_quit and not auto_disconnect:
            result['left_connected'] = True
            self._clear_api()
        else:
            self._clear_api()
        self._owned = False
        return result
