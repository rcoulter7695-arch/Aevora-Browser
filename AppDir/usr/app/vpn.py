# Copyright © 2026 Randall Coulter — GPL-3.0
"""Torrent VPN protection: config validation, Proton plan checks, helper
control, isolated torrent worker client and the Downloads VPN panel.

Protection is fail-closed.  When Protected mode is selected, torrents never
start unless the helper reports PROTECTED (recent WireGuard handshake plus
worker running inside the kill-switched network namespace).  If protection
is lost, torrents are paused and the kill switch in that namespace blocks
all traffic except WireGuard UDP to the one validated endpoint.  Normal
unprotected torrents are available only after an explicit opt-in.
"""
import base64, ipaddress, json, os, re, secrets, shutil, socket, subprocess, sys, tempfile, time
from pathlib import Path
from types import SimpleNamespace
from PyQt6.QtCore import QObject, QPoint, QRect, QSettings, QSize, QTimer, Qt, pyqtSignal
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QGridLayout, QGroupBox,
    QHBoxLayout, QLabel, QLayout, QLineEdit, QMessageBox, QPushButton, QSizePolicy, QSpinBox,
    QVBoxLayout, QWidget)
from privado_app import (PrivadoAppController, PrivadoAppError, detect_privado_app,
    official_download_url, PRIVADO_DOWNLOAD_URLS, PRIVADO_REQUIRED_TOOLS)
from riseup_app import (RiseupAppController, RiseupIsolatedController, RiseupAppError,
    detect_riseup_app, official_download_url as riseup_download_url, RISEUP_DOWNLOAD_URLS,
    RISEUP_ISOLATED_HELPER, WORKER_RUNTIME_DIR, WORKER_PYTHON_INSTALLED, WORKER_APP_DIR)

MAX_CONFIG = 65536
HELPER_INSTALLED = '/usr/local/libexec/aevora-vpn-helper'
WORKER_INSTALLED = '/usr/local/libexec/aevora-vpn-worker.py'
WORKER_RUNTIME_INSTALLED = WORKER_RUNTIME_DIR
HELPER_RULES_MESSAGE = (
    'Aevora will ask for administrator authorization to start the installed VPN helper.\n\n'
    'While torrent protection is active, the helper will:\n'
    '• create a separate network namespace "aevora-torrents" and veth pair\n'
    '• create WireGuard interface aevwg0 only inside that namespace\n'
    '• add nftables rules that allow only encrypted WireGuard UDP to the one\n'
    '  imported endpoint, and block all other traffic from the namespace\n'
    '• disable IPv6 inside the namespace\n'
    '• temporarily enable IPv4 forwarding if it is off (restored on stop)\n'
    '• run the torrent worker as your normal user inside that namespace\n\n'
    'Your browser and the existing Proton VPN app are not routed through or changed by this helper. '
    'Nothing happens without your approval.')

PROTON_FREE_MESSAGE = (
    'Proton VPN Free does not allow P2P/torrent traffic. Aevora does not bypass '
    'subscription restrictions, so torrent protection is blocked for Proton Free. '
    'Upgrade to a Proton plan that permits P2P and import a WireGuard config for '
    'a P2P server, or use a compatible WireGuard config from another provider.')
PROTON_UNVERIFIED_MESSAGE = (
    'A Proton VPN configuration was detected. Proton Free does not permit P2P, and '
    'Aevora cannot verify your Proton subscription without your account credentials. '
    'Torrent protection stays blocked until you tick "My Proton plan permits P2P '
    '(Plus/Unlimited)" for a paid plan. Other providers\' WireGuard configs are not affected.')
