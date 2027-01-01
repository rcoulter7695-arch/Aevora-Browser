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
import hashlib
import http.client
import ipaddress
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
import urllib.parse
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
RISEUP_GATEWAY_URL = 'https://api.black.riseup.net/3/config/eip-service.json'
DEFAULT_PREFERRED_LOCATIONS = ('Miami', 'Montreal')
DEFAULT_EXCLUDED_LOCATIONS = ('California',)
CALIFORNIA_LOCATION_NAMES = frozenset((
    'california', 'san francisco', 'los angeles', 'san jose', 'san diego',
    'sacramento', 'fresno', 'oakland', 'long beach', 'bakersfield', 'anaheim',
    'riverside', 'stockton', 'irvine', 'santa ana', 'santa barbara', 'berkeley',
    'palo alto', 'mountain view', 'sunnyvale', 'pasadena', 'santa monica',
    'san bernardino', 'santa clara', 'santa cruz', 'monterey', 'ventura',
    'modesto', 'chico', 'redding', 'eureka', 'los gatos', 'burbank',
    'glendale', 'torrance', 'pomona', 'escondido', 'oceanside', 'hayward',
    'fremont', 'vallejo', 'fairfield', 'visalia', 'salinas', 'lancaster',
    'palmdale', 'thousand oaks', 'simi valley', 'concord', 'roseville',
    'elk grove', 'culver city', 'santa rosa', 'ontario', 'rancho cucamonga',
    'garden grove', 'orange', 'fullerton', 'costa mesa', 'newport beach',
    'laguna beach', 'malibu', 'beverly hills', 'santa clarita', 'san mateo',
    'redwood city', 'menlo park', 'cupertino', 'campbell', 'los altos',
    'walnut creek', 'san ramon', 'dublin', 'livermore', 'tracy', 'manteca',
    'turlock', 'merced', 'madera', 'hanford', 'porterville', 'delano',
    'wasco', 'shafter', 'tehachapi', 'ridgecrest', 'victorville', 'hesperia',
    'apple valley', 'tustin', 'orange', 'yorba linda', 'placentia',
    'brea', 'la habra', 'westminster', 'fountain valley', 'huntington beach',
    'seal beach', 'cerritos', 'lakewood', 'downey', 'norwalk', 'whittier',
    'compton', 'carson', 'redondo beach', 'manhattan beach', 'hermosa beach',
    'el segundo', 'inglewood', 'hawthorne', 'lawndale', 'gardena',
))
LOCATION_LABEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 .'_-]{0,63}$")
MAX_LOCATION_LABELS = 32
MAX_GATEWAYS = 256
DEFAULT_AUTO_SWITCH_DWELL = 45.0
DEFAULT_POOR_GRACE = 20.0
DEFAULT_SWITCH_COOLDOWN = 120.0
DEFAULT_SWITCH_WINDOW = 600.0
DEFAULT_MAX_SWITCHES = 3
DEFAULT_POOR_RATE = 192 * 1024
DEFAULT_POOR_SEEDS = 2
DEFAULT_POOR_PEERS = 4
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


def norm_location(value):
    if not isinstance(value, str):
        return ''
    text = value.strip().casefold().replace('_', ' ').replace('-', ' ')
    return re.sub(r'\s+', ' ', text)


def parse_location_list(raw):
    """Parse a comma/newline separated location list into unique labels."""
    if raw is None:
        return []
    if isinstance(raw, (list, tuple)):
        parts = []
        for item in raw:
            if isinstance(item, str):
                parts.extend(re.split(r'[,\n;]', item))
    elif isinstance(raw, str):
        parts = re.split(r'[,\n;]', raw)
    else:
        raise ValueError('Location profile must be a list of place names.')
    out = []
    seen = set()
    for part in parts:
        label = part.strip()
        if not label:
            continue
        if not LOCATION_LABEL_RE.fullmatch(label):
            raise ValueError('Invalid location label: ' + label[:40])
        key = norm_location(label)
        if key in seen:
            continue
        seen.add(key)
        out.append(label)
        if len(out) > MAX_LOCATION_LABELS:
            raise ValueError('Too many locations in the profile.')
    return out


def is_excluded_location(location, country_code='', excluded=DEFAULT_EXCLUDED_LOCATIONS):
    """Return True when a gateway location matches any excluded place."""
    terms = set()
    if isinstance(excluded, str):
        try:
            excluded = parse_location_list(excluded)
        except ValueError:
            excluded = []
    for item in excluded or ():
        key = norm_location(item)
        if key:
            terms.add(key)
    if not terms:
        return False
    loc = norm_location(location)
    cc = norm_location(country_code)
    if loc and loc in terms:
        return True
    california_terms = {'california', 'us ca', 'us-california', 'ca california'}
    if terms & california_terms:
        if loc in CALIFORNIA_LOCATION_NAMES:
            return True
    if cc and cc in terms:
        return True
    return False


