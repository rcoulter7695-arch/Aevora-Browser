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
from PyQt6.QtCore import QObject, QSettings, QTimer, Qt, pyqtSignal
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QGroupBox, QHBoxLayout,
    QLabel, QMessageBox, QPushButton, QVBoxLayout, QWidget)

MAX_CONFIG = 65536
HELPER_INSTALLED = '/usr/local/libexec/aevora-vpn-helper'
WORKER_INSTALLED = '/usr/local/libexec/aevora-vpn-worker.py'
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
                 start_timeout=35.0, privilege_prefix=None):
        super().__init__(parent)
        self.settings = settings or QSettings('Aegis', 'Browser')
        self.manager = VpnConfigManager(store, self.settings)
        self.helper_path = helper_path or HELPER_INSTALLED
        self.worker_script = worker_script or WORKER_INSTALLED
        self.app_dir = app_dir or _find_app_dir()
        self.start_timeout = start_timeout
        self.confirm_callback = confirm
        self.launch_callback = launch
        self.privilege_prefix = ['pkexec'] if privilege_prefix is None else list(privilege_prefix)
        self.process = None
        self.runtime_dir = None
        self.control_socket = None
        self.worker_socket = None
        self.state = 'OFF'
        self.message = 'VPN protection is off.'
        self.status = {}
        self._approved = False
        self._lost_ids = []

    def protected_mode(self):
        return not self.settings.value('vpn/unprotected', False, type=bool)

    def auto_disconnect(self):
        return self.settings.value('vpn/autoDisconnect', True, type=bool)

    def helper_installed(self):
        return Path(self.helper_path).is_file() and os.access(self.helper_path, os.X_OK) and Path(self.worker_script).is_file()

    def install_script(self):
        here = Path(__file__).resolve().parent
        for candidate in (here / 'vpn' / 'install-aevora-vpn.sh',
                          here.parent / 'vpn' / 'install-aevora-vpn.sh'):
            if candidate.is_file():
                return candidate
        return None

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

    def install_helper(self, parent=None):
        if os.name == 'nt':
            QMessageBox.information(parent, 'VPN helper',
                'Torrent VPN protection uses a Linux WireGuard network-namespace helper in RC16. '
                'Windows users can still use explicit Unprotected mode; no helper was installed.')
            return False
        script = self.install_script()
        if script is None or not self.helper_installed() and not script.is_file():
            QMessageBox.warning(parent, 'VPN helper', 'The VPN helper installer is not available in this build.')
            return False
        text = ('Install the Aevora VPN helper?\n\n'
                'This copies two root-owned files to /usr/local/libexec:\n'
                '• aevora-vpn-helper (network setup, firewall and teardown)\n'
                '• aevora-vpn-worker.py (torrent worker)\n\n'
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
        try:
            result = subprocess.run(['pkexec', 'bash', str(script)], timeout=300)
        except Exception as exc:
            QMessageBox.warning(parent, 'VPN helper', 'Helper installation failed: ' + str(exc)[:180])
            return False
        if result.returncode != 0:
            QMessageBox.warning(parent, 'VPN helper', 'Helper installation did not finish (code %d).' % result.returncode)
            return False
        QMessageBox.information(parent, 'VPN helper', 'The VPN helper was installed.')
        return True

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

    def poll_status(self):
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

    def ensure_protected(self, parent=None, wait=True):
        if not self.protected_mode():
            return 'UNPROTECTED'
        text, summary = self._check_config_plan()
        if os.name == 'nt':
            raise VpnError('Torrent VPN protection currently requires the Linux WireGuard helper. '
                           'Torrents were not started. Finish or cancel active torrents, then choose '
                           'explicit Unprotected mode if you want normal torrent downloads on Windows.')
        if self.process is not None and self.process.poll() is None:
            if self.poll_status() == 'PROTECTED' and self.worker_socket and os.path.exists(self.worker_socket):
                return 'PROTECTED'
        if not self.helper_installed():
            raise VpnError('The VPN helper is not installed. Open Downloads → VPN protection and choose '
                           '"Install VPN helper…". Torrents will not start without protection.')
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
                '--worker-socket', self.worker_socket, '--worker-python', sys.executable,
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

    def disconnect(self):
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
        self.disconnect()


class VpnPanel(QGroupBox):
    def __init__(self, controller, parent=None):
        super().__init__('Torrent VPN protection', parent)
        self.controller = controller
        layout = QVBoxLayout(self)
        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)
        row = QHBoxLayout()
        row.addWidget(QLabel('Torrent mode'))
        self.mode = QComboBox()
        self.mode.addItem('Protected — VPN required (recommended)', True)
        self.mode.addItem('Unprotected — explicit, uses normal IP', False)
        self.mode.setCurrentIndex(0 if controller.protected_mode() else 1)
        self.mode.currentIndexChanged.connect(self.mode_changed)
        row.addWidget(self.mode, 1)
        layout.addLayout(row)
        self.config_label = QLabel()
        self.config_label.setWordWrap(True)
        layout.addWidget(self.config_label)
        buttons = QHBoxLayout()
        self.import_button = QPushButton('Import WireGuard config…')
        self.import_button.clicked.connect(self.import_config)
        self.remove_button = QPushButton('Remove config')
        self.remove_button.clicked.connect(self.remove_config)
        self.install_button = QPushButton('Install VPN helper…')
        self.install_button.clicked.connect(self.install_helper)
        buttons.addWidget(self.import_button)
        buttons.addWidget(self.remove_button)
        buttons.addWidget(self.install_button)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        self.proton_confirm = QCheckBox('My Proton plan permits P2P (Plus/Unlimited)')
        self.proton_confirm.setToolTip('Proton Free does not permit P2P. Aevora cannot verify your Proton subscription; '
                                      'confirm only for a paid P2P-capable plan. Proton servers still enforce your plan.')
        self.proton_confirm.toggled.connect(self.proton_toggled)
        layout.addWidget(self.proton_confirm)
        self.auto_disconnect = QCheckBox('Disconnect VPN after the last torrent finishes')
        self.auto_disconnect.setChecked(controller.auto_disconnect())
        self.auto_disconnect.toggled.connect(self.auto_toggled)
        layout.addWidget(self.auto_disconnect)
        env = detect_proton_environment()
        self.note = QLabel(
            ('Torrent VPN protection is Linux-only in RC16; on this platform choose explicit Unprotected mode for torrents. ' if os.name == 'nt' else '')
            + ('Proton VPN app detected (left untouched). Proton Free does not allow P2P/torrents; '
             'paid P2P plans can use a compatible WireGuard config. ' if env['installed'] else '')
            + 'Provider-independent: validated WireGuard configs from Proton (paid P2P), hide.me, '
            'PrivadoVPN, Mullvad, IVPN, AirVPN and other compatible providers are accepted. '
            'Free-plan review (2026-12-28): Proton Free blocks P2P; hide.me Free uses app-only dynamic '
            'WireGuard and static configs are Premium (free P2P reported blocked); PrivadoVPN manual '
            'configs are Premium-only and free P2P is not officially confirmed; Windscribe Free blocks P2P. '
            'No free provider currently offers an official free WireGuard config with confirmed P2P, so '
            'Aevora does not bundle one. OpenVPN is not supported in RC16 (see VPN.md). '
            'PreUp/PostUp hooks and arbitrary commands are rejected. Torrents run in a separate '
            'worker inside a kill-switched network namespace; IPv6 is disabled there. '
            'The browser is not routed through the VPN.')
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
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
        installed = c.helper_installed()
        self.install_button.setVisible(not installed)
        self.install_button.setEnabled(not installed)
        self.proton_confirm.setVisible(proton)
        if not c.protected_mode():
            text = ('UNPROTECTED MODE: torrents use your normal connection and expose your IP. '
                    'You explicitly disabled VPN protection.')
            color = '#ffb4a8'
        elif c.state == 'PROTECTED':
            text = 'PROTECTED: ' + c.message
            color = '#9ff0c0'
        elif c.state in ('RECONNECTING', 'AUTH_FAILED', 'ERROR'):
            text = c.state.replace('_', ' ') + ': ' + c.message
            color = '#ffcf8a'
        elif c.state in ('CONNECTING', 'STARTING'):
            text = c.message or 'Connecting…'
            color = '#cfe6ff'
        else:
            text = 'Protection off. ' + (c.message if c.message and c.state != 'OFF' else
                   'Torrents will connect automatically when started.' if summary else
                   'Import a WireGuard config to enable protected torrents.')
            color = '#dce9f1'
        self.status_label.setText(text)
        self.status_label.setStyleSheet('QLabel{color:%s;font-weight:600;}' % color)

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
            if c.process is not None:
                c.disconnect()
        else:
            c.settings.setValue('vpn/unprotected', False)
            c.settings.sync()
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
        if self.controller.install_helper(self):
            self.refresh()

    def shutdown(self):
        self.timer.stop()
        if hasattr(self, 'controller'):
            pass