KNOWN_PROVIDERS = [
    ('proton', 'Proton VPN', ('protonvpn.net', 'protonvpn.com', 'proton.me'),
     'Proton VPN Free does not permit P2P. Paid P2P plans can use an official WireGuard config.'),
    ('hideme', 'hide.me', ('hideservers.net', 'hide.me'),
     'hide.me static WireGuard and OpenVPN configs are officially Premium-only. The Free plan uses the official app\'s dynamic WireGuard; official docs say standard servers support P2P but do not confirm free-plan P2P or provide a free config export path, and independent tests report free P2P blocked.'),
    ('privado', 'PrivadoVPN', ('privadovpn.com', 'privado.live'),
     'PrivadoVPN manual WireGuard/OpenVPN configs are officially Premium-only. Free accounts use the official app; free P2P permission is not confirmed in official documentation.'),
    ('windscribe', 'Windscribe', ('windscribe.com', 'whiskergalaxy.com'),
     'Windscribe officially disables P2P on free servers and offers WireGuard configs only to paid accounts.'),
    ('mullvad', 'Mullvad VPN', ('mullvad.net',), 'Mullvad is a paid provider.'),
    ('ivpn', 'IVPN', ('ivpn.net',), 'IVPN is a paid provider.'),
    ('airvpn', 'AirVPN', ('airvpn.org',), 'AirVPN is a paid provider.'),
]
PROVIDER_NOTES = {key: {'label': label, 'note': note} for key, label, _domains, note in KNOWN_PROVIDERS}
PROVIDER_NOTES['other'] = {'label': 'Compatible WireGuard provider', 'note': 'Aevora validates the WireGuard file without vendor-specific assumptions.'}
HOSTNAME_RE = re.compile(
    r'^(?=.{1,253}$)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)*'
    r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$')
INTERFACE_KEYS = ['PrivateKey', 'Address', 'DNS', 'MTU', 'ListenPort']
PEER_KEYS = ['PublicKey', 'PresharedKey', 'AllowedIPs', 'Endpoint', 'PersistentKeepalive']


class VpnError(RuntimeError):
    pass


class ConfigError(ValueError):
    pass


def _key(value, label):
    if not isinstance(value, str) or len(value) > 64 or not re.fullmatch(r'[A-Za-z0-9+/=]+', value.strip()):
        raise ConfigError('%s is not a valid WireGuard key.' % label)
    try:
        raw = base64.b64decode(value.strip(), validate=True)
    except Exception:
        raise ConfigError('%s is not valid base64.' % label)
    if len(raw) != 32 or not any(raw):
        raise ConfigError('%s must be a 32-byte nonzero key.' % label)
    return value.strip()


def _cidrs(value, label, limit=32):
    parts = [p.strip() for p in value.split(',') if p.strip()]
    if not parts or len(parts) > limit:
        raise ConfigError('%s has too many or no entries.' % label)
    nets = []
    for part in parts:
        if '/' not in part or any(c.isspace() for c in part):
            raise ConfigError('%s must contain CIDR prefixes.' % label)
        try:
            nets.append(ipaddress.ip_network(part, strict=False))
        except ValueError:
            raise ConfigError('%s contains an invalid network.' % label)
    return nets


def looks_like_openvpn(text):
    if not isinstance(text, str):
        return False
    low = text.lower()
    lines = [line.strip().lower() for line in low.splitlines()]
    return (any(line.startswith('remote ') for line in lines)
            and any(line.startswith(('dev tun', 'dev tap')) or line.startswith('proto ') for line in lines))


def identify_provider(host, comments):
    text = (comments or '').lower()
    host_l = (host or '').lower()
    for key, label, domains, _note in KNOWN_PROVIDERS:
        if any(host_l == d or host_l.endswith('.' + d) for d in domains):
            return key
        if any(name in text for name in (key, label.lower(), label.lower().split(' vpn')[0])):
            return key
        if key == 'proton' and 'proton' in text:
            return key
        if key == 'hideme' and ('hide.me' in text or 'hideme' in text):
            return key
        if key == 'privado' and 'privado' in text:
            return key
        if key == 'windscribe' and 'windscribe' in text:
            return key
    return 'other'


def parse_config(text):
    """Desktop-side validation matching the root helper.  Returns a summary."""
    if not isinstance(text, str):
        raise ConfigError('Configuration must be text.')
    if looks_like_openvpn(text):
        raise ConfigError('OpenVPN .ovpn files are not supported by the RC16 VPN helper. '
                          'Use an official WireGuard .conf from a compatible provider. '
                          'OpenVPN support was investigated and deferred; see VPN.md.')
    if len(text.encode('utf-8', 'ignore')) > MAX_CONFIG:
        raise ConfigError('Configuration is too large.')
    if '\x00' in text or '\r' in text.replace('\r\n', '\n'):
        raise ConfigError('Configuration contains invalid characters.')
    sections = {}
    current = None
    peers = 0
    comments = []
    for raw in text.replace('\r\n', '\n').split('\n'):
        line = raw.strip()
        if not line or line.startswith(('#', ';')):
            comments.append(line)
            continue
        if line.startswith('[') and line.endswith(']'):
            name = line[1:-1].strip()
            if name == 'Interface':
                if 'Interface' in sections:
                    raise ConfigError('Duplicate [Interface] section.')
                current = 'Interface'
                sections[current] = {}
            elif name == 'Peer':
                peers += 1
                if peers > 1:
                    raise ConfigError('Only one [Peer] section is supported.')
                current = 'Peer'
                sections['Peer'] = {}
            else:
                raise ConfigError('Unsupported section [%s].' % name[:30])
            continue
        if '=' not in line:
            raise ConfigError('Configuration line is not Key = Value.')
        key, value = line.split('=', 1)
        key, value = key.strip(), value.strip()
        if current is None or not key or not value:
            raise ConfigError('Configuration option is outside a section or empty.')
        allowed = INTERFACE_KEYS if current == 'Interface' else PEER_KEYS
        canonical = {k.lower(): k for k in allowed}.get(key.lower())
        if canonical is None:
            raise ConfigError('Unsupported option %s in [%s]. PreUp/PostUp hooks are not allowed.' % (key[:32], current))
        if canonical in sections[current]:
            raise ConfigError('Duplicate option %s.' % canonical)
        sections[current][canonical] = value
    if 'Interface' not in sections or 'Peer' not in sections:
        raise ConfigError('A WireGuard configuration needs [Interface] and [Peer].')
    i, p = sections['Interface'], sections['Peer']
    if 'PrivateKey' not in i or 'Address' not in i:
        raise ConfigError('Interface needs PrivateKey and Address.')
    _key(i['PrivateKey'], 'PrivateKey')
    addresses = []
    for part in i['Address'].split(','):
        part = part.strip()
        if '/' not in part or any(c.isspace() for c in part):
            raise ConfigError('Address must be an IP address with prefix.')
        try:
            iface = ipaddress.ip_interface(part)
        except ValueError:
            raise ConfigError('Address contains an invalid IP address.')
        if iface.ip.is_loopback or iface.ip.is_multicast or iface.ip.is_unspecified:
            raise ConfigError('Address cannot be loopback, multicast or unspecified.')
        addresses.append(iface)
    if len(addresses) > 8 or not any(a.version == 4 for a in addresses):
        raise ConfigError('Address needs an IPv4 tunnel address (maximum 8 entries).')
    dns = []
    if 'DNS' in i:
        for part in i['DNS'].split(','):
            part = part.strip()
            if not part:
                continue
            try:
                ip = ipaddress.ip_address(part)
            except ValueError:
                raise ConfigError('DNS must contain IP addresses only.')
            if ip.is_unspecified or ip.is_multicast:
                raise ConfigError('DNS contains an unusable address.')
            dns.append(str(ip))
        if len(dns) > 4:
            raise ConfigError('Too many DNS servers.')
    mtu = 1420
    if 'MTU' in i:
        if not re.fullmatch(r'\d{1,5}', i['MTU']) or not 1280 <= int(i['MTU']) <= 1500:
            raise ConfigError('MTU must be between 1280 and 1500.')
        mtu = int(i['MTU'])
    if 'ListenPort' in i:
        if not re.fullmatch(r'\d{1,5}', i['ListenPort']) or not 1 <= int(i['ListenPort']) <= 65535:
            raise ConfigError('ListenPort must be between 1 and 65535.')
    if 'PublicKey' not in p or 'AllowedIPs' not in p or 'Endpoint' not in p:
        raise ConfigError('Peer needs PublicKey, AllowedIPs and Endpoint.')
    _key(p['PublicKey'], 'PublicKey')
    if 'PresharedKey' in p:
        _key(p['PresharedKey'], 'PresharedKey')
    allowed = _cidrs(p['AllowedIPs'], 'AllowedIPs')
    if not any(net.version == 4 and net.prefixlen == 0 for net in allowed):
        raise ConfigError('AllowedIPs must include 0.0.0.0/0 for full IPv4 tunnel protection.')
    endpoint = p['Endpoint']
    if endpoint.startswith('['):
        match = re.fullmatch(r'\[([0-9A-Fa-f:]+)\]:(\d{1,5})', endpoint)
        if not match:
            raise ConfigError('Endpoint has an invalid IPv6 host:port form.')
        host, port_s = match.group(1), match.group(2)
        try:
            host_ip = ipaddress.ip_address(host)
        except ValueError:
            raise ConfigError('Endpoint has an invalid IPv6 address.')
        if host_ip.version != 6:
            raise ConfigError('Endpoint address family mismatch.')
    else:
        if endpoint.count(':') != 1:
            raise ConfigError('Endpoint must be host:port (IPv6 uses [addr]:port).')
        host, port_s = endpoint.rsplit(':', 1)
        try:
            host_ip = ipaddress.ip_address(host)
            if host_ip.version != 4:
                raise ConfigError('Endpoint must be IPv4 or [IPv6]:port.')
        except ValueError:
            host_ip = None
            if not HOSTNAME_RE.fullmatch(host):
                raise ConfigError('Endpoint hostname is invalid.')
    if not re.fullmatch(r'\d{1,5}', port_s) or not 1 <= int(port_s) <= 65535:
        raise ConfigError('Endpoint port must be between 1 and 65535.')
    keepalive = 25
    if 'PersistentKeepalive' in p:
        if not re.fullmatch(r'\d{1,5}', p['PersistentKeepalive']) or not 0 <= int(p['PersistentKeepalive']) <= 65535:
            raise ConfigError('PersistentKeepalive must be 0-65535.')
        keepalive = int(p['PersistentKeepalive'])
    hint_text = ' '.join(comments).lower()
    host_l = host.lower()
    provider = identify_provider(host, ' '.join(comments))
    proton = provider == 'proton'
    free_hint = proton and (bool(re.search(r'\bfree\b', hint_text)) or 'free' in host_l)
    endpoint_display = str(host_ip) if host_ip is not None else host
    pinfo = PROVIDER_NOTES.get(provider, PROVIDER_NOTES['other'])
    return {
        'provider_hint': 'proton' if proton else 'other',
        'provider': provider,
        'provider_label': pinfo['label'],
        'provider_note': pinfo['note'],
        'proton_free_hint': free_hint,
        'tunnel_ipv4': next(str(a.ip) for a in addresses if a.version == 4),
        'dns': dns or ['1.1.1.1'],
        'mtu': mtu,
        'allowed_ips': [str(n) for n in allowed],
        'endpoint': endpoint_display,
        'endpoint_port': int(port_s),
        'keepalive': keepalive,
    }


def detect_proton_environment():
    found = [name for name in ('protonvpn-app', 'protonvpn', 'protonvpn-cli') if shutil.which(name)]
    return {'installed': bool(found), 'binaries': found}


def proton_plan_state(summary, confirmed=False):
    """Return (state, allowed, message).  Proton Free is always blocked."""
    if summary.get('provider_hint') != 'proton':
        return 'not-proton', True, 'Compatible third-party WireGuard provider.'
    if summary.get('proton_free_hint'):
        return 'free', False, PROTON_FREE_MESSAGE
    if confirmed:
        return 'paid-confirmed', True, 'Proton paid P2P plan confirmed by user. Proton servers still enforce the plan.'
    return 'unverified', False, PROTON_UNVERIFIED_MESSAGE


class OSVpnStore:
    """Stores WireGuard configs in the OS credential store, never in QSettings."""
    def _tool(self):
        return shutil.which('secret-tool')

    def _kwallet(self):
        return shutil.which('kwallet-query')

    def available(self):
        if os.name == 'nt':
            return True
        if self._tool() and os.environ.get('DBUS_SESSION_BUS_ADDRESS'):
            try:
                result = subprocess.run([self._tool(), 'lookup', 'application', 'aevora-browser',
                                         'vpn-config', 'availability-probe'], capture_output=True, timeout=8)
                if result.returncode == 0 or (result.returncode == 1 and not result.stderr.strip()):
                    return True
            except Exception:
                pass
        return bool(self._kwallet())

    def save(self, ident, text):
        data = text.encode('utf-8')
        if os.name == 'nt':
            from device_unlock import dpapi
            folder = Path(os.environ.get('APPDATA', Path.home())) / 'Aevora' / 'vpn'
            folder.mkdir(parents=True, exist_ok=True)
            blob = dpapi(data, True)
            target = folder / (ident + '.dpapi')
            tmp = target.with_suffix('.tmp')
            tmp.write_bytes(blob)
            os.replace(tmp, target)
            return
        if self._tool() and os.environ.get('DBUS_SESSION_BUS_ADDRESS'):
            result = subprocess.run([self._tool(), 'store', '--label=Aevora WireGuard config',
                                     'application', 'aevora-browser', 'vpn-config', ident],
                                    input=data, capture_output=True, timeout=15)
            if result.returncode == 0:
                return
            raise OSError('System credential store could not save the WireGuard config.')
        if self._kwallet():
            result = subprocess.run([self._kwallet(), '-f', 'Aevora Browser', '-w',
                                     'aevora-vpn-' + ident, 'kdewallet'], input=data,
                                    capture_output=True, timeout=15)
            if result.returncode == 0:
                return
        raise OSError('No secure system credential store is available for the WireGuard config.')

    def load(self, ident):
        if os.name == 'nt':
            from device_unlock import dpapi
            folder = Path(os.environ.get('APPDATA', Path.home())) / 'Aevora' / 'vpn'
            blob = (folder / (ident + '.dpapi')).read_bytes()
            return dpapi(blob, False).decode('utf-8')
        if self._tool() and os.environ.get('DBUS_SESSION_BUS_ADDRESS'):
            result = subprocess.run([self._tool(), 'lookup', 'application', 'aevora-browser',
                                     'vpn-config', ident], capture_output=True, timeout=15)
            if result.returncode == 0 and result.stdout:
                return result.stdout.decode('utf-8', 'replace')
            raise OSError('WireGuard config is not in the system credential store.')
        if self._kwallet():
            result = subprocess.run([self._kwallet(), '-f', 'Aevora Browser', '-r',
                                     'aevora-vpn-' + ident, 'kdewallet'], capture_output=True, timeout=15)
            if result.returncode == 0 and result.stdout:
                return result.stdout.decode('utf-8', 'replace')
        raise OSError('No secure system credential store is available for the WireGuard config.')

    def delete(self, ident):
        try:
            if os.name == 'nt':
                folder = Path(os.environ.get('APPDATA', Path.home())) / 'Aevora' / 'vpn'
                try:
                    (folder / (ident + '.dpapi')).unlink()
                except OSError:
                    pass
            elif self._tool() and os.environ.get('DBUS_SESSION_BUS_ADDRESS'):
                subprocess.run([self._tool(), 'clear', 'application', 'aevora-browser',
                                'vpn-config', ident], capture_output=True, timeout=10)
            elif self._kwallet():
                subprocess.run([self._kwallet(), '-f', 'Aevora Browser', '-w',
                                'aevora-vpn-' + ident, 'kdewallet'], input=b'', capture_output=True, timeout=10)
        except Exception:
            pass


class VpnConfigManager:
    def __init__(self, store=None, settings=None):
        self.store = store or OSVpnStore()
        self.settings = settings or QSettings('Aegis', 'Browser')
        self._memory = None
        self._memory_id = None

    def default_proton_confirmed(self):
        return self.settings.value('vpn/protonP2PConfirmed', False, type=bool)

    def set_proton_confirmed(self, on):
        self.settings.setValue('vpn/protonP2PConfirmed', bool(on))
        self.settings.sync()

    def import_text(self, text):
        summary = parse_config(text)
        state, allowed, message = proton_plan_state(summary, self.default_proton_confirmed())
        if state == 'free':
            raise ConfigError(message)
        old = self.settings.value('vpn/configId', '')
        ident = secrets.token_hex(16)
        try:
            self.store.save(ident, text)
            self._memory = None
            self._memory_id = None
            if old:
                self.store.delete(old)
            self.settings.setValue('vpn/configId', ident)
        except OSError:
            self._memory = text
            self._memory_id = ident
            self.settings.remove('vpn/configId')
        self.settings.setValue('vpn/protonP2PConfirmed', False)
        self.settings.sync()
        return summary

    def load_text(self):
        if self._memory is not None:
            return self._memory
        ident = self.settings.value('vpn/configId', '')
        if not ident:
            return None
        try:
            return self.store.load(ident)
        except OSError:
            return None

    def summary(self):
        text = self.load_text()
        if not text:
            return None
        return parse_config(text)

    def stored_securely(self):
        return self._memory is None and bool(self.settings.value('vpn/configId', ''))

    def remove(self):
        ident = self.settings.value('vpn/configId', '')
        if ident:
            self.store.delete(ident)
        self.settings.remove('vpn/configId')
        self.settings.setValue('vpn/protonP2PConfirmed', False)
        self.settings.sync()
        self._memory = None
        self._memory_id = None


# ---------------------------------------------------------------- worker client

class RemoteError(RuntimeError):
    pass


class WorkerClient:
    def __init__(self, socket_path):
        self.socket_path = str(socket_path)

    def request(self, payload, timeout=4.0):
        data = (json.dumps(payload) + '\n').encode('utf-8')
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            sock.settimeout(timeout)
            sock.connect(self.socket_path)
            sock.sendall(data)
            raw = b''
            while b'\n' not in raw and len(raw) < 32 * 1024 * 1024:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                raw += chunk
        except OSError as exc:
            raise RemoteError('Torrent worker is not reachable: ' + str(exc)[:120])
        finally:
            sock.close()
        if not raw.strip():
            raise RemoteError('Torrent worker did not respond.')
        try:
            response = json.loads(raw.split(b'\n', 1)[0].decode('utf-8'))
        except Exception:
            raise RemoteError('Torrent worker sent an invalid response.')
        if not isinstance(response, dict) or not response.get('ok'):
            raise RemoteError(str(response.get('error', 'Torrent worker request failed.'))[:250] if isinstance(response, dict) else 'Torrent worker request failed.')
        return response


class _ErrCode:
    def __init__(self, value, message):
        self._value = int(value)
        self._message = message or ''

    def value(self):
        return self._value

    def message(self):
        return self._message


def make_status(item):
    status = SimpleNamespace(
        name=item.get('name', ''), paused=bool(item.get('paused')),
        has_metadata=bool(item.get('has_metadata')), progress=float(item.get('progress', 0)),
        download_rate=int(item.get('download_rate', 0)), upload_rate=int(item.get('upload_rate', 0)),
        total_wanted=int(item.get('total_wanted', 0)),
        total_wanted_done=int(item.get('total_wanted_done', 0)),
        download_payload_rate=int(item.get('download_payload_rate', 0)),
        num_seeds=int(item.get('num_seeds', 0)), num_peers=int(item.get('num_peers', 0)),
        all_time_upload=int(item.get('all_time_upload', 0)),
        all_time_download=int(item.get('all_time_download', 0)),
        num_complete=int(item.get('num_complete', 0)),
        num_incomplete=int(item.get('num_incomplete', 0)),
        is_seeding=bool(item.get('is_seeding')), is_finished=bool(item.get('is_finished')),
        errc=_ErrCode(item.get('errc_value', 0), item.get('errc_message', '')))
    return status


class _RemoteFiles:
    def __init__(self, files):
        self._files = files

    def file_path(self, index):
        return self._files[index]['path']

    def file_size(self, index):
        return self._files[index]['size']

    def file_progress(self, index):
        return self._files[index]['progress']


class _RemoteTorrentInfo:
    def __init__(self, info):
        self._info = info
        self._files = _RemoteFiles(info.get('files', []))

    def name(self):
        return self._info.get('name', '')

    def num_files(self):
        return len(self._files._files)

    def files(self):
        return self._files


class RemoteHandle:
    def __init__(self, session, ident):
        self.session = session
        self.id = ident

    def status(self):
        return make_status(self.session.client.request({'cmd': 'status', 'id': self.id})['item'])

    def pause(self):
        self.session.client.request({'cmd': 'pause', 'id': self.id})

    def resume(self):
        self.session.client.request({'cmd': 'resume', 'id': self.id})

    def remove(self):
        self.session.client.request({'cmd': 'remove', 'id': self.id})

    def torrent_info(self):
        info = self.session.client.request({'cmd': 'info', 'id': self.id})
        return _RemoteTorrentInfo(info)

    def file_priorities(self):
        info = self.session.client.request({'cmd': 'info', 'id': self.id})
        return [f.get('priority', 0) for f in info.get('files', [])]

    def prioritize_files(self, priorities):
        self.session.client.request({'cmd': 'prioritize', 'id': self.id, 'priorities': list(priorities)})


class WorkerSession:
    """Session-compatible proxy for Transfers when VPN protection is active."""
    def __init__(self, socket_path):
        self.client = WorkerClient(socket_path)
        self.remote = True

    def add_remote(self, source, source_type, save_path):
        data = {'cmd': 'add', 'source_type': source_type, 'save_path': str(save_path)}
        if source_type == 'torrent':
            raw = Path(source).read_bytes()
            if len(raw) > 16 * 1024 * 1024:
                raise RemoteError('Torrent metadata exceeds 16 MiB.')
            data['source'] = base64.b64encode(raw).decode('ascii')
        else:
            data['source'] = str(source)
        info = self.client.request(data, timeout=10.0)
        return RemoteHandle(self, info['id'])

    def remove_torrent(self, handle):
        try:
            handle.remove()
        except RemoteError:
            pass

    def apply_settings(self, settings):
        down = int(settings.get('download_rate_limit', 0)) // 1024
        up = int(settings.get('upload_rate_limit', 0)) // 1024
        try:
            self.client.request({'cmd': 'limits', 'download_limit': max(0, down),
                                 'upload_limit': max(0, up)})
        except RemoteError:
            pass

    def pause_all(self):
        return self.client.request({'cmd': 'pause_all'})

    def resume_all(self):
        return self.client.request({'cmd': 'resume_all'})

    def status_all(self):
        return self.client.request({'cmd': 'status_all'})['items']

    def shutdown(self):
        try:
            self.client.request({'cmd': 'shutdown'})
        except RemoteError:
            pass


# ---------------------------------------------------------------- controller

def _proc_starttime(pid):
    try:
        text = Path('/proc/%d/stat' % pid).read_text()
        tail = text[text.rfind(')') + 2:].split()
        return tail[19]
    except Exception:
        return '0'


def _find_app_dir():
    try:
        import libtorrent
        return str(Path(libtorrent.__file__).resolve().parent.parent)
    except Exception:
        return str(Path(__file__).resolve().parent)


class VpnController(QObject):
    state_changed = pyqtSignal(str)

    def __init__(self, parent=None, store=None, settings=None, confirm=None,
                 launch=None, helper_path=None, worker_script=None, app_dir=None,
                 worker_python=None, start_timeout=35.0, privilege_prefix=None, platform=None,
                 privado_app=None, riseup_app=None, prompt=None):
        super().__init__(parent)
        self.settings = settings or QSettings('Aegis', 'Browser')
        self.manager = VpnConfigManager(store, self.settings)
        self.helper_path = helper_path or HELPER_INSTALLED
        self.worker_script = worker_script or WORKER_INSTALLED
        self.worker_python = worker_python or WORKER_PYTHON_INSTALLED
        self.app_dir = app_dir or WORKER_APP_DIR
        self.start_timeout = start_timeout
        self.confirm_callback = confirm
        self.launch_callback = launch
        self.privilege_prefix = ['pkexec'] if privilege_prefix is None else list(privilege_prefix)
        self.platform = platform or ('windows' if os.name == 'nt' else
                                     ('macos' if sys.platform == 'darwin' else 'linux'))
        self.prompt_callback = prompt
        self.privado = privado_app if privado_app is not None else PrivadoAppController(
            self.settings, platform=self.platform)
        self.riseup = riseup_app if riseup_app is not None else RiseupIsolatedController(
            self.settings, platform=self.platform, worker_script=self.worker_script,
            worker_python=self.worker_python, app_dir=self.app_dir)
        self.active_backend = None
        self.process = None
        self.runtime_dir = None
        self.control_socket = None
        self.worker_socket = None
        self.state = 'OFF'
        self.message = 'VPN protection is off.'
        self.status = {}
        self._approved = False
        self._lost_ids = []

    def backend(self):
        value = self.settings.value('vpn/backend', '', type=str) or ''
        if value in ('wireguard', 'privado-app', 'riseup-app'):
            return value
        if self.platform == 'linux':
            try:
                if self.manager.load_text():
                    return 'wireguard'
            except Exception:
                pass
            return 'riseup-app'
        return 'privado-app' if self.platform == 'windows' else 'wireguard'

    def set_backend(self, value):
        if value not in ('wireguard', 'privado-app', 'riseup-app'):
            return False
        self.settings.setValue('vpn/backend', value)
        self.settings.sync()
        return True

    def app_adapter_ip(self):
        if self.active_backend != 'privado-app':
            return ''
        info = self.privado.adapter_info or {}
        return info.get('ip', '')

    def _pump_events(self):
        try:
            from PyQt6.QtWidgets import QApplication
            app = QApplication.instance()
            if app is not None:
                app.processEvents()
        except Exception:
            pass

    def _prompt_riseup(self, kind, message, parent=None):
        if self.prompt_callback is not None:
            return bool(self.prompt_callback(kind, message))
        if kind == 'download':
            box = QMessageBox(parent or self.parent(), 'RiseupVPN app required', message)
            open_btn = box.addButton('Open official download page', QMessageBox.ButtonRole.AcceptRole)
            box.addButton('Cancel', QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is open_btn:
                info = self.riseup.detect()
                url = info.get('download_url') or riseup_download_url(self.platform)
                try:
                    from PyQt6.QtGui import QDesktopServices
                    from PyQt6.QtCore import QUrl
                    QDesktopServices.openUrl(QUrl(url))
                except Exception:
                    pass
            return False
        while True:
            box = QMessageBox(parent or self.parent(), 'RiseupVPN protection', message)
            retry_btn = box.addButton('Retry', QMessageBox.ButtonRole.AcceptRole)
            launch_btn = box.addButton('Open RiseupVPN', QMessageBox.ButtonRole.ActionRole)
            box.addButton('Cancel', QMessageBox.ButtonRole.RejectRole)
            box.exec()
            clicked = box.clickedButton()
            if clicked is retry_btn:
                return True
            if clicked is launch_btn:
                self.riseup.launch()
                continue
            return False

    def _prompt_privado(self, kind, message, parent=None):
        if self.prompt_callback is not None:
            return bool(self.prompt_callback(kind, message))
        if kind == 'download':
            box = QMessageBox(parent or self.parent(), 'PrivadoVPN app required', message)
            open_btn = box.addButton('Open official download page', QMessageBox.ButtonRole.AcceptRole)
            box.addButton('Cancel', QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is open_btn:
                info = self.privado.detect()
                url = info.get('download_url') or official_download_url(self.platform)
                try:
                    from PyQt6.QtGui import QDesktopServices
                    from PyQt6.QtCore import QUrl
                    QDesktopServices.openUrl(QUrl(url))
                except Exception:
                    pass
            return False
        while True:
            box = QMessageBox(parent or self.parent(), 'PrivadoVPN protection', message)
            retry_btn = box.addButton('Retry', QMessageBox.ButtonRole.AcceptRole)
            launch_btn = box.addButton('Open PrivadoVPN', QMessageBox.ButtonRole.ActionRole)
            box.addButton('Cancel', QMessageBox.ButtonRole.RejectRole)
            box.exec()
            clicked = box.clickedButton()
            if clicked is retry_btn:
                return True
            if clicked is launch_btn:
                self.privado.launch()
                continue
            return False

    def protected_mode(self):
        return not self.settings.value('vpn/unprotected', False, type=bool)

    def auto_disconnect(self):
        return self.settings.value('vpn/autoDisconnect', True, type=bool)

    def failure_mode(self):
        """VPN loss policy: default 'pause', or 'continue' with saved consent."""
        if self.platform == 'windows':
            return 'pause'
        value = self.settings.value('vpn/failureMode', 'pause', type=str) or 'pause'
        if value != 'continue':
            return 'pause'
        if not self.settings.value('vpn/failureModeConsent', False, type=bool):
            return 'pause'
        return 'continue'

    def failure_mode_consent(self):
        return bool(self.settings.value('vpn/failureModeConsent', False, type=bool))

    def set_failure_mode(self, mode, confirmed=False):
        if mode not in ('pause', 'continue'):
            raise VpnError('Unknown VPN failure mode.')
        if mode == 'continue' and self.platform == 'windows':
            raise VpnError('Continue without VPN is only available with the isolated Linux VPN worker. '
                           'Windows pauses torrents and reconnects.')
        if mode == 'continue' and not confirmed:
            raise VpnError('Explicit consent is required before downloads can continue without VPN '
                           'protection. Your public IP address and torrent traffic would be exposed.')
        self.settings.setValue('vpn/failureMode', mode)
        self.settings.setValue('vpn/failureModeConsent', mode == 'continue')
        self.settings.sync()
        self.state_changed.emit(self.state)
        return True

    def helper_installed(self):
        if not (Path(self.helper_path).is_file() and os.access(self.helper_path, os.X_OK)):
            return False
        if not Path(self.worker_script).is_file():
            return False
        if not (Path(self.worker_python).is_file() and os.access(self.worker_python, os.X_OK)):
            return False
        return (Path(self.app_dir) / 'libtorrent').is_dir()

    def install_script(self):
        return self._find_vpn_script('install-aevora-vpn.sh')

    def _find_vpn_script(self, name):
        here = Path(__file__).resolve().parent
        for candidate in (here / 'vpn' / name,
                          here.parent / 'vpn' / name):
            if candidate.is_file():
                return candidate
        return None

    def riseup_helper_installed(self):
        getter = getattr(self.riseup, 'helper_installed', None)
        return bool(getter()) if callable(getter) else True

    def riseup_helper_outdated(self):
        getter = getattr(self.riseup, 'helper_outdated', None)
        return bool(getter()) if callable(getter) else False

    def uses_worker_session(self):
        return (self.active_backend == 'riseup-app' and
                bool(getattr(self.riseup, 'isolated', False)))

    def _set_state(self, state, message, status=None):
        changed = state != self.state or message != self.message
        self.state = state
        self.message = message
        if status is not None:
            self.status = status
        if changed:
            self.state_changed.emit(state)

    def _confirm(self, parent=None):
        text = HELPER_RULES_MESSAGE
        if self.confirm_callback is not None:
            return bool(self.confirm_callback(text))
        return QMessageBox.question(parent, 'Allow VPN helper?', text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes

    def _helper_install_error(self, parent, title, text):
        box = QMessageBox(parent)
        box.setWindowTitle(title)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(text)
        box.exec()

    def _stage_worker_runtime(self, stage):
        """Copy the packaged Python 3.12 and libtorrent runtime into the stage.

        Root must never use the temporary AppImage mount or a user-writable
        Python runtime. The staged copy is installed root-owned and checked by
        the helper before any worker starts.
        """
        source_py = Path(sys.executable).resolve()
        runtime_root = source_py.parent.parent
        app_source = Path(_find_app_dir())
        needed = [source_py,
                  runtime_root / 'lib' / 'libpython3.12.so.1.0',
                  runtime_root / 'lib' / 'python3.12' / 'os.py']
        missing = [str(item) for item in needed if not item.is_file()]
        if missing:
            raise RuntimeError('This build does not contain the Python 3.12 worker runtime. '
                               'Use the packaged AppImage. Missing: ' + ', '.join(missing))
        so_files = list((app_source / 'libtorrent').glob('*.so'))
        if not so_files:
            raise RuntimeError('The packaged libtorrent shared library is missing.')
        dest = stage / 'aevora-worker-runtime'
        (dest / 'bin').mkdir(parents=True)
        (dest / 'lib').mkdir()
        (dest / 'app').mkdir()
        shutil.copy2(source_py, dest / 'bin' / 'python3.12')
        os.chmod(dest / 'bin' / 'python3.12', 0o755)
        shutil.copyfile(runtime_root / 'lib' / 'libpython3.12.so.1.0',
                        dest / 'lib' / 'libpython3.12.so.1.0')
        shutil.copytree(runtime_root / 'lib' / 'python3.12', dest / 'lib' / 'python3.12',
                        symlinks=False, ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copytree(app_source / 'libtorrent', dest / 'app' / 'libtorrent',
                        symlinks=False, ignore=shutil.ignore_patterns('__pycache__'))
        return dest

    def _run_helper_installer(self, parent, title, script_name, required_files,
                              expected_files, success_text):
        """Run an installer as root through pkexec with staged files.

        AppImage mounts are owned by the desktop user and root cannot reliably
        traverse them. The script and helper files are copied to a short-lived
        world-readable folder in /tmp before pkexec starts /usr/bin/bash. Output
        is captured so cancellation is separated from execution failures.
        """
        if self.platform != 'linux':
            self._helper_install_error(parent, title,
                'The isolated VPN helper is Linux-only. No helper was installed.')
            return False
        script = self._find_vpn_script(script_name)
        if script is None or not script.is_file():
            self._helper_install_error(parent, title,
                'The VPN helper installer is not available in this build.')
            return False
        here = script.parent
        missing = [name for name in required_files if not (here / name).is_file()]
        if missing:
            self._helper_install_error(parent, title,
                'The installer is incomplete in this build. Missing: ' + ', '.join(missing) + '.')
            return False
        pkexec = shutil.which('pkexec') or ('/usr/bin/pkexec' if Path('/usr/bin/pkexec').is_file() else '')
        bash = shutil.which('bash') or ('/bin/bash' if Path('/bin/bash').is_file() else '')
        if not pkexec or not os.access(pkexec, os.X_OK):
            self._helper_install_error(parent, title,
                'Administrator helper pkexec was not found. Install polkit and pkexec, then try again. '
                'No files were changed.')
            return False
        if not bash or not os.access(bash, os.X_OK):
            self._helper_install_error(parent, title,
                'The shell interpreter /bin/bash was not found. No files were changed.')
            return False
        stage = None
        try:
            stage = Path(tempfile.mkdtemp(prefix='aevora-install-'))
            os.chmod(stage, 0o755)
            for name in [script_name] + list(required_files):
                src = here / name
                dst = stage / name
                shutil.copyfile(src, dst)
                os.chmod(dst, 0o755 if name.endswith('.sh') or name.endswith('.py') else 0o644)
            try:
                self._stage_worker_runtime(stage)
            except Exception as exc:
                self._helper_install_error(parent, title,
                    'The worker runtime could not be staged for installation: ' + str(exc)[:240] +
                    ' No files were changed.')
                return False
            try:
                result = subprocess.run([pkexec, bash, str(stage / script_name)],
                                        cwd=str(stage), capture_output=True, text=True,
                                        timeout=300)
            except subprocess.TimeoutExpired:
                self._helper_install_error(parent, title,
                    'Helper installation timed out after 5 minutes. The authorization prompt or '
                    'installer may still be open. No protection was started.')
                return False
            except OSError as exc:
                self._helper_install_error(parent, title,
                    'Helper installation could not start: %s. No files were changed.' % str(exc)[:180])
                return False
            out = (result.stdout or '').strip()
            err = (result.stderr or '').strip()
            detail = '\n'.join(item for item in (out, err) if item)[-900:]
            lower_err = err.lower()
            if result.returncode == 0:
                absent = [path for path in expected_files if not Path(path).is_file()]
                if absent:
                    self._helper_install_error(parent, title,
                        'The installer finished, but these files are missing: ' + ', '.join(absent) +
                        '. The helper was not verified. ' + ('\n\n' + detail if detail else ''))
                    return False
                box = QMessageBox(parent)
                box.setWindowTitle(title)
                box.setIcon(QMessageBox.Icon.Information)
                box.setTextFormat(Qt.TextFormat.PlainText)
                box.setText(success_text)
                box.exec()
                return True
            if result.returncode in (126, 127) and (
                    not err or any(word in lower_err for word in (
                        'not authorized', 'dismissed', 'cancel', 'authentication',
                        'polkit', 'too many'))) and not out:
                self._helper_install_error(parent, title,
                    'Administrator authorization was cancelled or denied (pkexec code %d). '
                    'No helper was installed and no firewall rules were added.\n\n'
                    'If you approved the prompt, check that a polkit authentication agent is '
                    'running for this desktop session.' % result.returncode)
                return False
            if result.returncode in (126, 127):
                reason = ('The installer command could not be executed' if result.returncode == 127
                          else 'The installer could not execute as administrator')
                self._helper_install_error(parent, title,
                    reason + ' (code %d). No protection was started.\n\n%s' %
                    (result.returncode, detail or 'No output was captured.'))
                return False
            self._helper_install_error(parent, title,
                'Helper installation failed (code %d). No protection was started.\n\n%s' %
                (result.returncode, detail or 'No output was captured.'))
            return False
        finally:
            if stage is not None:
                shutil.rmtree(stage, ignore_errors=True)

    def install_helper(self, parent=None):
        if self.platform != 'linux':
            self._helper_install_error(parent, 'VPN helper',
                'The isolated WireGuard network-namespace helper is Linux-only. On Linux use the '
                'preferred RiseupVPN app method, a WireGuard config, or explicit Unprotected mode. '
                'On Windows use the PrivadoVPN app method (official local control) or explicit '
                'Unprotected mode; no helper was installed.')
            return False
        script = self.install_script()
        if script is None or not self.helper_installed() and not script.is_file():
            self._helper_install_error(parent, 'VPN helper',
                'The VPN helper installer is not available in this build.')
            return False
        text = ('Install or upgrade the Aevora VPN helper?\n\n'
                'This copies root-owned files to /usr/local/libexec:\n'
                '• aevora-vpn-helper (network setup, firewall and teardown)\n'
                '• aevora-vpn-worker.py (torrent worker)\n'
                '• aevora-worker-runtime (Python 3.12 and libtorrent, about 260 MB)\n\n'
                'No firewall rules are added during installation. You will be asked '
                'for administrator authorization. Removal: run '
                'sudo /usr/local/libexec/aevora-vpn-uninstall.sh\n\n'
                'The existing Proton VPN app is not modified.')
        if self.confirm_callback is not None:
            ok = bool(self.confirm_callback(text))
        else:
            ok = QMessageBox.question(parent, 'Install VPN helper?', text,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes
        if not ok:
            return False
        return self._run_helper_installer(
            parent, 'VPN helper', 'install-aevora-vpn.sh',
            ['aevora-vpn-helper.py', 'aevora-vpn-worker.py', 'uninstall-aevora-vpn.sh'],
            [HELPER_INSTALLED, WORKER_INSTALLED, WORKER_PYTHON_INSTALLED,
             WORKER_RUNTIME_DIR + '/lib/libpython3.12.so.1.0',
             WORKER_RUNTIME_DIR + '/lib/python3.12/os.py'],
            'The VPN helper was installed or upgraded.\n\nNo firewall rules were added. Start a protected '
            'torrent to use the isolated VPN helper.')

    def install_riseup_helper(self, parent=None):
        if self.platform != 'linux':
            self._helper_install_error(parent, 'Riseup helper',
                'The isolated RiseupVPN helper is Linux-only. No helper was installed.')
            return False
        script = self._find_vpn_script('install-aevora-riseup.sh')
        if script is None:
            self._helper_install_error(parent, 'Riseup helper',
                'The isolated RiseupVPN helper installer is not available in this build.')
            return False
        text = ('Install or upgrade the Aevora isolated RiseupVPN helper?\n\n'
                'This copies root-owned files to /usr/local/libexec:\n'
                '• aevora-riseup-helper (isolated namespace, firewall and teardown)\n'
                '• aevora-vpn-worker.py (torrent worker)\n'
                '• aevora-worker-runtime (Python 3.12 and libtorrent, about 260 MB)\n\n'
                'No firewall rules are added during installation. You will be asked '
                'for administrator authorization. Removal: run '
                'sudo /usr/local/libexec/aevora-riseup-uninstall.sh\n\n'
                'The official RiseupVPN app and Proton VPN app are not modified.')
        if self.confirm_callback is not None:
            ok = bool(self.confirm_callback(text))
        else:
            ok = QMessageBox.question(parent, 'Install Riseup helper?', text,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes
        if not ok:
            return False
        return self._run_helper_installer(
            parent, 'Riseup helper', 'install-aevora-riseup.sh',
            ['aevora-riseup-helper.py', 'aevora-vpn-worker.py', 'uninstall-aevora-riseup.sh'],
            [RISEUP_ISOLATED_HELPER, WORKER_INSTALLED, WORKER_PYTHON_INSTALLED,
             WORKER_RUNTIME_DIR + '/lib/libpython3.12.so.1.0',
             WORKER_RUNTIME_DIR + '/lib/python3.12/os.py'],
            'The isolated RiseupVPN helper was installed or upgraded.\n\nNo firewall rules were added. '
            'Protected torrents will start RiseupVPN inside the isolated namespace.')

    def _check_config_plan(self):
        text = self.manager.load_text()
        if not text:
            raise VpnError('Import a compatible WireGuard .conf file before using protected torrents. '
                           'Proton VPN Free does not support P2P/torrent protection.')
        try:
            summary = parse_config(text)
        except ConfigError as exc:
            raise VpnError('The saved WireGuard config is invalid: ' + str(exc))
        state, allowed, message = proton_plan_state(summary, self.manager.default_proton_confirmed())
        if not allowed:
            raise VpnError(message)
        return text, summary

    def _status_request(self, cmd='status'):
        if not self.control_socket:
            return None
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            sock.settimeout(0.6)
            sock.connect(self.control_socket)
            sock.sendall((json.dumps({'cmd': cmd}) + '\n').encode())
            raw = sock.recv(8192)
            if not raw:
                return None
            response = json.loads(raw.split(b'\n', 1)[0].decode())
            return response if isinstance(response, dict) else None
        except Exception:
            return None
        finally:
            sock.close()

    def riseup_locations(self, refresh=False):
        """Return allowed RiseupVPN locations from the cached or fresh gateway list."""
        if not getattr(self.riseup, 'isolated', False):
            return []
        try:
            if refresh:
                self.riseup.refresh_gateways(force=True)
            discovery = getattr(self.riseup, '_discovery', None)
            if not discovery:
                return []
            return self.riseup.profile.allowed_locations(discovery)
        except Exception:
            return []

    def riseup_switch_location(self, location=None):
        if not getattr(self.riseup, 'isolated', False):
            return False
        try:
            return bool(self.riseup.request_switch(location or ''))
        except Exception as exc:
            self.riseup._message = str(exc)[:200]
            return False

    def riseup_set_location_profile(self, preferred, excluded):
        if not getattr(self.riseup, 'isolated', False):
            raise ValueError('Smart location profiles are available for isolated RiseupVPN only.')
        return self.riseup.set_location_profile(preferred, excluded)

    def _poll_app_status(self):
        if self.active_backend == 'riseup-app':
            res = self.riseup.poll_status()
        elif self.active_backend == 'privado-app':
            res = self.privado.poll_status()
        else:
            return self.state
        state = res.get('state', 'ERROR')
        status = dict(res)
        status['state'] = state
        if 'worker_ready' in res:
            status['worker_ready'] = bool(res.get('worker_ready')) and state == 'PROTECTED'
        else:
            status['worker_ready'] = False
        if 'worker_socket' in res:
            self.worker_socket = res.get('worker_socket') or ''
        self.status = status
        self._set_state(state, res.get('message', ''), status)
        return self.state

    def poll_status(self):
        if (self.active_backend in ('privado-app', 'riseup-app') or
                (self.process is None and self.backend() in ('privado-app', 'riseup-app'))):
            return self._poll_app_status()
        if self.process is None:
            if self.state != 'OFF':
                self._set_state('OFF', 'VPN protection is off.')
            return self.state
        code = self.process.poll()
        if code is not None:
            detail = ''
            try:
                err = self.process.stderr.read().decode('utf-8', 'replace').strip() if self.process.stderr else ''
                if err:
                    detail = ' ' + err[:200]
            except Exception:
                pass
            self._cleanup_runtime()
            self.process = None
            self._set_state('ERROR', 'VPN helper stopped unexpectedly.' + detail)
            return self.state
        response = self._status_request('status')
        if not response or not response.get('ok'):
            if self.state == 'PROTECTED':
                self._set_state('RECONNECTING', 'VPN helper is not answering. Kill switch remains active until the helper exits.')
            return self.state
        self.status = response
        self._set_state(response.get('state', 'ERROR'), response.get('message', ''), response)
        return self.state

    def _ensure_app_protected(self, parent=None):
        info = self.privado.detect(force=True)
        if not info.get('app_supported'):
            message = info.get('note') or 'PrivadoVPN app protection is not available on this platform.'
            if info.get('download_url'):
                message += ' Official page: ' + info['download_url']
            self.active_backend = None
            self._set_state('ERROR', message)
            raise VpnError(message + ' Torrents were not started.')
        if not info.get('installed'):
            message = ('PrivadoVPN app is not installed. Download it from the official page: %s. '
                       'Torrents were not started.' % info.get('download_url',
                       PRIVADO_DOWNLOAD_URLS['windows']))
            self._prompt_privado('download', message, parent)
            self.active_backend = None
            self._set_state('ERROR', message)
            raise VpnError(message)
        if self.active_backend == 'privado-app' and self.state == 'PROTECTED':
            res = self.privado.poll_status()
            if res.get('state') == 'PROTECTED' and res.get('adapter_ip'):
                self.status = dict(res)
                self.status['state'] = 'PROTECTED'
                self.status['worker_ready'] = False
                self._set_state('PROTECTED', res.get('message', ''), self.status)
                return 'PROTECTED'
        self._set_state('CONNECTING', 'Launching PrivadoVPN and verifying its official connection…')
        try:
            res = self.privado.ensure(
                prompt=lambda kind, message: self._prompt_privado(kind, message, parent),
                pump=self._pump_events)
        except PrivadoAppError as exc:
            message = str(exc)
            if getattr(exc, 'download_needed', False):
                self._prompt_privado('download', message, parent)
            self.active_backend = None
            self._set_state('ERROR', message)
            raise VpnError(message)
        self.active_backend = 'privado-app'
        self.status = dict(res)
        self.status['state'] = 'PROTECTED'
        self.status['worker_ready'] = False
        self._set_state('PROTECTED', res.get('message', 'PrivadoVPN app protection is active.'), self.status)
        return 'PROTECTED'

    def _ensure_riseup_protected(self, parent=None):
        info = self.riseup.detect(force=True)
        if not info.get('app_supported'):
            message = info.get('note') or 'RiseupVPN app protection is not available on this platform.'
            if info.get('download_url'):
                message += ' Official page: ' + info['download_url']
            self.active_backend = None
            self._set_state('ERROR', message)
            raise VpnError(message + ' Torrents were not started.')
        if not info.get('installed'):
            message = ('RiseupVPN app is not installed. Download it from the official page: %s. '
                       'Torrents were not started.' % info.get('download_url',
                       RISEUP_DOWNLOAD_URLS['linux']))
            self._prompt_riseup('download', message, parent)
            self.active_backend = None
            self._set_state('ERROR', message)
            raise VpnError(message)
        if self.active_backend == 'riseup-app' and self.state == 'PROTECTED':
            res = self.riseup.poll_status()
            if res.get('state') == 'PROTECTED':
                self.status = dict(res)
                self.status['state'] = 'PROTECTED'
                self.status['worker_ready'] = bool(res.get('worker_ready', False))
                if res.get('worker_socket'):
                    self.worker_socket = res['worker_socket']
                self._set_state('PROTECTED', res.get('message', ''), self.status)
                return 'PROTECTED'
        self._set_state('CONNECTING', 'Launching RiseupVPN and verifying its official connection…')
        try:
            res = self.riseup.ensure(
                prompt=lambda kind, message: self._prompt_riseup(kind, message, parent),
                pump=self._pump_events)
        except RiseupAppError as exc:
            message = str(exc)
            if getattr(exc, 'download_needed', False):
                self._prompt_riseup('download', message, parent)
            self.active_backend = None
            self._set_state('ERROR', message)
            raise VpnError(message)
        self.active_backend = 'riseup-app'
        self.status = dict(res)
        self.status['state'] = 'PROTECTED'
        self.status['worker_ready'] = bool(res.get('worker_ready', False))
        if res.get('worker_socket'):
            self.worker_socket = res['worker_socket']
        self._set_state('PROTECTED', res.get('message', 'RiseupVPN app protection is active.'), self.status)
        return 'PROTECTED'

    def ensure_protected(self, parent=None, wait=True):
        if not self.protected_mode():
            return 'UNPROTECTED'
        if self.backend() == 'privado-app':
            return self._ensure_app_protected(parent)
        if self.backend() == 'riseup-app':
            return self._ensure_riseup_protected(parent)
        text, summary = self._check_config_plan()
        if self.platform == 'windows':
            raise VpnError('The isolated WireGuard helper is Linux-only. On Windows choose the '
                           'PrivadoVPN app protection method, or finish/cancel active torrents and '
                           'choose explicit Unprotected mode. Torrents were not started.')
        if self.process is not None and self.process.poll() is None:
            if self.poll_status() == 'PROTECTED' and self.worker_socket and os.path.exists(self.worker_socket):
                return 'PROTECTED'
        if not self.helper_installed():
            raise VpnError('The VPN helper or its installed worker runtime is not installed or is incomplete. '
                           'Open Downloads → VPN protection and choose "Install VPN helper…" to '
                           'install or upgrade it. Torrents will not start without protection.')
        if not self._approved:
            if not self._confirm(parent):
                raise VpnError('VPN activation was not approved. Torrents were not started.')
            self._approved = True
        if self.process is None or self.process.poll() is not None:
            self._start_helper(text)
        deadline = time.monotonic() + self.start_timeout
        while time.monotonic() < deadline:
            state = self.poll_status()
            if state == 'PROTECTED' and self.status.get('worker_ready') and self.worker_socket and os.path.exists(self.worker_socket):
                return 'PROTECTED'
            if state in ('ERROR', 'AUTH_FAILED'):
                failure_message = self.message or 'VPN protection failed. Torrents were not started.'
                self.disconnect()
                raise VpnError(failure_message)
            app = None
            try:
                from PyQt6.QtWidgets import QApplication
                app = QApplication.instance()
            except Exception:
                pass
            if app is not None:
                app.processEvents()
            time.sleep(0.1)
        self.disconnect()
        raise VpnError('VPN protection was not ready in time. Torrents were not started. '
                       'Check the WireGuard endpoint, firewall and credentials.')

    def _start_helper(self, text):
        self._cleanup_runtime()
        self.active_backend = 'wireguard'
        base = os.environ.get('XDG_RUNTIME_DIR')
        if not base or not os.path.isdir(base):
            base = tempfile.gettempdir()
        runtime = Path(tempfile.mkdtemp(prefix='aevora-vpn-', dir=base))
        os.chmod(runtime, 0o700)
        self.runtime_dir = runtime
        config_file = runtime / 'config.conf'
        config_file.write_text(text)
        os.chmod(config_file, 0o600)
        self.control_socket = str(runtime / 'ctl')
        self.worker_socket = str(runtime / 'worker')
        args = [self.helper_path, 'daemon',
                '--uid', str(os.getuid()), '--gid', str(os.getgid()),
                '--config-file', str(config_file), '--socket', self.control_socket,
                '--worker-socket', self.worker_socket, '--worker-python', self.worker_python,
                '--worker-script', self.worker_script, '--app-dir', self.app_dir,
                '--client-pid', str(os.getpid()), '--client-start', _proc_starttime(os.getpid())]
        self._set_state('CONNECTING', 'Waiting for VPN helper authorization and handshake.')
        command = self.privilege_prefix + args
        try:
            if self.launch_callback is not None:
                self.process = self.launch_callback(command)
            else:
                self.process = subprocess.Popen(command, stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, start_new_session=True)
        except Exception as exc:
            self._cleanup_runtime()
            self.process = None
            self._set_state('ERROR', 'Could not start the VPN helper: ' + str(exc)[:160])
            raise VpnError(self.message)

    def open_worker_session(self):
        if not self.worker_socket or not os.path.exists(self.worker_socket):
            raise VpnError('VPN worker socket is not ready.')
        return WorkerSession(self.worker_socket)

    def _disconnect_app(self, app_quit=False, auto_disconnect=True):
        use_riseup = (self.active_backend == 'riseup-app' or
                      (self.active_backend is None and
                       (self.riseup.is_active() or self.riseup.is_owned()) and
                       not (self.privado.is_active() or self.privado.is_owned())))
        if use_riseup:
            result = self.riseup.disconnect(app_quit=app_quit, auto_disconnect=auto_disconnect)
            label = 'RiseupVPN'
        else:
            result = self.privado.disconnect(app_quit=app_quit, auto_disconnect=auto_disconnect)
            label = 'PrivadoVPN'
        self.active_backend = None
        self.process = None
        self.worker_socket = None
        self.status = {}
        message = 'VPN protection is off.'
        if isinstance(result, dict):
            if result.get('left_user_session'):
                message = ('VPN protection is off. %s was connected by you and was left connected.' % label)
            elif result.get('owned') and result.get('disconnected'):
                message = ('VPN protection is off. Aevora disconnected the %s session it started.' % label)
            elif result.get('owned') and result.get('message'):
                message = 'VPN protection is off. ' + result['message']
            elif result.get('owned') and app_quit and not auto_disconnect:
                message = ('VPN protection is off. The %s session started by Aevora was left '
                           'connected because automatic disconnect is off.' % label)
        self._set_state('OFF', message)

    def disconnect(self):
        if (self.active_backend in ('privado-app', 'riseup-app') or
                (self.process is None and
                 (self.privado.is_active() or self.riseup.is_active() or self.riseup.is_owned()))):
            self._disconnect_app()
            return
        if self.control_socket:
            try:
                self._status_request('down')
            except Exception:
                pass
        proc = self.process
        self.process = None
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
        self.active_backend = None
        self.worker_socket = None
        self.status = {}
        self._set_state('OFF', 'VPN protection is off.')

    def _cleanup_runtime(self):
        if self.runtime_dir:
            try:
                shutil.rmtree(self.runtime_dir, ignore_errors=True)
            except Exception:
                pass
        self.runtime_dir = None
        self.control_socket = None

    def shutdown(self):
        if (self.active_backend in ('privado-app', 'riseup-app') or
                self.privado.is_active() or self.privado.is_owned() or
                self.riseup.is_active() or self.riseup.is_owned()):
            self._disconnect_app(app_quit=True, auto_disconnect=self.auto_disconnect())
        else:
            self.disconnect()


class FlowLayout(QLayout):
    """Wrap child widgets onto new rows when the width is too small."""
    def __init__(self, parent=None, spacing=6):
        super().__init__(parent)
        self._items = []
        self.setContentsMargins(0, 0, 0, 0)
        self.setSpacing(spacing)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index):
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do_layout(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize(0, 0)
        for item in self._items:
            widget = item.widget()
            if widget is not None and widget.isHidden():
                continue
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        return size + QSize(margins.left() + margins.right(),
                            margins.top() + margins.bottom())

    def _do_layout(self, rect, test_only):
        margins = self.contentsMargins()
        left, top = rect.x() + margins.left(), rect.y() + margins.top()
        right, bottom = margins.right(), margins.bottom()
        available = max(0, rect.width() - margins.left() - margins.right())
        x, y, line_height, spacing = left, top, 0, self.spacing()
        for item in self._items:
            widget = item.widget()
            if widget is not None and widget.isHidden():
                continue
            hint = item.sizeHint()
            if x + hint.width() > left + available and line_height > 0:
                x = left
                y += line_height + spacing
                line_height = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + spacing
            line_height = max(line_height, hint.height())
        return y + line_height - rect.y() + bottom


class VpnPanel(QGroupBox):
    summary_changed = pyqtSignal(str, str)

    def _section(self, title):
        box = QGroupBox(title)
        box.setObjectName('vpnSection')
        box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        layout = QVBoxLayout(box)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(7)
        return box, layout

    def _button_row(self, buttons):
        holder = QWidget()
        holder.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        row = FlowLayout(holder, spacing=6)
        for button in buttons:
            button.setAutoDefault(False)
            button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
            row.addWidget(button)
        return holder

    def __init__(self, controller, parent=None):
        super().__init__('Torrent VPN protection', parent)
        self.controller = controller
        self.setObjectName('vpnPanel')
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setStyleSheet("""
        QGroupBox#vpnPanel{background:#101d26;color:#67e2c5;font:bold 14px sans-serif;border:none;margin-top:12px;padding-top:8px}
        QGroupBox#vpnPanel::title{subcontrol-origin:margin;left:0;padding:0 0 6px 0}
        QLabel{color:#e6f3f8;font:13px sans-serif;font-weight:normal}
        QCheckBox{color:#e6f3f8;font:13px sans-serif;spacing:6px}
        QGroupBox#vpnSection{color:#67e2c5;font:bold 13px sans-serif;border:1px solid #2a4657;border-radius:7px;margin-top:9px;padding-top:9px;background:#142832}
        QGroupBox#vpnSection::title{subcontrol-origin:margin;left:9px;padding:0 4px;background:#142832}
        QPushButton{background:#203441;color:#eff8ff;padding:7px 10px;border:1px solid transparent;border-radius:6px;font:13px sans-serif}
        QPushButton:hover{background:#325565}
        QComboBox,QSpinBox{background:#203441;color:#eff8ff;padding:5px;border:1px solid #2a4657;border-radius:5px;font:13px sans-serif}
        QComboBox QAbstractItemView{background:#203441;color:#eff8ff;selection-background-color:#325565}
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)
        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        self.status_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.status_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.status_label)

        grid = QGridLayout()
        grid.setColumnStretch(1, 1)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(6)
        grid.addWidget(QLabel('Torrent mode'), 0, 0)
        self.mode = QComboBox()
        self.mode.addItem('Protected (VPN required)', True)
        self.mode.addItem('Unprotected (uses normal IP)', False)
        self.mode.setToolTip('Protected requires verified VPN protection before any torrent starts. '
                             'Unprotected exposes your normal IP and needs explicit confirmation.')
        self.mode.setCurrentIndex(0 if controller.protected_mode() else 1)
        self.mode.currentIndexChanged.connect(self.mode_changed)
        self.mode.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.mode.setMinimumContentsLength(12)
        grid.addWidget(self.mode, 0, 1)
        grid.addWidget(QLabel('Protection method'), 1, 0)
        self.backend_combo = QComboBox()
        self.backend_combo.addItem('RiseupVPN app (isolated, Linux — free)', 'riseup-app')
        self.backend_combo.addItem('WireGuard config + isolated helper (Linux)', 'wireguard')
        self.backend_combo.addItem('PrivadoVPN app (official control, Windows)', 'privado-app')
        self.backend_combo.setToolTip('RiseupVPN runs in an isolated network namespace on Linux. '
                                      'WireGuard uses an imported validated config. '
                                      'PrivadoVPN uses its official local control API on Windows.')
        self.backend_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.backend_combo.setMinimumContentsLength(12)
        backend_index = self.backend_combo.findData(controller.backend())
        self.backend_combo.setCurrentIndex(backend_index if backend_index >= 0 else 0)
        self.backend_combo.currentIndexChanged.connect(self.backend_changed)
        grid.addWidget(self.backend_combo, 1, 1)
        self.failure_label = QLabel('If VPN connection fails')
        grid.addWidget(self.failure_label, 2, 0)
        self.failure_combo = QComboBox()
        self.failure_combo.addItem('Pause downloads and reconnect securely (default)', 'pause')
        if getattr(controller, 'platform', 'linux') == 'windows':
            self.failure_combo.setToolTip('Windows pauses torrents and keeps partial files until protection '
                                          'is restored. Continue-without-VPN is only available with the '
                                          'isolated Linux VPN worker.')
        else:
            self.failure_combo.addItem('Continue downloads without VPN protection', 'continue')
            self.failure_combo.setToolTip('Default: pause torrents and keep partial files until the VPN '
                                          'reconnects securely. The second mode continues downloads '
                                          'without VPN protection after an explicit public-IP-exposure '
                                          'warning and consent, and restores protected mode automatically '
                                          'when the VPN reconnects.')
        self.failure_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.failure_combo.setMinimumContentsLength(12)
        failure_index = self.failure_combo.findData(controller.failure_mode())
        self.failure_combo.setCurrentIndex(failure_index if failure_index >= 0 else 0)
        self.failure_combo.currentIndexChanged.connect(self.failure_mode_changed)
        grid.addWidget(self.failure_combo, 2, 1)
        layout.addLayout(grid)

        self.install_button = QPushButton('Install VPN helper…')
        self.install_button.setAutoDefault(False)
        self.install_button.clicked.connect(self.install_helper)
        self.install_button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        layout.addWidget(self.install_button, 0, Qt.AlignmentFlag.AlignLeft)

        # WireGuard provider section ---------------------------------------
        self.wireguard_group, wg_layout = self._section('WireGuard config')
        self.config_label = QLabel()
        self.config_label.setWordWrap(True)
        self.config_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        wg_layout.addWidget(self.config_label)
        self.proton_confirm = QCheckBox('My Proton plan permits P2P (Plus/Unlimited)')
        self.proton_confirm.setToolTip('Proton Free does not permit P2P. Aevora cannot verify your Proton subscription; '
                                      'confirm only for a paid P2P-capable plan. Proton servers still enforce your plan.')
        self.proton_confirm.toggled.connect(self.proton_toggled)
        wg_layout.addWidget(self.proton_confirm)
        self.import_button = QPushButton('Import WireGuard config…')
        self.import_button.clicked.connect(self.import_config)
        self.remove_button = QPushButton('Remove config')
        self.remove_button.clicked.connect(self.remove_config)
        wg_layout.addWidget(self._button_row([self.import_button, self.remove_button]))
        layout.addWidget(self.wireguard_group)

        # PrivadoVPN provider section --------------------------------------
        self.privado_group, privado_layout = self._section('PrivadoVPN settings')
        self.privado_label = QLabel()
        self.privado_label.setWordWrap(True)
        self.privado_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        privado_layout.addWidget(self.privado_label)
        self.privado_download = QPushButton('PrivadoVPN download / setup page…')
        self.privado_download.clicked.connect(self.open_privado_download)
        self.privado_launch = QPushButton('Launch PrivadoVPN')
        self.privado_launch.clicked.connect(self.launch_privado)
        self.privado_check = QPushButton('Check PrivadoVPN')
        self.privado_check.clicked.connect(self.check_privado)
        privado_layout.addWidget(self._button_row([self.privado_download, self.privado_launch, self.privado_check]))
        port_row = QGridLayout()
        port_row.setColumnStretch(2, 1)
        self.privado_port_label = QLabel('MCP port')
        port_row.addWidget(self.privado_port_label, 0, 0)
        self.privado_port = QSpinBox()
        self.privado_port.setRange(1, 65535)
        self.privado_port.setValue(controller.privado.port())
        self.privado_port.setToolTip('Official PrivadoVPN local MCP server port (default 5801; '
                                     'see PrivadoVPN Settings > Application > MCP Server).')
        self.privado_port.valueChanged.connect(self.privado_port_changed)
        port_row.addWidget(self.privado_port, 0, 1)
        port_row.setColumnStretch(1, 0)
        self.privado_port_note = QLabel('Official local control server. Used only with PrivadoVPN.')
        self.privado_port_note.setWordWrap(True)
        port_row.addWidget(self.privado_port_note, 0, 2)
        privado_layout.addLayout(port_row)
        layout.addWidget(self.privado_group)

        # RiseupVPN provider section ---------------------------------------
        self.riseup_group, riseup_layout = self._section('RiseupVPN settings')
        self.riseup_label = QLabel()
        self.riseup_label.setWordWrap(True)
        self.riseup_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        riseup_layout.addWidget(self.riseup_label)
        self.riseup_download = QPushButton('RiseupVPN download / setup page…')
        self.riseup_download.clicked.connect(self.open_riseup_download)
        self.riseup_launch = QPushButton('Launch RiseupVPN')
        self.riseup_launch.clicked.connect(self.launch_riseup)
        self.riseup_check = QPushButton('Check RiseupVPN')
        self.riseup_check.clicked.connect(self.check_riseup)
        riseup_layout.addWidget(self._button_row([self.riseup_download, self.riseup_launch, self.riseup_check]))
        self.riseup_current_label = QLabel('Connected server: not connected')
        self.riseup_current_label.setWordWrap(True)
        self.riseup_current_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        riseup_layout.addWidget(self.riseup_current_label)
        server_grid = QGridLayout()
        server_grid.setColumnStretch(1, 1)
        server_grid.addWidget(QLabel('Server location'), 0, 0)
        self.riseup_server_combo = QComboBox()
        self.riseup_server_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.riseup_server_combo.setMinimumContentsLength(12)
        server_grid.addWidget(self.riseup_server_combo, 0, 1)
        self.riseup_switch_button = QPushButton('Switch server')
        self.riseup_switch_button.setToolTip('Switch to another allowed RiseupVPN server. Torrents pause briefly and '
                                             'partial downloads are preserved; the isolated VPN kill switch stays active.')
        self.riseup_switch_button.clicked.connect(self.switch_riseup_server)
        server_grid.addWidget(self.riseup_switch_button, 0, 2)
        self.riseup_refresh_button = QPushButton('Discover servers')
        self.riseup_refresh_button.setToolTip('Fetch the current RiseupVPN gateway list. Excluded locations are never offered.')
        self.riseup_refresh_button.clicked.connect(self.refresh_riseup_servers)
        server_grid.addWidget(self.riseup_refresh_button, 0, 3)
        riseup_layout.addLayout(server_grid)
        profile_grid = QGridLayout()
        profile_grid.setColumnStretch(1, 1)
        profile_grid.addWidget(QLabel('Preferred locations'), 0, 0)
        self.riseup_preferred_edit = QLineEdit()
        self.riseup_preferred_edit.setToolTip('Comma-separated locations tried first, in order. Default: Miami, Montreal')
        profile_grid.addWidget(self.riseup_preferred_edit, 0, 1)
        profile_grid.addWidget(QLabel('Excluded locations'), 1, 0)
        self.riseup_excluded_edit = QLineEdit()
        self.riseup_excluded_edit.setToolTip('Comma-separated locations that must never be used. Default: California')
        profile_grid.addWidget(self.riseup_excluded_edit, 1, 1)
        self.riseup_profile_save = QPushButton('Save location profile')
        self.riseup_profile_save.clicked.connect(self.save_riseup_profile)
        profile_grid.addWidget(self.riseup_profile_save, 0, 2, 2, 1)
        riseup_layout.addLayout(profile_grid)
        self.riseup_servers_label = QLabel()
        self.riseup_servers_label.setWordWrap(True)
        self.riseup_servers_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        riseup_layout.addWidget(self.riseup_servers_label)
        if getattr(controller.riseup, 'isolated', False):
            try:
                self.riseup_preferred_edit.setText(', '.join(controller.riseup.profile.preferred()))
                self.riseup_excluded_edit.setText(', '.join(controller.riseup.profile.excluded()))
            except Exception:
                pass
        layout.addWidget(self.riseup_group)

        self.auto_disconnect = QCheckBox('Disconnect VPN after the last torrent finishes')
        self.auto_disconnect.setChecked(controller.auto_disconnect())
        self.auto_disconnect.toggled.connect(self.auto_toggled)
        layout.addWidget(self.auto_disconnect)

        env = detect_proton_environment()
        self.note_group, note_layout = self._section('How protection works')
        self.note = QLabel(
            ('Windows controls the installed PrivadoVPN app through its official local MCP server. Torrent traffic is bound to the PrivadoVPN adapter only; this is not a kernel firewall or OS kill switch. ' if os.name == 'nt' else '')
            + ('Proton VPN app detected (left untouched). Proton Free does not allow P2P; paid P2P plans can use a WireGuard config. ' if env['installed'] else '')
            + 'On Linux, RiseupVPN runs inside a separate network namespace with its own nftables kill switch and tunnel-bound torrent worker. The host route and host firewall do not change. Torrents start only after the tunnel and worker are verified. There is no silent host-wide fallback. '
            'Validated WireGuard configs (Proton paid P2P, hide.me, PrivadoVPN, Mullvad, IVPN, AirVPN and others) run in a kill-switched worker. '
            'Aevora does not bundle RiseupVPN, read credentials or control your browser VPN. PreUp/PostUp hooks and arbitrary commands are rejected. See VPN.md.')
        self.note.setWordWrap(True)
        self.note.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        note_layout.addWidget(self.note)
        layout.addWidget(self.note_group)

        self.controller.state_changed.connect(self.refresh)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(1000)
        self.refresh()

    def _tick(self):
        self.controller.poll_status()
        self.refresh()

    def refresh(self, *_):
        c = self.controller
        summary = None
        try:
            summary = c.manager.summary()
        except Exception:
            summary = None
        if summary:
            extra = ''
            if summary['provider_hint'] == 'proton':
                extra = ' • Proton VPN plan: ' + ('P2P plan confirmed' if c.manager.default_proton_confirmed()
                        else 'Free/unverified — blocked' if not summary['proton_free_hint'] else 'Free — P2P not allowed')
            provider_label = summary.get('provider_label') or ('Proton VPN' if summary['provider_hint'] == 'proton' else 'Compatible provider')
            self.config_label.setText('Config: ' + (summary['endpoint'] or 'WireGuard') + ':%d' %
                                      summary['endpoint_port'] + ' • ' + provider_label + extra +
                                      ('' if c.manager.stored_securely() else ' • kept for this session only (no OS credential store)') +
                                      ('\n' + summary.get('provider_note', '') if summary.get('provider_note') else ''))
        else:
            self.config_label.setText('No WireGuard config imported.')
        proton = bool(summary and summary['provider_hint'] == 'proton')
        self.proton_confirm.setEnabled(proton)
        if not proton and self.proton_confirm.isChecked():
            self.proton_confirm.blockSignals(True)
            self.proton_confirm.setChecked(False)
            self.proton_confirm.blockSignals(False)
        elif proton:
            self.proton_confirm.blockSignals(True)
            self.proton_confirm.setChecked(c.manager.default_proton_confirmed())
            self.proton_confirm.blockSignals(False)
        backend = c.backend()
        combo_index = self.backend_combo.findData(backend)
        if combo_index >= 0 and self.backend_combo.currentIndex() != combo_index:
            self.backend_combo.blockSignals(True)
            self.backend_combo.setCurrentIndex(combo_index)
            self.backend_combo.blockSignals(False)
        self._sync_failure_combo()
        is_privado = backend == 'privado-app'
        is_riseup = backend == 'riseup-app'
        is_app = is_privado or is_riseup
        isolated_riseup = is_riseup and bool(getattr(c.riseup, 'isolated', False))
        self.failure_label.setVisible(isolated_riseup)
        self.failure_combo.setVisible(isolated_riseup)
        self.failure_combo.setEnabled(isolated_riseup)
        self.import_button.setVisible(not is_app)
        self.remove_button.setVisible(not is_app)
        installed = c.helper_installed()
        riseup_installed = c.riseup_helper_installed()
        riseup_outdated = c.riseup_helper_outdated()
        if is_riseup:
            self.install_button.setText('Upgrade Riseup helper…' if riseup_outdated else 'Install Riseup helper…')
            self.install_button.setVisible((not riseup_installed or riseup_outdated) and c.platform == 'linux')
            self.install_button.setEnabled((not riseup_installed or riseup_outdated) and c.platform == 'linux')
        else:
            self.install_button.setText('Install VPN helper…')
            self.install_button.setVisible(not installed and not is_app)
            self.install_button.setEnabled(not installed and not is_app)
        self.proton_confirm.setVisible(proton and not is_app)
        self.wireguard_group.setVisible(not is_app)
        self.privado_group.setVisible(is_privado)
        self.riseup_group.setVisible(is_riseup)
        if is_privado:
            self.config_label.setVisible(False)
            info = c.privado.detect()
            if not info.get('app_supported'):
                text = 'PrivadoVPN app protection is not available on this platform. ' + info.get('note', '')
            elif info.get('installed'):
                text = ('PrivadoVPN app: installed at %s. %s' % (info.get('path', ''), info.get('note', '')))
            else:
                text = ('PrivadoVPN app: not installed. %s Official page: %s' %
                        (info.get('note', ''), info.get('download_url', '')))
            text += (' Not yet live-verified in this build: confirm the VPN IP and adapter after connecting.')
            self.privado_label.setText(text)
            self.privado_label.setVisible(True)
            self.privado_download.setVisible(True)
            self.privado_launch.setVisible(bool(info.get('installed')))
            self.privado_launch.setEnabled(bool(info.get('installed')))
            self.privado_check.setVisible(True)
            self.privado_port_label.setVisible(True)
            self.privado_port_note.setVisible(True)
            self.privado_port.setVisible(True)
            self.privado_port.setEnabled(c.active_backend != 'privado-app')
        else:
            self.privado_label.setVisible(False)
            self.privado_download.setVisible(False)
            self.privado_launch.setVisible(False)
            self.privado_check.setVisible(False)
            self.privado_port_label.setVisible(False)
            self.privado_port_note.setVisible(False)
            self.privado_port.setVisible(False)
        if is_riseup:
            self.config_label.setVisible(False)
            info = c.riseup.detect()
            if not info.get('app_supported'):
                text = 'RiseupVPN app protection is not available on this platform. ' + info.get('note', '')
            elif info.get('installed'):
                text = ('RiseupVPN app: installed at %s. %s' % (info.get('path', ''), info.get('note', '')))
            else:
                text = ('RiseupVPN app: not installed. %s Official page: %s' %
                        (info.get('note', ''), info.get('download_url', '')))
            if getattr(c.riseup, 'isolated', False):
                if info.get('installed') and info.get('isolated_helper_outdated'):
                    text += (' Isolated helper: outdated. Choose Upgrade Riseup helper… (one administrator '
                             'approval) to match this build. Aevora will not fall back to host-wide VPN protection.')
                elif info.get('installed') and not info.get('isolated_helper_installed'):
                    text += (' Isolated helper: NOT installed. Choose Install Riseup helper… (one administrator '
                             'approval). Aevora will not fall back to host-wide VPN protection.')
                elif info.get('installed'):
                    text += (' Isolated helper: installed. Torrents run only inside a dedicated network '
                             'namespace with its own kill switch; host route and host firewall stay unchanged.')
                else:
                    text += (' After installing RiseupVPN, install the isolated helper and start protection '
                             'again. Host-wide RiseupVPN mode is not used.')
            else:
                text += (' Not yet live-verified in this build: confirm the RiseupVPN route and its '
                         'firewall/kill switch after connecting.')
            self.riseup_label.setText(text)
            self.riseup_label.setVisible(True)
            self.riseup_download.setVisible(True)
            show_launch = bool(info.get('installed')) and not bool(getattr(c.riseup, 'isolated', False))
            self.riseup_launch.setVisible(show_launch)
            self.riseup_launch.setEnabled(show_launch and not bool(info.get('running')))
            self.riseup_check.setVisible(True)
            isolated = bool(getattr(c.riseup, 'isolated', False))
            for widget in (self.riseup_current_label, self.riseup_server_combo,
                           self.riseup_switch_button, self.riseup_refresh_button,
                           self.riseup_preferred_edit, self.riseup_excluded_edit,
                           self.riseup_profile_save, self.riseup_servers_label):
                widget.setVisible(isolated)
            if isolated:
                self._refresh_riseup_server_widgets()
        else:
            if not is_privado:
                self.config_label.setVisible(True)
            self.riseup_label.setVisible(False)
            self.riseup_download.setVisible(False)
            self.riseup_launch.setVisible(False)
            self.riseup_check.setVisible(False)
            for widget in (self.riseup_current_label, self.riseup_server_combo,
                           self.riseup_switch_button, self.riseup_refresh_button,
                           self.riseup_preferred_edit, self.riseup_excluded_edit,
                           self.riseup_profile_save, self.riseup_servers_label):
                widget.setVisible(False)
        if not c.protected_mode():
            text = ('UNPROTECTED MODE: torrents use your normal connection and expose your IP. '
                    'You explicitly disabled VPN protection.')
            color = '#ffb4a8'
        elif c.state == 'PROTECTED':
            text = 'PROTECTED: ' + c.message
            color = '#9ff0c0'
        elif c.state == 'RECONNECTING' and c.failure_mode() == 'continue':
            text = ('RECONNECTING — UNPROTECTED: VPN protection is lost. Downloads continue without '
                    'VPN protection and your public IP is exposed until the VPN reconnects. ' + c.message)
            color = '#ffb4a8'
        elif c.state in ('RECONNECTING', 'AUTH_FAILED', 'ERROR'):
            text = c.state.replace('_', ' ') + ': ' + c.message
            color = '#ffcf8a'
        elif c.state in ('CONNECTING', 'STARTING', 'SWITCHING'):
            text = c.message or 'Connecting…'
            color = '#cfe6ff'
        elif backend == 'privado-app':
            text = 'Protection off. ' + (c.message if c.message and c.state != 'OFF' else
                   'PrivadoVPN app protection is selected. Torrents will launch PrivadoVPN and connect automatically.')
            color = '#dce9f1'
        elif backend == 'riseup-app':
            text = 'Protection off. ' + (c.message if c.message and c.state != 'OFF' else
                   ('Isolated RiseupVPN protection is selected. Torrents will start the official RiseupVPN app inside a dedicated network namespace; the host route and host firewall stay unchanged.'
                    if getattr(c.riseup, 'isolated', False) else
                    'RiseupVPN app protection is selected. Torrents will launch RiseupVPN and connect automatically; RiseupVPN may ask for administrator approval for its firewall.'))
            color = '#dce9f1'
        else:
            text = 'Protection off. ' + (c.message if c.message and c.state != 'OFF' else
                   'Torrents will connect automatically when started.' if summary else
                   'Import a WireGuard config to enable protected torrents.')
            color = '#dce9f1'
        self.status_label.setText(text)
        self.status_label.setStyleSheet('QLabel{color:%s;font-weight:700;font-size:14px;}' % color)
        if not c.protected_mode():
            short = 'Unprotected — torrents use your normal IP'
        elif c.state == 'PROTECTED':
            if backend == 'privado-app':
                short = 'Protected — PrivadoVPN app connected; torrents bound to its adapter (not an OS kill switch)'
            else:
                short = 'Protected — VPN and kill switch active'
        elif c.state == 'RECONNECTING' and c.failure_mode() == 'continue':
            short = 'Unprotected — VPN lost; downloads continue unprotected (public IP exposed)'
        elif c.state in ('RECONNECTING', 'AUTH_FAILED', 'ERROR'):
            short = c.state.replace('_', ' ').title() + ' — ' + (c.message or 'attention needed')
        elif c.state in ('CONNECTING', 'STARTING', 'SWITCHING'):
            short = c.message or 'Connecting…'
        elif backend == 'riseup-app':
            short = 'Protection off — isolated RiseupVPN selected'
        elif backend == 'privado-app':
            short = 'Protection off — PrivadoVPN selected'
        else:
            short = 'Protection off — ' + ('WireGuard config ready' if summary else 'no WireGuard config')
        self.summary_changed.emit(short, color)

    def _refresh_riseup_server_widgets(self):
        c = self.controller
        isolated = bool(getattr(c.riseup, 'isolated', False))
        if not isolated:
            return
        try:
            rows = c.riseup_locations()
        except Exception:
            rows = []
        names = [row['location'] for row in rows]
        if not names:
            try:
                preferred = list(c.riseup.profile.preferred())
            except Exception:
                preferred = ['Miami', 'Montreal']
            names = preferred or ['Miami', 'Montreal']
        current = self.riseup_server_combo.currentText()
        if [self.riseup_server_combo.itemText(i) for i in range(self.riseup_server_combo.count())] != names:
            self.riseup_server_combo.blockSignals(True)
            self.riseup_server_combo.clear()
            for name in names:
                self.riseup_server_combo.addItem(name)
            idx = self.riseup_server_combo.findText(current)
            if idx >= 0:
                self.riseup_server_combo.setCurrentIndex(idx)
            self.riseup_server_combo.blockSignals(False)
        st = c.status or {}
        location = st.get('location') or ''
        host = st.get('server') or st.get('gateway_host') or ''
        ip = st.get('gateway_ip') or ''
        if c.state == 'PROTECTED' and (location or host):
            detail = location or 'Unknown location'
            if host:
                detail += ' — ' + host + ((' (' + ip + ')') if ip else '')
            self.riseup_current_label.setText('Connected server: ' + detail)
        elif c.state == 'SWITCHING':
            self.riseup_current_label.setText('Switching server inside the isolated VPN namespace; torrents paused and partial files kept.')
        elif c.state in ('CONNECTING', 'STARTING', 'RECONNECTING'):
            self.riseup_current_label.setText(c.message or 'Connecting to an allowed RiseupVPN server…')
        else:
            self.riseup_current_label.setText('Connected server: not connected')
        try:
            preferred = ', '.join(c.riseup.profile.preferred()) or '(none)'
            excluded = ', '.join(c.riseup.profile.excluded()) or '(none)'
            reliable = c.riseup.profile.memory_summary()
            reliable_text = ', '.join('%s (%d)' % (name, count) for name, count, _ts in reliable[:5])
            allowed = ', '.join(row['location'] for row in rows) if rows else 'not discovered yet'
            text = ('Location profile: preferred %s; excluded %s. Allowed now: %s. Reliable servers remembered locally: %s.'
                    % (preferred, excluded, allowed, reliable_text or 'none yet'))
            if c.message and c.state not in ('OFF', 'PROTECTED'):
                text += '\n' + c.message
            self.riseup_servers_label.setText(text)
        except Exception:
            pass

    def switch_riseup_server(self):
        c = self.controller
        location = self.riseup_server_combo.currentText().strip()
        if not location:
            return
        if not c.riseup_switch_location(location):
            QMessageBox.information(self, 'RiseupVPN server', c.riseup._message or
                                    'That location is excluded or not available.')
        self.refresh()

    def refresh_riseup_servers(self):
        c = self.controller
        try:
            c.riseup_locations(refresh=True)
        except Exception as exc:
            QMessageBox.warning(self, 'RiseupVPN servers', 'Could not discover RiseupVPN gateways: ' + str(exc)[:200])
        self.refresh()

    def save_riseup_profile(self):
        c = self.controller
        try:
            c.riseup_set_location_profile(self.riseup_preferred_edit.text(),
                                          self.riseup_excluded_edit.text())
        except ValueError as exc:
            QMessageBox.warning(self, 'VPN location profile', str(exc))
        except Exception as exc:
            QMessageBox.warning(self, 'VPN location profile', 'Could not save the location profile: ' + str(exc)[:200])
        self.refresh()

    def _sync_failure_combo(self):
        value = self.controller.failure_mode()
        index = self.failure_combo.findData(value)
        if index >= 0 and self.failure_combo.currentIndex() != index:
            self.failure_combo.blockSignals(True)
            self.failure_combo.setCurrentIndex(index)
            self.failure_combo.blockSignals(False)

    def failure_mode_changed(self, index):
        mode = self.failure_combo.itemData(index)
        c = self.controller
        if mode not in ('pause', 'continue') or mode == c.failure_mode():
            return
        if mode == 'continue':
            answer = QMessageBox.warning(
                self, 'Allow downloads without VPN protection?',
                'Public IP exposure warning\n\n'
                'If the VPN connection fails or drops, Aevora will continue current torrent '
                'downloads without VPN protection until the VPN reconnects. Peers, trackers and '
                'other parties will see your real public IP address, and torrent traffic will use '
                'your normal internet connection outside the VPN kill switch.\n\n'
                'Aevora will automatically move downloads back to protected mode and the isolated '
                'VPN kill switch when the VPN reconnects. Partial files are preserved.\n\n'
                'Select Yes only if you explicitly consent to unprotected downloading.',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel)
            if answer != QMessageBox.StandardButton.Yes:
                self._sync_failure_combo()
                return
            try:
                c.set_failure_mode('continue', confirmed=True)
            except VpnError as exc:
                QMessageBox.warning(self, 'VPN failure mode', str(exc))
                self._sync_failure_combo()
                return
        else:
            c.set_failure_mode('pause')
        self.refresh()

    def mode_changed(self, index):
        protected = bool(self.mode.itemData(index))
        c = self.controller
        if not protected:
            answer = QMessageBox.question(self, 'Disable VPN protection?',
                'Unprotected mode lets torrents use your normal network connection. '
                'Peers and trackers can see your IP address. Only continue if you explicitly '
                'want unprotected downloads.\n\nYou can re-enable Protected mode at any time.',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel)
            if answer != QMessageBox.StandardButton.Yes:
                self.mode.blockSignals(True)
                self.mode.setCurrentIndex(0)
                self.mode.blockSignals(False)
                return
            c.settings.setValue('vpn/unprotected', True)
            c.settings.sync()
            if (c.process is not None or c.active_backend in ('privado-app', 'riseup-app') or
                    c.privado.is_active() or c.riseup.is_active() or c.riseup.is_owned()):
                c.disconnect()
        else:
            c.settings.setValue('vpn/unprotected', False)
            c.settings.sync()
        self.refresh()

    def backend_changed(self, index):
        c = self.controller
        value = self.backend_combo.itemData(index)
        if value not in ('wireguard', 'privado-app', 'riseup-app') or value == c.backend():
            return
        if (c.process is not None or c.active_backend in ('privado-app', 'riseup-app') or
                c.privado.is_active() or c.riseup.is_active() or c.riseup.is_owned()):
            answer = QMessageBox.question(self, 'Change protection method?',
                'Changing the protection method stops the current torrent VPN protection. '
                'Active torrents will be paused or stopped. A PrivadoVPN or RiseupVPN session you '
                'started yourself is left connected. Continue?',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel)
            if answer != QMessageBox.StandardButton.Yes:
                self.backend_combo.blockSignals(True)
                self.backend_combo.setCurrentIndex(self.backend_combo.findData(c.backend()))
                self.backend_combo.blockSignals(False)
                return
            c.disconnect()
        c.set_backend(value)
        self.refresh()

    def open_riseup_download(self):
        info = self.controller.riseup.detect()
        url = info.get('download_url') or riseup_download_url(self.controller.platform)
        try:
            from PyQt6.QtGui import QDesktopServices
            from PyQt6.QtCore import QUrl
            QDesktopServices.openUrl(QUrl(url))
        except Exception:
            pass
        self.refresh()

    def launch_riseup(self):
        if getattr(self.controller.riseup, 'isolated', False):
            QMessageBox.information(self, 'RiseupVPN',
                'The isolated method starts RiseupVPN automatically inside Aevora\'s network namespace '
                'when protected torrents start. It does not launch a host-wide RiseupVPN session.')
            return
        if self.controller.riseup.launch():
            self.refresh()
        else:
            info = self.controller.riseup.detect(force=True)
            if info.get('running'):
                QMessageBox.information(self, 'RiseupVPN',
                    'RiseupVPN is already running without Aevora control. Quit RiseupVPN, then '
                    'start torrent protection again so Aevora can launch it with its official '
                    'local control API.')
            else:
                QMessageBox.information(self, 'RiseupVPN',
                    'RiseupVPN is not installed or could not be launched. Use the official download '
                    'page button to install it.')
            self.refresh()

    def check_riseup(self):
        self.controller.riseup.detect(force=True)
        self.refresh()

    def open_privado_download(self):
        info = self.controller.privado.detect()
        url = info.get('download_url') or official_download_url(self.controller.platform)
        try:
            from PyQt6.QtGui import QDesktopServices
            from PyQt6.QtCore import QUrl
            QDesktopServices.openUrl(QUrl(url))
        except Exception:
            pass
        self.refresh()

    def launch_privado(self):
        if self.controller.privado.launch():
            self.refresh()
        else:
            QMessageBox.information(self, 'PrivadoVPN',
                'PrivadoVPN is not installed or could not be launched. Use the official download '
                'page button to install it.')

    def check_privado(self):
        self.controller.privado.detect(force=True)
        self.refresh()

    def privado_port_changed(self, value):
        self.controller.privado.set_port(value)
        self.refresh()

    def proton_toggled(self, on):
        self.controller.manager.set_proton_confirmed(on)
        self.refresh()

    def auto_toggled(self, on):
        self.controller.settings.setValue('vpn/autoDisconnect', bool(on))
        self.controller.settings.sync()

    def import_config(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Import WireGuard config', '',
                                              'WireGuard config (*.conf);;All files (*)')
        if not path:
            return
        try:
            if os.path.getsize(path) > MAX_CONFIG:
                raise ConfigError('Configuration file is too large.')
            with open(path, 'r', encoding='utf-8') as src:
                text = src.read(MAX_CONFIG + 1)
            summary = parse_config(text)
            state, allowed, message = proton_plan_state(summary, False)
            if state == 'free':
                QMessageBox.warning(self, 'Proton VPN Free', message)
                return
            if state == 'unverified':
                QMessageBox.information(self, 'Proton VPN plan check',
                    'A Proton config was imported, but torrent protection stays blocked until you '
                    'tick the Proton paid-plan confirmation below.\n\n' + message)
            if self.controller.manager.load_text():
                if QMessageBox.question(self, 'Replace VPN config?',
                    'Replace the currently imported WireGuard config?') != QMessageBox.StandardButton.Yes:
                    return
            self.controller.manager.import_text(text)
            self.controller.manager.set_proton_confirmed(False)
            if self.controller.manager.stored_securely():
                QMessageBox.information(self, 'VPN config imported',
                    'WireGuard config imported and stored in the system credential store.\n\n'
                    'Provider: ' + (summary.get('provider_label') or ('Proton VPN' if summary['provider_hint'] == 'proton' else 'Compatible provider')) +
                    '\nTunnel IPv4: ' + summary['tunnel_ipv4'] +
                    '\nEndpoint: ' + summary['endpoint'] + ':' + str(summary['endpoint_port']) +
                    '\n\nAevora validates the file, rejects hooks/unknown options and never shows the private key.')
            else:
                QMessageBox.warning(self, 'VPN config imported for this session only',
                    'No secure system credential store is available, so the WireGuard config is kept '
                    'only in memory for this session. It will not be written to disk. Set up Secret Service '
                    '(GNOME Keyring/KWallet) or DPAPI to save it securely.')
        except (OSError, ConfigError) as exc:
            QMessageBox.warning(self, 'Cannot import WireGuard config', str(exc)[:300])
        self.refresh()

    def remove_config(self):
        if self.controller.manager.load_text():
            if QMessageBox.question(self, 'Remove WireGuard config?',
                'Remove the saved WireGuard config? Active torrents are not affected until you disconnect.') != QMessageBox.StandardButton.Yes:
                return
            self.controller.manager.remove()
        self.refresh()

    def install_helper(self):
        if self.controller.backend() == 'riseup-app':
            ok = self.controller.install_riseup_helper(self)
        else:
            ok = self.controller.install_helper(self)
        if ok:
            self.refresh()

    def shutdown(self):
        self.timer.stop()
        if hasattr(self, 'controller'):
            pass