def discover_riseup_gateways(opener=None, url=None, timeout=8.0):
    """Fetch RiseupVPN's public gateway list and return validated metadata."""
    url = url or RISEUP_GATEWAY_URL
    if opener is None:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    request = urllib.request.Request(url, headers={'User-Agent': 'Aevora-RC16',
                                                   'Accept': 'application/json'})
    try:
        with opener.open(request, timeout=timeout) as response:
            raw = response.read(2 * 1024 * 1024 + 1)
    except Exception as exc:
        raise RiseupApiError('Could not discover RiseupVPN gateways: %s' % str(exc)[:160])
    if len(raw) > 2 * 1024 * 1024:
        raise RiseupApiError('RiseupVPN gateway list is too large.')
    try:
        data = json.loads(raw.decode('utf-8'))
    except Exception:
        raise RiseupApiError('RiseupVPN gateway list is not valid JSON.')
    if not isinstance(data, dict):
        raise RiseupApiError('RiseupVPN gateway list has an unexpected format.')
    locations = {}
    raw_locations = data.get('locations')
    if isinstance(raw_locations, dict):
        for name, meta in list(raw_locations.items())[:MAX_LOCATION_LABELS * 4]:
            if not isinstance(name, str) or not LOCATION_LABEL_RE.fullmatch(name.strip()):
                continue
            name = name.strip()
            meta = meta if isinstance(meta, dict) else {}
            cc = meta.get('country_code') if isinstance(meta.get('country_code'), str) else ''
            state = meta.get('state') if isinstance(meta.get('state'), str) else ''
            locations[name] = {'name': name, 'country_code': cc[:8], 'state': state[:40],
                               'timezone': str(meta.get('timezone') or '')[:8]}
    gateways = []
    seen = set()
    for gw in (data.get('gateways') if isinstance(data.get('gateways'), list) else [])[:512]:
        if not isinstance(gw, dict):
            continue
        host = str(gw.get('host') or '').strip().lower()
        ip = str(gw.get('ip_address') or '').strip()
        location = str(gw.get('location') or gw.get('location_name') or '').strip()
        try:
            ipaddress.IPv4Address(ip)
        except ValueError:
            continue
        if not host or len(host) > 253 or any(c.isspace() for c in host) or '..' in host:
            continue
        if not LOCATION_LABEL_RE.fullmatch(location):
            continue
        ports = []
        transports = []
        caps = gw.get('capabilities') if isinstance(gw.get('capabilities'), dict) else {}
        for tr in caps.get('transport') or []:
            if not isinstance(tr, dict):
                continue
            ttype = str(tr.get('type') or '')
            if ttype:
                transports.append(ttype[:16])
            if ttype != 'openvpn':
                continue
            for port in tr.get('ports') or []:
                try:
                    p = int(port)
                except (TypeError, ValueError):
                    continue
                if 1 <= p <= 65535 and p not in ports:
                    ports.append(p)
        key = (host, ip, location)
        if key in seen:
            continue
        seen.add(key)
        if location not in locations:
            locations[location] = {'name': location, 'country_code': '', 'state': '', 'timezone': ''}
        gateways.append({'host': host, 'ip': ip, 'location': location,
                         'country_code': locations[location].get('country_code', ''),
                         'state': locations[location].get('state', ''),
                         'ports': sorted(ports), 'transports': sorted(set(transports))})
        if len(gateways) >= MAX_GATEWAYS:
            break
    if not gateways:
        raise RiseupApiError('No RiseupVPN OpenVPN gateways were found in its configuration.')
    return {'locations': locations, 'gateways': gateways, 'fetched_at': time.time(),
            'source': url}


def server_memory_path():
    base = os.environ.get('AEVORA_VPN_MEMORY')
    if base:
        return Path(base)
    data_home = os.environ.get('XDG_DATA_HOME')
    if not data_home:
        data_home = os.path.join(os.path.expanduser('~'), '.local', 'share')
    return Path(data_home) / 'aevora' / 'vpn_servers.json'


class GatewayProfile:
    """Local preferred/excluded locations and remembered reliable servers."""

    def __init__(self, settings=None, memory_path=None, now=None):
        self.settings = settings
        self.memory_path = Path(memory_path) if memory_path else server_memory_path()
        self._memory = None
        self._lock = threading.Lock()
        self._now = now or time.time

    def _value(self, key):
        if self.settings is None:
            return None
        try:
            return self.settings.value(key, None)
        except Exception:
            return None

    def preferred(self):
        raw = self._value('vpn/preferredLocations')
        if raw is None:
            return list(DEFAULT_PREFERRED_LOCATIONS)
        try:
            return parse_location_list(raw)
        except ValueError:
            return list(DEFAULT_PREFERRED_LOCATIONS)

    def excluded(self):
        raw = self._value('vpn/excludedLocations')
        if raw is None:
            return list(DEFAULT_EXCLUDED_LOCATIONS)
        try:
            return parse_location_list(raw)
        except ValueError:
            return list(DEFAULT_EXCLUDED_LOCATIONS)

    def set_profile(self, preferred, excluded):
        preferred = parse_location_list(preferred)
        excluded = parse_location_list(excluded)
        if self.settings is not None:
            self.settings.setValue('vpn/preferredLocations', ', '.join(preferred))
            self.settings.setValue('vpn/excludedLocations', ', '.join(excluded))
            try:
                self.settings.sync()
            except Exception:
                pass
        return preferred, excluded

    def _load_memory(self):
        with self._lock:
            if self._memory is not None:
                return self._memory
            data = {'version': 1, 'locations': {}, 'servers': {}}
            try:
                raw = json.loads(self.memory_path.read_text(encoding='utf-8'))
                if isinstance(raw, dict):
                    for section in ('locations', 'servers'):
                        source = raw.get(section)
                        if isinstance(source, dict):
                            clean = {}
                            for key, item in list(source.items())[:100]:
                                if isinstance(key, str) and len(key) <= 253 and isinstance(item, dict):
                                    clean[key] = dict(item)
                            data[section] = clean
            except Exception:
                pass
            self._memory = data
            return data

    def _save_memory(self):
        data = self._load_memory()
        try:
            self.memory_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            tmp = self.memory_path.with_suffix('.tmp')
            tmp.write_text(json.dumps(data, indent=2, sort_keys=True), encoding='utf-8')
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
            os.replace(tmp, self.memory_path)
        except OSError:
            pass

    def memory_summary(self):
        data = self._load_memory()
        rows = []
        for name, item in data.get('locations', {}).items():
            if int(item.get('successes', 0) or 0) > 0:
                rows.append((name, int(item.get('successes', 0) or 0),
                             float(item.get('last_success', 0) or 0)))
        rows.sort(key=lambda r: (-r[1], -r[2]))
        return rows

    def allowed_locations(self, discovery, now=None):
        now = self._now() if now is None else float(now)
        preferred = self.preferred()
        excluded = self.excluded()
        preferred_keys = {norm_location(p): i for i, p in enumerate(preferred)}
        names = set()
        gateways_by_location = {}
        meta_by_location = {}
        for gw in (discovery or {}).get('gateways', []):
            loc = gw.get('location', '')
            if not loc:
                continue
            if is_excluded_location(loc, gw.get('country_code', ''), excluded):
                continue
            names.add(loc)
            gateways_by_location.setdefault(loc, []).append(gw)
        for name, meta in ((discovery or {}).get('locations') or {}).items():
            if name in names:
                meta_by_location[name] = meta
        data = self._load_memory()
        rows = []
        for name in names:
            key = norm_location(name)
            meta = meta_by_location.get(name) or {}
            memory = data.get('locations', {}).get(name, {})
            successes = int(memory.get('successes', 0) or 0)
            failures = int(memory.get('failures', 0) or 0)
            cooldown = float(memory.get('cooldown_until', 0) or 0)
            last_speed = float(memory.get('last_speed_bps', 0) or 0)
            cooling = cooldown > now
            score = successes * 10.0 - failures * 4.0 - (1000.0 if cooling else 0.0)
            score += min(last_speed / (1024 * 1024), 20.0) * 0.25
            pref_index = preferred_keys.get(key)
            rows.append({
                'location': name,
                'country_code': meta.get('country_code', '') or gateways_by_location[name][0].get('country_code', ''),
                'preferred': pref_index is not None,
                'preferred_index': pref_index if pref_index is not None else 10 ** 6,
                'reliable': successes > 0 and failures <= successes,
                'successes': successes, 'failures': failures,
                'cooling': cooling, 'score': score,
                'last_success': float(memory.get('last_success', 0) or 0),
                'last_error': str(memory.get('last_error', '') or '')[:120],
                'gateways': gateways_by_location[name],
            })
        rows.sort(key=lambda r: (r['preferred_index'], -r['score'], r['location']))
        return rows

    def choose_location(self, discovery, current='', avoid=(), pinned='', now=None):
        rows = self.allowed_locations(discovery, now=now)
        names = [r['location'] for r in rows]
        by_key = {norm_location(n): n for n in names}
        if pinned:
            match = by_key.get(norm_location(pinned))
            if match:
                return match
        avoid_keys = {norm_location(x) for x in avoid if x}
        current_key = norm_location(current)
        for name in names:
            key = norm_location(name)
            if key in avoid_keys or key == current_key:
                continue
            return name
        return names[0] if names else ''

    def record_success(self, location, host='', ip='', rate_bps=None, now=None):
        if not location:
            return
        now = self._now() if now is None else float(now)
        data = self._load_memory()
        loc = data['locations'].setdefault(location, {})
        loc['successes'] = int(loc.get('successes', 0) or 0) + 1
        loc['consecutive_failures'] = 0
        loc['cooldown_until'] = 0
        loc['last_success'] = now
        loc['last_connected'] = now
        if rate_bps is not None:
            try:
                loc['last_speed_bps'] = float(rate_bps)
            except (TypeError, ValueError):
                pass
        if host:
            srv = data['servers'].setdefault(host, {})
            srv.update({'location': location, 'ip': ip or srv.get('ip', ''),
                        'successes': int(srv.get('successes', 0) or 0) + 1,
                        'last_success': now, 'last_connected': now, 'last_error': ''})
        self._save_memory()

    def record_failure(self, location, host='', error='', cooldown=120.0, now=None):
        now = self._now() if now is None else float(now)
        data = self._load_memory()
        if location:
            loc = data['locations'].setdefault(location, {})
            loc['failures'] = int(loc.get('failures', 0) or 0) + 1
            loc['consecutive_failures'] = int(loc.get('consecutive_failures', 0) or 0) + 1
            loc['last_failure'] = now
            loc['cooldown_until'] = max(float(loc.get('cooldown_until', 0) or 0),
                                        now + max(0.0, float(cooldown)))
            loc['last_error'] = str(error or '')[:120]
        if host:
            srv = data['servers'].setdefault(host, {})
            srv['failures'] = int(srv.get('failures', 0) or 0) + 1
            srv['last_failure'] = now
            srv['last_error'] = str(error or '')[:120]
        self._save_memory()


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

    def _request(self, path, timeout=None, allow_remote_close=False, method='GET', form=None):
        token = self._token_reader()
        body = None
        headers = {'X-Auth-Token': token, 'Accept': 'text/plain'}
        if form is not None:
            body = urllib.parse.urlencode(form).encode('utf-8')
            headers['Content-Type'] = 'application/x-www-form-urlencoded'
        request = urllib.request.Request(
            self.endpoint + path,
            data=body,
            headers=headers,
            method=method,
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

    def current_gateway(self, timeout=None):
        body = self._request('/vpn/gw/get', timeout=timeout).strip()
        if not body:
            return ''
        host = body.splitlines()[0].strip().lower()
        if len(host) > 253 or any(c.isspace() for c in host) or any(c in host for c in '/\\'):
            raise RiseupApiError('RiseupVPN returned an invalid gateway name.')
        return host

    def location_list(self, timeout=None):
        body = self._request('/vpn/gw/list', timeout=timeout)
        try:
            data = json.loads(body)
        except Exception:
            raise RiseupApiError('RiseupVPN returned an invalid location list.')
        if not isinstance(data, dict):
            raise RiseupApiError('RiseupVPN returned an invalid location list.')
        out = {}
        for key, value in list(data.items())[:MAX_LOCATION_LABELS * 4]:
            if isinstance(key, str) and LOCATION_LABEL_RE.fullmatch(key.strip()):
                try:
                    out[key.strip()] = float(value)
                except (TypeError, ValueError):
                    pass
        return out

    def set_location(self, label, timeout=None):
        if not isinstance(label, str) or not LOCATION_LABEL_RE.fullmatch(label.strip()):
            raise ValueError('Invalid RiseupVPN location label.')
        # The official web API reads the location from the form field named
        # 'transport' and then reconnects the VPN with that manual location.
        return self._request('/vpn/gw/set', timeout=timeout or 15.0,
                             method='POST', form={'transport': label.strip()})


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
                 session_timeout=43200, gateway_fetcher=None, gateway_profile=None,
                 server_memory_path=None, auto_recover_poor=True,
                 poor_dwell=None, poor_grace=None, switch_cooldown=None,
                 switch_window=None, max_switches=None, gateway_timeout=20.0,
                 connect_retry_delay=2.5, connect_restart_after=10.0):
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
        self.gateway_timeout = float(gateway_timeout)
        self.connect_retry_delay = max(0.05, float(connect_retry_delay))
        self.connect_restart_after = max(self.connect_retry_delay,
                                         float(connect_restart_after))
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
        self.profile = gateway_profile or GatewayProfile(
            settings, memory_path=server_memory_path)
        self.gateway_fetcher = gateway_fetcher or discover_riseup_gateways
        self._discovery = None
        self._discovery_at = 0.0
        self._location = ''
        self._gateway_host = ''
        self._gateway_ip = ''
        self._requested_location = ''
        self._connected_at = 0.0
        self._switch_lock = threading.RLock()
        self._switch_inflight = False
        self._switch_last = -1e18
        self._switch_history = []
        self._health = {}
        self._poor_since = 0.0
        self._auto_recover_poor = bool(auto_recover_poor)
        self.poor_dwell = float(DEFAULT_AUTO_SWITCH_DWELL if poor_dwell is None else poor_dwell)
        self.poor_grace = float(DEFAULT_POOR_GRACE if poor_grace is None else poor_grace)
        self.switch_cooldown = float(DEFAULT_SWITCH_COOLDOWN if switch_cooldown is None else switch_cooldown)
        self.switch_window = float(DEFAULT_SWITCH_WINDOW if switch_window is None else switch_window)
        self.max_switches = int(DEFAULT_MAX_SWITCHES if max_switches is None else max_switches)
        self._pinned_location = ''
        try:
            self._pinned_location = str(settings.value('vpn/pinnedLocation', '') or '')
        except Exception:
            self._pinned_location = ''

    def detect(self, force=False):
        now = self.clock()
        if not force and self._detect_cache is not None and now - self._detect_time < 3.0:
            return self._detect_cache
        if self._detect_fn is not None:
            info = dict(self._detect_fn(self.platform))
        else:
            info = detect_riseup_app(self.platform)
        info['isolated'] = True
        info['isolated_helper_outdated'] = self.helper_outdated()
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

    @staticmethod
    def _file_sha256(path):
        digest = hashlib.sha256()
        with open(path, 'rb') as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b''):
                digest.update(chunk)
        return digest.hexdigest()

    def helper_outdated(self):
        """True when an installed helper/worker differs from this packaged build."""
        here = Path(__file__).resolve().parent / 'vpn'
        for installed, packaged_name in (
                (self.helper_path, 'aevora-riseup-helper.py'),
                (self.worker_script, 'aevora-vpn-worker.py')):
            packaged = here / packaged_name
            if not packaged.is_file() or not os.path.isfile(installed):
                continue
            try:
                if self._file_sha256(installed) != self._file_sha256(packaged):
                    return True
            except OSError:
                return False
        return False

    def helper_installed(self):
        return (os.path.isfile(self.helper_path) and os.access(self.helper_path, os.X_OK)
                and self.worker_runtime_installed() and not self.helper_outdated())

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
            'location': self._location,
            'server': self._gateway_host,
            'gateway_host': self._gateway_host,
            'gateway_ip': self._gateway_ip,
            'requested_location': self._requested_location,
            'pinned_location': self._pinned_location,
            'preferred_locations': list(self.profile.preferred()),
            'excluded_locations': list(self.profile.excluded()),
            'allowed_locations': [row['location'] for row in
                                  self.profile.allowed_locations(self._discovery)]
                                 if self._discovery else [],
            'switching': bool(self._switch_inflight),
            'reliable_servers': self.profile.memory_summary(),
            'status': dict(self._last_status),
        }

    def refresh_gateways(self, force=False):
        """Discover current RiseupVPN gateways; cache briefly."""
        now = self.clock()
        if not force and self._discovery is not None and now - self._discovery_at < 300.0:
            return self._discovery
        try:
            data = self.gateway_fetcher()
            if not isinstance(data, dict) or not data.get('gateways'):
                raise RiseupApiError('Gateway discovery returned no gateways.')
            self._discovery = data
            self._discovery_at = now
        except Exception:
            if self._discovery is None:
                raise
        return self._discovery

    def allowed_locations(self, discovery=None):
        try:
            data = discovery or self.refresh_gateways()
        except Exception:
            return []
        return self.profile.allowed_locations(data)

    def allowed_location_names(self, discovery=None):
        return [row['location'] for row in self.allowed_locations(discovery)]

    def location_for_gateway(self, host='', ip='', discovery=None):
        data = discovery or self._discovery or {}
        host = (host or '').strip().lower()
        ip = (ip or '').strip()
        for gw in data.get('gateways') or []:
            if (host and gw.get('host', '').lower() == host) or (ip and gw.get('ip') == ip):
                return gw
        return None

    def _set_pinned_location(self, label):
        label = (label or '').strip()
        self._pinned_location = label
        try:
            if self.settings is not None:
                if label:
                    self.settings.setValue('vpn/pinnedLocation', label)
                else:
                    self.settings.remove('vpn/pinnedLocation')
                self.settings.sync()
        except Exception:
            pass

    def set_location_profile(self, preferred, excluded):
        preferred, excluded = self.profile.set_profile(preferred, excluded)
        rows = self.allowed_location_names(self._discovery) if self._discovery else []
        if self._pinned_location and norm_location(self._pinned_location) not in {
                norm_location(x) for x in rows}:
            self._set_pinned_location('')
        if (self._location and is_excluded_location(
                self._location, '', excluded) and self._active):
            self._schedule_switch(reason='excluded location configured')
        return preferred, excluded

    def request_switch(self, location=None):
        """Manual server switch or preferred-location selection from the UI."""
        if not location:
            return False
        try:
            discovery = self.refresh_gateways(force=True)
        except Exception as exc:
            self._message = str(exc)[:200]
            return False
        rows = self.profile.allowed_locations(discovery)
        by_key = {norm_location(r['location']): r['location'] for r in rows}
        target = by_key.get(norm_location(location))
        if not target or is_excluded_location(target, '', self.profile.excluded()):
            self._message = ('Location "%s" is excluded or not available from RiseupVPN. '
                             'Choose an allowed location.' % str(location)[:60])
            return False
        self._requested_location = target
        self._set_pinned_location(target)
        if not self._active or self._user_stopped:
            self._message = ('Preferred server saved: %s. It will be used when protection starts.' % target)
            return True
        if self._switch_inflight:
            return True
        self._schedule_switch(target, reason='manual')
        return True

    def _schedule_switch(self, target=None, reason='manual'):
        if not self._active or self._user_stopped:
            return False
        with self._switch_lock:
            if self._switch_inflight:
                return False
            self._switch_inflight = True
        def worker():
            try:
                self._switch_loop(target, reason)
            except Exception as exc:
                with self._lock:
                    self._recover_error = str(exc)[:160]
                self._state = 'RECONNECTING'
                self._message = ('VPN server switch failed: %s. Torrents stay paused while protection is restored.'
                                 % str(exc)[:140])
                self._schedule_recovery()
            finally:
                with self._switch_lock:
                    self._switch_inflight = False
        threading.Thread(target=worker, daemon=True,
                         name='aevora-riseup-switch').start()
        return True

    def _attempt_timeout(self):
        try:
            return max(0.2, min(float(self.gateway_timeout), float(self.connect_timeout)))
        except (TypeError, ValueError):
            return 20.0

    def _connection_candidates(self, discovery, target='', current=''):
        """Return every permitted location in preference order (excluded never included)."""
        rows = self.profile.allowed_locations(discovery)
        names = [row['location'] for row in rows]
        by_key = {norm_location(name): name for name in names}
        ordered = []

        def add(name):
            match = by_key.get(norm_location(name or ''))
            if match and match not in ordered:
                ordered.append(match)

        if target:
            add(target)
        for name in names:
            add(name)
        current_key = norm_location(current or '')
        if current and current_key != norm_location(target or ''):
            match = by_key.get(current_key)
            if match and match in ordered:
                ordered.remove(match)
                ordered.append(match)
        return ordered

    def _connect_target(self, client, target, timeout, pump=None, allow_inactive=False):
        """Connect to one permitted location inside the isolated namespace.

        RiseupVPN's /vpn/gw/set endpoint restarts the VPN itself: SwitchOff()
        launches stopVPN(), which sleeps before stopping OpenVPN, while
        SwitchOn() launches startVPN() only 500 ms later.  That overlap can
        kill a newly started tunnel.  Wait for the request to settle; if it
        does not connect, stop completely and issue one explicit clean start
        with the saved manual location.  This mirrors the reliable rollback
        start sequence while keeping smart location selection.
        """
        timeout = max(0.2, float(timeout))
        deadline = self.clock() + timeout

        def stopped():
            if self._user_stopped:
                return True
            if not allow_inactive and not self._active:
                return True
            return False

        try:
            initial = client.status()
        except Exception:
            initial = ''
        if initial in ('on', 'starting', 'stopping'):
            try:
                client.stop()
            except Exception:
                pass
            until = min(deadline, self.clock() + min(3.0, timeout / 3.0))
            while self.clock() < until and not stopped():
                self._pump(pump)
                try:
                    st = client.status()
                except Exception:
                    st = ''
                if st in ('off', 'failed'):
                    break
                self.sleep(0.15)
        if stopped():
            return False, 'stopped', '', '', ''
        try:
            client.set_location(target, timeout=min(self.client_timeout + 10.0, 20.0))
        except Exception as exc:
            return False, 'location request failed: ' + str(exc)[:100], '', '', ''

        requested_at = self.clock()
        clean_restart = False
        last_start = requested_at
        state = ''
        tunnel = ''
        tunnel_ip = ''
        retry_delay = max(0.05, float(self.connect_retry_delay))
        restart_after = max(retry_delay, float(self.connect_restart_after))

        def clean_restart_now():
            try:
                client.stop()
            except Exception:
                pass
            until = min(deadline, self.clock() + min(4.0, max(0.3, timeout / 4.0)))
            while self.clock() < until and not stopped():
                self._pump(pump)
                try:
                    st = client.status()
                except Exception:
                    st = ''
                if st in ('off', 'failed'):
                    break
                self.sleep(0.12)
            if stopped():
                return False
            try:
                client.start()
            except Exception:
                pass
            return True

        while self.clock() < deadline and not stopped():
            self._pump(pump)
            if self._process is not None and self._process.poll() is not None:
                return (False, 'the isolated RiseupVPN helper stopped unexpectedly',
                        state, tunnel, tunnel_ip)
            try:
                state = client.status()
            except Exception:
                state = ''
            if state == 'on':
                hs = self._control({'cmd': 'status'}, timeout=1.5) or {}
                info = hs.get('state') or {}
                tunnel = str(info.get('tunnel') or '')
                tunnel_ip = str(info.get('tunnel_ip') or '')
                if tunnel and tunnel_ip:
                    return True, '', state, tunnel, tunnel_ip
            elapsed = self.clock() - requested_at
            if not clean_restart:
                if elapsed >= retry_delay and state in ('off', 'failed'):
                    if not clean_restart_now():
                        break
                    clean_restart = True
                    last_start = self.clock()
                elif elapsed >= restart_after:
                    if not clean_restart_now():
                        break
                    clean_restart = True
                    last_start = self.clock()
            elif state in ('off', 'failed') and self.clock() - last_start >= retry_delay:
                try:
                    client.start()
                except Exception:
                    pass
                last_start = self.clock()
            self.sleep(0.25)
        if state == 'on':
            return (False, 'RiseupVPN reports connected, but the isolated tunnel or torrent worker '
                           'could not be verified: no active isolated VPN tunnel',
                    state, tunnel, tunnel_ip)
        return (False, 'RiseupVPN did not connect inside the isolated namespace in time',
                state, tunnel, tunnel_ip)

    def _switch_loop(self, target, reason):
        """Switch server inside the isolated namespace, trying every allowed location."""
        discovery = self.refresh_gateways(force=True)
        rows = self.profile.allowed_locations(discovery)
        if not rows:
            self._fail_closed_no_locations()
            return False
        current = self._location
        self._state = 'SWITCHING'
        preferred = target or self.profile.choose_location(
            discovery, current=current, avoid=(), pinned='', now=self.profile._now())
        self._message = ('Switching VPN server to %s… Torrents paused; partial files are kept.'
                         % (preferred or 'another allowed location'))
        ordered = self._connection_candidates(discovery, target=preferred, current=current)
        attempts = []
        last_error = ''
        for candidate in ordered:
            if not candidate or candidate in attempts:
                continue
            attempts.append(candidate)
            ok, error = self._switch_once(candidate, reasoning=reason)
            if ok:
                return True
            last_error = error
            self.profile.record_failure(candidate, error=error,
                                        cooldown=self.switch_cooldown)
            if not self._active or self._user_stopped:
                return False
        if not self._active or self._user_stopped:
            return False
        # Fail closed: keep the namespace and kill switch, but never report PROTECTED.
        self._state = 'ERROR'
        self._message = ('Could not switch to an allowed RiseupVPN server (%s). Torrents stopped; partial files remain. '
                         'Tried permitted locations: %s. VPN protection stays inside the isolated kill-switched namespace.'
                         % (last_error[:120], ', '.join(attempts)))
        return False

    def _switch_once(self, target, reasoning='manual'):
        discovery = self.refresh_gateways(force=True)
        rows = self.profile.allowed_locations(discovery)
        allowed_keys = {norm_location(r['location']) for r in rows}
        if norm_location(target) not in allowed_keys or is_excluded_location(
                target, '', self.profile.excluded()):
            return False, '%s is excluded or unavailable' % target
        try:
            client = self._client_for()
        except Exception as exc:
            return False, 'control API unavailable: ' + str(exc)[:100]
        ok, error, state, tunnel, tunnel_ip = self._connect_target(
            client, target, self._attempt_timeout(), allow_inactive=False)
        if not ok:
            return False, error
        if not tunnel or not tunnel_ip:
            return False, 'no active isolated tunnel after switch'
        actual_host = self._read_actual_gateway(
            client, deadline=self.clock() + max(1.0, min(6.0, self._attempt_timeout())))
        gw = self.location_for_gateway(actual_host, discovery=discovery)
        if gw is None:
            try:
                discovery = self.refresh_gateways(force=True)
                gw = self.location_for_gateway(actual_host, discovery=discovery)
            except Exception:
                gw = None
        if not actual_host or gw is None:
            try:
                client.stop()
            except Exception:
                pass
            return False, 'connected gateway could not be verified (%s)' % (actual_host or 'unknown')[:80]
        actual_location = gw.get('location', '')
        if is_excluded_location(actual_location, gw.get('country_code', ''), self.profile.excluded()):
            # Never keep a connection to an excluded location.
            try:
                client.stop()
            except Exception:
                pass
            return False, 'connected to excluded location ' + actual_location
        with self._lock:
            self._tunnel = tunnel
            self._tunnel_ip = tunnel_ip
        worker = self._start_worker(timeout=20.0)
        if not worker.get('ok'):
            return False, worker.get('error') or 'torrent worker did not rebind after switch'
        now = self.clock()
        with self._lock:
            self._location = actual_location
            self._gateway_host = actual_host
            self._gateway_ip = str(gw.get('ip') or '')
            self._requested_location = target
            self._connected_at = now
            self._poor_since = 0.0
            self._switch_last = now
            self._switch_history.append((now, actual_location))
            self._active = True
            self._owned = True
            self._state = 'PROTECTED'
            self._message = self._protected_message(actual_location, actual_host, gw.get('ip', ''))
            self._last_status = {'state': 'on', 'api_port': self._api_port,
                                 'relay_port': self._relay_port, 'namespace': 'aevora-riseup',
                                 'gateway': actual_host, 'location': actual_location}
        self.profile.record_success(actual_location, actual_host, gw.get('ip', ''))
        return True, ''

    def _fail_closed_no_locations(self):
        self._state = 'ERROR'
        self._message = ('All RiseupVPN gateways are excluded by your VPN location profile. '
                         'Torrents stopped; excluded or unprotected networking is never used.')

    def _protected_message(self, location, host, ip=''):
        server = location or 'Unknown location'
        if host:
            server += ' (' + host + (', ' + ip if ip else '') + ')'
        return ('RiseupVPN connected in an isolated namespace • kill switch active inside the '
                'namespace • server ' + server + ' • VPN route via ' + self._tunnel +
                ' (' + self._tunnel_ip + ') • host route and firewall are unchanged')

    def _read_actual_gateway(self, client, deadline=None):
        deadline = deadline if deadline is not None else self.clock() + 4.0
        last = ''
        while self.clock() < deadline and not self._user_stopped:
            try:
                last = client.current_gateway()
                if last:
                    return last
            except Exception:
                last = ''
            self.sleep(0.2)
        return last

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
        self._location = ''
        self._gateway_host = ''
        self._gateway_ip = ''
        self._connected_at = 0.0
        self._poor_since = 0.0
        self._health = {}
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
            if self.helper_outdated():
                message = ('The installed isolated RiseupVPN helper is outdated. Open Downloads → VPN '
                           'protection and choose "Upgrade Riseup helper…" (administrator approval is '
                           'needed). Aevora does not fall back to host-wide VPN protection. Torrents '
                           'were not started.')
            else:
                message = ('The isolated RiseupVPN helper is not installed. Open Downloads → VPN '
                           'protection and choose "Install Riseup helper…" (administrator approval is '
                           'needed once). Aevora does not fall back to host-wide VPN protection. '
                           'Torrents were not started.')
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

        try:
            discovery = self.refresh_gateways(force=True)
        except Exception as exc:
            self._fail_inactive()
            raise RiseupAppError('Could not discover RiseupVPN gateways: %s. Torrents were not started.'
                                 % str(exc)[:180])
        rows = self.profile.allowed_locations(discovery)
        if not rows:
            self._fail_inactive()
            self._fail_closed_no_locations()
            raise RiseupAppError(self._message)
        candidates = self._connection_candidates(
            discovery, target=self._pinned_location or self._requested_location)
        if not candidates:
            self._fail_inactive()
            self._fail_closed_no_locations()
            raise RiseupAppError(self._message)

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
        for excluded_label in self.profile.excluded():
            args.extend(['--exclude-location', excluded_label])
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
        connected = False
        actual_host = ''
        actual_location = ''
        gw = None
        chosen_target = candidates[0]
        tunnel = ''
        tunnel_ip = ''
        last_error = ''
        checked = []
        for index, target in enumerate(candidates):
            if self._user_stopped:
                break
            checked.append(target)
            self._state = 'CONNECTING'
            self._message = ('Connecting RiseupVPN in the isolated namespace: trying %s (%d/%d)…'
                             % (target, index + 1, len(candidates)))
            ok, error, state, tunnel, tunnel_ip = self._connect_target(
                self._client_for(), target, self._attempt_timeout(), pump=pump,
                allow_inactive=True)
            if not ok:
                last_error = error
                self.profile.record_failure(target, error=error)
                if 'helper stopped unexpectedly' in error:
                    break
                continue
            host = self._read_actual_gateway(
                self._client_for(),
                deadline=self.clock() + max(1.0, min(6.0, self._attempt_timeout())))
            gw = self.location_for_gateway(host, discovery=discovery)
            if gw is None:
                try:
                    discovery = self.refresh_gateways(force=True)
                    gw = self.location_for_gateway(host, discovery=discovery)
                except Exception:
                    gw = None
            if not host or gw is None:
                last_error = ('RiseupVPN connected, but its gateway could not be verified against '
                              'the current gateway list (%s)' % (host or 'unknown')[:80])
                self.profile.record_failure(target, host, 'unverified gateway')
                try:
                    self._client_for().stop()
                except Exception:
                    pass
                continue
            actual_location = gw.get('location', '')
            if is_excluded_location(actual_location, gw.get('country_code', ''),
                                    self.profile.excluded()):
                try:
                    self._client_for().stop()
                except Exception:
                    pass
                self.profile.record_failure(actual_location, host, 'excluded gateway')
                last_error = ('RiseupVPN connected to excluded location %s. Aevora stopped it '
                              'and did not start torrents.' % actual_location)
                continue
            actual_host = host
            chosen_target = target
            connected = True
            break
        if not connected or not tunnel or not tunnel_ip:
            self._cleanup_failed()
            if last_error and 'tunnel or torrent worker could not be verified' in last_error:
                raise RiseupAppError(last_error + '. Torrents were not started.')
            if last_error and 'excluded location' in last_error:
                raise RiseupAppError(last_error)
            if last_error and 'gateway could not be verified' in last_error:
                raise RiseupAppError(last_error + '. Torrents were not started to avoid using an excluded server.')
            raise RiseupAppError(
                'RiseupVPN did not connect inside the isolated namespace after trying permitted '
                'locations: %s. Tried: %s. Torrents were not started.'
                % ((last_error or 'connection timed out')[:180], ', '.join(checked)))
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
        self._tunnel = str(info2.get('tunnel') or tunnel or 'tun0')
        self._tunnel_ip = str(info2.get('tunnel_ip') or tunnel_ip or self._tunnel_ip)
        self._location = actual_location
        self._gateway_host = actual_host
        self._gateway_ip = str(gw.get('ip') or '')
        self._requested_location = chosen_target
        self._connected_at = self.clock()
        self._active = True
        self._owned = True
        self._launched = True
        self._state = 'PROTECTED'
        self._message = self._protected_message(actual_location, actual_host, gw.get('ip', ''))
        self._last_status = {'state': 'on', 'api_port': self._api_port,
                             'relay_port': self._relay_port, 'namespace': 'aevora-riseup',
                             'gateway': actual_host, 'location': actual_location}
        self._recover_delay = 5.0
        self._recover_error = ''
        self._poor_since = 0.0
        # Cooldown applies between switches, not to the initial connection.
        self._switch_last = -1e18
        self._switch_history = []
        self.profile.record_success(actual_location, actual_host, gw.get('ip', ''))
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
        relaunched = False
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
            relaunched = True
        try:
            discovery = self.refresh_gateways(force=True)
            rows = self.profile.allowed_locations(discovery)
        except Exception as exc:
            return False, 'gateway list unavailable: ' + str(exc)[:100]
        if not rows:
            self._fail_closed_no_locations()
            return False, self._message
        requested = self._requested_location or self._location
        candidates = self._connection_candidates(discovery, target=requested,
                                                 current=self._location)
        if not candidates:
            self._fail_closed_no_locations()
            return False, self._message
        client = self._client_for()
        last_error = ''
        checked = []
        for index, target in enumerate(candidates):
            if not self._active or self._user_stopped:
                return False, 'stopped'
            checked.append(target)
            self._state = 'RECONNECTING'
            self._message = ('Reconnecting RiseupVPN inside the isolated namespace: trying %s (%d/%d)… '
                             'Torrents paused; partial files kept.'
                             % (target, index + 1, len(candidates)))
            ok, error, state, tunnel, tunnel_ip = self._connect_target(
                client, target, self._attempt_timeout(), allow_inactive=False)
            if not ok:
                last_error = error
                self.profile.record_failure(target, error=error, cooldown=self.switch_cooldown)
                if 'helper stopped unexpectedly' in error:
                    break
                continue
            host = self._read_actual_gateway(
                client, deadline=self.clock() + max(1.0, min(4.0, self._attempt_timeout())))
            gw = self.location_for_gateway(host, discovery=discovery)
            if gw is None:
                try:
                    discovery = self.refresh_gateways(force=True)
                    gw = self.location_for_gateway(host, discovery=discovery)
                except Exception:
                    gw = None
            if not host or gw is None:
                last_error = ('connected gateway could not be verified (%s)'
                              % (host or 'unknown')[:80])
                self.profile.record_failure(target, host, 'unverified gateway',
                                            cooldown=self.switch_cooldown)
                try:
                    client.stop()
                except Exception:
                    pass
                continue
            location = gw.get('location', '')
            if is_excluded_location(location, gw.get('country_code', ''), self.profile.excluded()):
                try:
                    client.stop()
                except Exception:
                    pass
                self.profile.record_failure(location, host, 'excluded gateway',
                                            cooldown=self.switch_cooldown)
                last_error = 'connected to excluded location ' + location
                continue
            res = self._start_worker(timeout=15.0)
            if not res.get('ok'):
                last_error = res.get('error') or 'worker did not bind'
                try:
                    client.stop()
                except Exception:
                    pass
                continue
            now = self.clock()
            with self._lock:
                self._tunnel = tunnel or self._tunnel or 'tun0'
                self._tunnel_ip = tunnel_ip or self._tunnel_ip
                self._location = location
                self._gateway_host = host
                self._gateway_ip = str(gw.get('ip') or '')
                self._requested_location = target or location
                self._connected_at = now
                self._poor_since = 0.0
                self._state = 'PROTECTED'
                self._message = self._protected_message(location, host, gw.get('ip', ''))
                self._last_status = {'state': 'on', 'api_port': self._api_port,
                                     'relay_port': self._relay_port,
                                     'namespace': 'aevora-riseup',
                                     'gateway': host, 'location': location}
            self.profile.record_success(location, host, gw.get('ip', ''))
            self._recover_delay = 5.0
            self._recover_error = ''
            return True, ''
        if not self._active or self._user_stopped:
            return False, 'stopped'
        return False, ('RiseupVPN did not reconnect in time (tried %s): %s'
                       % (', '.join(checked), (last_error or 'connection timed out')[:120]))

    def report_health(self, health=None):
        """Torrent health report; may trigger automatic poor-server recovery."""
        if not isinstance(health, dict):
            return False
        self._health = dict(health)
        if not self._active or self._user_stopped or self._state != 'PROTECTED':
            return False
        if not self._auto_recover_poor or self._switch_inflight or self._recover_inflight:
            return False
        now = self.clock()
        try:
            active = int(health.get('active_torrents', health.get('active', 0)) or 0)
            rate = float(health.get('rate_bps', health.get('rate', 0)) or 0)
            seeds = int(health.get('seeds', 0) or 0)
            peers = int(health.get('peers', 0) or 0)
        except (TypeError, ValueError):
            return False
        if active <= 0:
            self._poor_since = 0.0
            return False
        poor = (rate < DEFAULT_POOR_RATE and
                (seeds <= DEFAULT_POOR_SEEDS or peers <= DEFAULT_POOR_PEERS))
        if not poor and rate <= 0 and seeds <= 0 and peers <= 0:
            poor = True
        if not poor:
            self._poor_since = 0.0
            return False
        if now - self._connected_at < self.poor_dwell:
            return False
        if self._poor_since <= 0:
            self._poor_since = now
            return False
        if now - self._poor_since < self.poor_grace:
            return False
        history = [entry for entry in self._switch_history
                   if now - entry[0] <= self.switch_window]
        self._switch_history = history
        if now - self._switch_last < self.switch_cooldown:
            return False
        if len(history) >= self.max_switches:
            return False
        try:
            discovery = self.refresh_gateways(force=True)
        except Exception:
            return False
        target = self.profile.choose_location(discovery, current=self._location, avoid=(),
                                              pinned='', now=self.profile._now())
        if not target or norm_location(target) == norm_location(self._location):
            self._poor_since = now
            return False
        self.profile.record_failure(self._location, self._gateway_host, 'poor torrent speed',
                                    cooldown=self.switch_cooldown)
        self._state = 'SWITCHING'
        self._message = ('Slow torrent server %s (%.0f KiB/s, %d seeds, %d peers). Switching to %s; '
                         'torrents paused and partial files kept.'
                         % (self._location or 'unknown', rate / 1024.0, seeds, peers, target))
        self._schedule_switch(target, reason='poor-server health')
        return True

    def poll_status(self):
        if not self._active:
            return self._status_dict()
        if self._switch_inflight:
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
            try:
                host = self._client_for().current_gateway()
            except Exception as exc:
                return self._lost('Could not verify the connected RiseupVPN server (%s). Torrents paused while protection cannot be verified.' % str(exc)[:100])
            if not host:
                return self._lost('RiseupVPN did not report its connected gateway. Torrents paused while protection cannot be verified.')
            gw = self.location_for_gateway(host, discovery=self._discovery)
            if gw is None:
                try:
                    discovery = self.refresh_gateways(force=True)
                    gw = self.location_for_gateway(host, discovery=discovery)
                except Exception:
                    gw = None
            if gw is None:
                return self._lost('The connected RiseupVPN gateway %s is not in the current gateway list. Torrents paused while protection cannot be verified.' % host[:100])
            location = gw.get('location', '')
            if is_excluded_location(location, gw.get('country_code', ''), self.profile.excluded()):
                try:
                    self._client_for().stop()
                except Exception:
                    pass
                self.profile.record_failure(location, host, 'excluded gateway detected',
                                            cooldown=self.switch_cooldown)
                self._state = 'RECONNECTING'
                self._message = ('RiseupVPN reported excluded location %s (%s). Aevora stopped it and is switching '
                                 'to an allowed server; torrents stay paused and partial files are kept.'
                                 % (location, host))
                self._schedule_switch(None, reason='excluded gateway detected')
                return self._status_dict()
            changed = host != self._gateway_host or location != self._location
            self._state = 'PROTECTED'
            self._tunnel = tunnel
            self._tunnel_ip = tunnel_ip
            self._location = location
            self._gateway_host = host
            self._gateway_ip = str(gw.get('ip') or '')
            if changed:
                self._connected_at = self.clock()
                self._poor_since = 0.0
                self.profile.record_success(location, host, gw.get('ip', ''))
            self._message = self._protected_message(location, host, gw.get('ip', ''))
            self._last_status = {'state': status, 'api_port': self._api_port,
                                 'relay_port': self._relay_port, 'namespace': 'aevora-riseup',
                                 'gateway': host, 'location': location}
            self._recover_delay = 5.0
            self._recover_error = ''
            self._maybe_auto_switch()
            return self._status_dict()
        if status in ('starting', 'stopping'):
            return self._lost('RiseupVPN is reconnecting in the isolated namespace. Torrents paused; they resume only after the tunnel and worker are verified.')
        return self._lost('RiseupVPN disconnected inside the isolated namespace. Torrents paused; they resume only after protection is restored.')

    def _maybe_auto_switch(self):
        if not self._health or self._state != 'PROTECTED':
            return False
        return self.report_health(self._health)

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
