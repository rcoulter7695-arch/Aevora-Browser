#!/usr/bin/env python3
# Copyright © 2026 Randall Coulter — GPL-3.0
"""Privileged network helper for Aevora torrent VPN protection.

Install root-owned as /usr/local/libexec/aevora-vpn-helper.  It only
accepts a strictly validated WireGuard configuration, never runs a shell,
uses fixed interface/netns names, and accepts only status/down/reconnect
requests on its root-decided control socket.

Network design: a dedicated network namespace (aevora-torrents) holds the
WireGuard interface (aevwg0), the torrent worker and an nftables output
kill switch.  A veth pair connects it to the host; host nftables rules
only forward/NAT encrypted WireGuard UDP for the single validated endpoint.
IPv6 is disabled in the torrent namespace.  The browser stays in the host
namespace and is not routed through the tunnel.
"""
import argparse, base64, ipaddress, json, os, re, shutil, signal, socket, stat
import struct, subprocess, sys, tempfile, time
from pathlib import Path

MAX_CONFIG = 65536
NETNS = 'aevora-torrents'
IFACE = 'aevwg0'
VETH_HOST = 'aevvh0'
VETH_NS = 'aevvn0'
HOST_ADDR = '10.213.255.1/30'
NS_ADDR = '10.213.255.2/30'
NS_GW = '10.213.255.1'
RUN_DIR = Path('/run/aevora-vpn')
NETNS_DIR = Path('/var/run/netns')
ETC_NETNS = Path('/etc/netns') / NETNS
MARKER = RUN_DIR / 'active'
WG_CONF = RUN_DIR / 'wg.conf'
HOST_RULES = RUN_DIR / 'host.nft'
GUARD_RULES = RUN_DIR / 'guard.nft'
IP_FORWARD_OLD = RUN_DIR / 'ip_forward_old'
PEER_KEEPALIVE = 25
MAX_HANDSHAKE_AGE = 240
AUTH_TIMEOUT = 30

INTERFACE_KEYS = ['PrivateKey', 'Address', 'DNS', 'MTU', 'ListenPort']
PEER_KEYS = ['PublicKey', 'PresharedKey', 'AllowedIPs', 'Endpoint', 'PersistentKeepalive']
HOSTNAME_RE = re.compile(
    r'^(?=.{1,253}$)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)*'
    r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$')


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


def parse_wireguard(text):
    """Validate a single-peer WireGuard config; reject hooks and unknown keys."""
    if not isinstance(text, str):
        raise ConfigError('Configuration must be text.')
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
        key = key.strip()
        value = value.strip()
        if current is None or not key or not value:
            raise ConfigError('Configuration option is outside a section or empty.')
        allowed = INTERFACE_KEYS if current == 'Interface' else PEER_KEYS
        canonical = {k.lower(): k for k in allowed}.get(key.lower())
        if canonical is None:
            raise ConfigError('Unsupported option %s in [%s].' % (key[:32], current))
        if canonical in sections[current]:
            raise ConfigError('Duplicate option %s.' % canonical)
        sections[current][canonical] = value
    if 'Interface' not in sections or 'Peer' not in sections:
        raise ConfigError('A WireGuard configuration needs [Interface] and [Peer].')
    i = sections['Interface']
    p = sections['Peer']
    if 'PrivateKey' not in i or 'Address' not in i:
        raise ConfigError('Interface needs PrivateKey and Address.')
    private_key = _key(i['PrivateKey'], 'PrivateKey')
    addresses = []
    for part in i['Address'].split(','):
        part = part.strip()
        if '/' not in part or any(c.isspace() for c in part):
            raise ConfigError('Address must be an IP address with prefix.')
        try:
            iface = ipaddress.ip_interface(part)
        except ValueError:
            raise ConfigError('Address contains an invalid IP address.')
        ip = iface.ip
        if ip.is_loopback or ip.is_multicast or ip.is_unspecified:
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
            dns.append(ip)
        if len(dns) > 4:
            raise ConfigError('Too many DNS servers.')
    mtu = 1420
    if 'MTU' in i:
        if not re.fullmatch(r'\d{1,5}', i['MTU']):
            raise ConfigError('MTU must be a number between 1280 and 1500.')
        mtu = int(i['MTU'])
        if not 1280 <= mtu <= 1500:
            raise ConfigError('MTU must be between 1280 and 1500.')
    listen_port = None
    if 'ListenPort' in i:
        if not re.fullmatch(r'\d{1,5}', i['ListenPort']):
            raise ConfigError('ListenPort must be a number between 1 and 65535.')
        listen_port = int(i['ListenPort'])
        if not 1 <= listen_port <= 65535:
            raise ConfigError('ListenPort must be between 1 and 65535.')
    if 'PublicKey' not in p or 'AllowedIPs' not in p or 'Endpoint' not in p:
        raise ConfigError('Peer needs PublicKey, AllowedIPs and Endpoint.')
    public_key = _key(p['PublicKey'], 'PublicKey')
    preshared = _key(p['PresharedKey'], 'PresharedKey') if 'PresharedKey' in p else None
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
    if not re.fullmatch(r'\d{1,5}', port_s):
        raise ConfigError('Endpoint port is invalid.')
    endpoint_port = int(port_s)
    if not 1 <= endpoint_port <= 65535:
        raise ConfigError('Endpoint port must be between 1 and 65535.')
    keepalive = PEER_KEEPALIVE
    if 'PersistentKeepalive' in p:
        if not re.fullmatch(r'\d{1,5}', p['PersistentKeepalive']):
            raise ConfigError('PersistentKeepalive must be 0-65535.')
        keepalive = int(p['PersistentKeepalive'])
        if not 0 <= keepalive <= 65535:
            raise ConfigError('PersistentKeepalive must be 0-65535.')
    cfg = {
        'private_key': private_key,
        'addresses': [str(a) for a in addresses],
        'tunnel_ipv4': next(str(a.ip) for a in addresses if a.version == 4),
        'dns': [str(ip) for ip in dns if ip.version == 4] or ['1.1.1.1'],
        'mtu': mtu,
        'listen_port': listen_port,
        'public_key': public_key,
        'preshared_key': preshared,
        'allowed_ips': [str(n) for n in allowed],
        'endpoint_host': host,
        'endpoint_ip': str(host_ip) if host_ip is not None else None,
        'endpoint_port': endpoint_port,
        'keepalive': keepalive,
    }
    hint_text = (' '.join(comments) + ' ' + host).lower()
    cfg['provider_hint'] = 'proton' if ('protonvpn' in hint_text or 'proton.me' in hint_text or 'proton' in ' '.join(comments).lower()) else 'other'
    return cfg


def config_summary(cfg):
    return {
        'provider_hint': cfg['provider_hint'],
        'tunnel_ipv4': cfg['tunnel_ipv4'],
        'dns': cfg['dns'],
        'mtu': cfg['mtu'],
        'allowed_ips': cfg['allowed_ips'],
        'endpoint': cfg['endpoint_ip'] or cfg['endpoint_host'],
        'endpoint_port': cfg['endpoint_port'],
    }


def wg_config_text(cfg):
    lines = ['[Interface]', 'PrivateKey = ' + cfg['private_key']]
    if cfg['listen_port']:
        lines.append('ListenPort = %d' % cfg['listen_port'])
    lines += ['', '[Peer]', 'PublicKey = ' + cfg['public_key']]
    if cfg['preshared_key']:
        lines.append('PresharedKey = ' + cfg['preshared_key'])
    lines.append('AllowedIPs = ' + ', '.join(cfg['allowed_ips']))
    lines.append('Endpoint = %s:%d' % (cfg['endpoint_ip'] or cfg['endpoint_host'], cfg['endpoint_port']))
    lines.append('PersistentKeepalive = %d' % cfg['keepalive'])
    return '\n'.join(lines) + '\n'


def host_rules(endpoint_ip, endpoint_port, veth_host=VETH_HOST, ns_addr=NS_ADDR.split('/')[0]):
    return """table inet aevora_vpn {
  chain forward {
    type filter hook forward priority -10; policy accept;
    iifname "%s" ip daddr %s udp dport %d accept
    iifname "%s" drop
    oifname "%s" ct state established,related accept
    oifname "%s" drop
  }
  chain postrouting {
    type nat hook postrouting priority 100; policy accept;
    ip saddr %s ip daddr %s udp dport %d masquerade
  }
}
""" % (veth_host, endpoint_ip, endpoint_port, veth_host, veth_host, veth_host, ns_addr, endpoint_ip, endpoint_port)


def guard_rules(iface=IFACE, endpoint_ip='0.0.0.0', endpoint_port=51820, veth=VETH_NS):
    return """table inet aevora_guard {
  chain output {
    type filter hook output priority 0; policy drop;
    meta nfproto ipv6 drop
    oifname "lo" accept
    oifname "%s" accept
    ip daddr %s udp dport %d oifname "%s" accept
  }
  chain input {
    type filter hook input priority 0; policy drop;
    meta nfproto ipv6 drop
    iifname "lo" accept
    iifname "%s" accept
    iifname "%s" udp sport %d accept
    ct state established,related accept
  }
}
""" % (iface, endpoint_ip, endpoint_port, veth, iface, veth, endpoint_port)


def evaluate_state(now, started_at, handshake_age, worker_ready, had_protected,
                   failures=0, max_age=MAX_HANDSHAKE_AGE, auth_timeout=AUTH_TIMEOUT):
    if worker_ready and handshake_age is not None and 0 <= handshake_age <= max_age:
        return 'PROTECTED'
    if had_protected:
        return 'RECONNECTING'
    if failures >= 2 or now - started_at >= auth_timeout:
        return 'AUTH_FAILED'
    return 'CONNECTING'


def _run(args, data=None, check=True, timeout=25):
    result = subprocess.run(args, input=data, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, timeout=timeout, check=False)
    if check and result.returncode != 0:
        message = (result.stderr or result.stdout or b'').decode('utf-8', 'replace')[:300]
        raise RuntimeError('Network helper command failed: %s' % message.strip())
    return result


class Networks:
    def __init__(self):
        self.ip = shutil.which('ip')
        self.wg = shutil.which('wg')
        self.nft = shutil.which('nft')
        self.sysctl = shutil.which('sysctl')
        for name, path in (('ip', self.ip), ('wg', self.wg), ('nft', self.nft), ('sysctl', self.sysctl)):
            if not path or not os.path.isabs(path):
                raise RuntimeError('Required network tool is missing: ' + name)

    def host(self, *args, data=None, check=True):
        return _run([self.ip] + list(args), data=data, check=check)

    def ns(self, *args, data=None, check=True):
        return _run([self.ip, 'netns', 'exec', NETNS] + list(args), data=data, check=check)

    def nft_host(self, data, check=True):
        return _run([self.nft, '-f', '-'], data=data.encode(), check=check)

    def nft_ns(self, data, check=True):
        return _run([self.ip, 'netns', 'exec', NETNS, self.nft, '-f', '-'], data=data.encode(), check=check)

    def sysctl_get(self, key):
        return _run([self.sysctl, '-n', key]).stdout.decode().strip()

    def sysctl_set(self, key, value):
        _run([self.sysctl, '-w', '%s=%s' % (key, value)])

    def wg_ns(self, *args):
        return _run([self.ip, 'netns', 'exec', NETNS, self.wg] + list(args))


def resolve_endpoint(cfg):
    host = cfg['endpoint_ip'] or cfg['endpoint_host']
    port = cfg['endpoint_port']
    try:
        ip = ipaddress.ip_address(host)
        if ip.version == 4:
            return str(ip)
    except ValueError:
        pass
    infos = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_DGRAM)
    if not infos:
        raise RuntimeError('The VPN endpoint has no IPv4 address.')
    return infos[0][4][0]


def setup_network(net, cfg, endpoint_ip):
    host_interface_old = None
    try:
        old_forward = net.sysctl_get('net.ipv4.ip_forward')
        IP_FORWARD_OLD.write_text(old_forward)
        if old_forward != '1':
            net.sysctl_set('net.ipv4.ip_forward', '1')
        net.host('netns', 'add', NETNS)
        net.host('link', 'add', VETH_HOST, 'type', 'veth', 'peer', 'name', VETH_NS)
        net.host('link', 'set', VETH_NS, 'netns', NETNS)
        net.host('addr', 'add', HOST_ADDR, 'dev', VETH_HOST)
        net.host('link', 'set', VETH_HOST, 'up')
        try:
            net.sysctl_set('net.ipv4.conf.%s.rp_filter' % VETH_HOST, '2')
        except Exception:
            pass
        net.ns(net.ip, 'addr', 'add', NS_ADDR, 'dev', VETH_NS)
        net.ns(net.ip, 'link', 'set', VETH_NS, 'up')
        net.ns(net.ip, 'route', 'add', 'default', 'via', NS_GW, 'dev', VETH_NS, 'metric', '200')
        for key in ('net.ipv6.conf.all.disable_ipv6', 'net.ipv6.conf.default.disable_ipv6',
                    'net.ipv6.conf.lo.disable_ipv6'):
            try:
                net.ns(net.sysctl, '-w', key + '=1')
            except Exception:
                pass
        ETC_NETNS.mkdir(parents=True, exist_ok=True)
        os.chmod(ETC_NETNS, 0o755)
        resolv = ETC_NETNS / 'resolv.conf'
        resolv.write_text(''.join('nameserver %s\n' % d for d in cfg['dns']))
        os.chmod(resolv, 0o644)
        net.nft_host(host_rules(endpoint_ip, cfg['endpoint_port']))
        net.nft_ns(guard_rules(IFACE, endpoint_ip, cfg['endpoint_port'], VETH_NS))
        setup_wireguard(net, cfg, endpoint_ip)
    except Exception:
        cleanup_network(net)
        raise


def setup_wireguard(net, cfg, endpoint_ip):
    net.ns(net.ip, 'link', 'add', 'dev', IFACE, 'type', 'wireguard')
    WG_CONF.write_text(wg_config_text(cfg))
    os.chmod(WG_CONF, 0o600)
    net.wg_ns('setconf', IFACE, str(WG_CONF))
    for address in cfg['addresses']:
        iface = ipaddress.ip_interface(address)
        if iface.version != 4:
            continue
        net.ns(net.ip, 'addr', 'add', address, 'dev', IFACE)
    net.ns(net.ip, 'link', 'set', 'dev', IFACE, 'mtu', str(cfg['mtu']))
    net.ns(net.ip, 'link', 'set', 'dev', IFACE, 'up')
    net.ns(net.ip, 'route', 'add', endpoint_ip + '/32', 'via', NS_GW, 'dev', VETH_NS, 'metric', '50')
    net.ns(net.ip, 'route', 'add', 'default', 'dev', IFACE, 'metric', '10')


def cleanup_network(net):
    try:
        _run([net.ip, 'netns', 'del', NETNS], check=False)
    except Exception:
        pass
    try:
        _run([net.ip, 'link', 'del', VETH_HOST], check=False)
    except Exception:
        pass
    try:
        _run([net.nft, 'delete', 'table', 'inet', 'aevora_vpn'], check=False)
    except Exception:
        pass
    try:
        if ETC_NETNS.exists():
            shutil.rmtree(ETC_NETNS)
    except Exception:
        pass
    try:
        if IP_FORWARD_OLD.exists():
            old = IP_FORWARD_OLD.read_text().strip()
            IP_FORWARD_OLD.unlink()
            if old == '0' and net.sysctl_get('net.ipv4.ip_forward') == '1':
                net.sysctl_set('net.ipv4.ip_forward', '0')
    except Exception:
        pass
    for path in (WG_CONF, HOST_RULES, GUARD_RULES, MARKER):
        try:
            path.unlink()
        except OSError:
            pass


def handshake_age(net, cfg):
    try:
        out = net.wg_ns('show', IFACE, 'latest-handshakes').stdout.decode()
    except Exception:
        return None
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0] == cfg['public_key']:
            try:
                ts = int(parts[1])
            except ValueError:
                return None
            if ts <= 0:
                return None
            return max(0, time.time() - ts)
    return None


def proc_starttime(pid):
    try:
        text = Path('/proc/%d/stat' % int(pid)).read_text()
        tail = text[text.rfind(')') + 2:].split()
        return tail[19]
    except Exception:
        return None


def read_config_file(path, uid):
    path = Path(path)
    if not path.is_absolute() or path.is_symlink():
        raise ConfigError('Invalid configuration file path.')
    parent = path.parent
    try:
        parent_st = parent.lstat()
        st = path.lstat()
    except OSError:
        raise ConfigError('Configuration file is not readable.')
    if not stat.S_ISDIR(parent_st.st_mode) or parent_st.st_uid != uid or (parent_st.st_mode & 0o077):
        raise ConfigError('Configuration directory permissions are unsafe.')
    if not stat.S_ISREG(st.st_mode) or st.st_uid != uid or (st.st_mode & 0o077):
        raise ConfigError('Configuration file permissions are unsafe.')
    if st.st_size > MAX_CONFIG:
        raise ConfigError('Configuration is too large.')
    data = path.read_bytes()
    try:
        path.unlink()
    except OSError:
        pass
    return data.decode('utf-8')


def spawn_worker(uid, gid, python, script, appdir, worker_socket, cfg, netns_fd, env_extra=None):
    if uid == 0 or gid == 0:
        raise RuntimeError('Refusing to run the torrent worker as root.')
    if not os.access(python, os.X_OK):
        raise RuntimeError('The torrent worker Python runtime is not executable.')
    for label, p in (('worker script', script), ('app directory', appdir)):
        if not os.path.isabs(p) or not os.path.exists(p):
            raise RuntimeError('Invalid ' + label + '.')
    pid = os.fork()
    if pid == 0:
        try:
            os.setsid()
            os.setns(netns_fd, os.CLONE_NEWNET)
            os.setgroups([])
            os.setgid(gid)
            os.setuid(uid)
            os.chdir('/')
            env = {
                'PATH': '/usr/bin:/bin',
                'HOME': '/tmp',
                'TMPDIR': '/tmp',
                'LANG': 'C.UTF-8',
                'LC_ALL': 'C.UTF-8',
                'PYTHONNOUSERSITE': '1',
                'PYTHONUNBUFFERED': '1',
                'PYTHONDONTWRITEBYTECODE': '1',
            }
            args = [python, script, '--socket', worker_socket, '--bind-address', cfg['tunnel_ipv4'],
                    '--app-dir', appdir]
            os.execve(python, args, env)
        except BaseException:
            os._exit(127)
    return pid


def stop_worker(pid):
    if not pid:
        return
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    deadline = time.time() + 3
    while time.time() < deadline:
        try:
            done, _ = os.waitpid(pid, os.WNOHANG)
            if done:
                return
        except ChildProcessError:
            return
        time.sleep(0.1)
    try:
        os.kill(pid, signal.SIGKILL)
        os.waitpid(pid, 0)
    except Exception:
        pass


def run_daemon(args):
    if os.geteuid() != 0:
        raise RuntimeError('The VPN helper must run with administrator authorization.')
    uid = int(args.uid)
    gid = int(args.gid)
    if uid <= 0 or gid <= 0:
        raise RuntimeError('Invalid user for torrent worker.')
    client_pid = int(args.client_pid)
    if client_pid <= 0 or proc_starttime(client_pid) != args.client_start:
        raise RuntimeError('The browser process could not be verified.')
    if RUN_DIR.exists() and (MARKER.exists() or any(RUN_DIR.iterdir())):
        # A previous helper owns or left resources; clean only our fixed names.
        Net = Networks()
        cleanup_network(Net)
        shutil.rmtree(RUN_DIR, ignore_errors=True)
    RUN_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(RUN_DIR, 0o700)
    MARKER.write_text(str(client_pid))
    text = read_config_file(args.config_file, uid)
    cfg = parse_wireguard(text)
    del text
    net = Networks()
    endpoint_ip = resolve_endpoint(cfg)
    sock_path = Path(args.socket)
    worker_socket = Path(args.worker_socket)
    for p in (sock_path, worker_socket):
        if not p.is_absolute() or str(p) != str(p.resolve(strict=False)):
            raise ConfigError('Invalid socket path.')
        parent = p.parent
        st = parent.lstat()
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != uid or (st.st_mode & 0o077):
            raise ConfigError('Socket directory permissions are unsafe.')
    if sock_path.exists() or sock_path.is_symlink():
        raise RuntimeError('Control socket already exists.')
    setup_network(net, cfg, endpoint_ip)
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    worker_pid = None
    netns_fd = None
    stop = False
    had_protected = False
    failures = 0
    started_at = time.time()
    last_retry = 0.0
    last_client_check = 0.0
    state = 'CONNECTING'
    message = 'Connecting to the VPN endpoint.'
    try:
        server.bind(str(sock_path))
        os.chmod(sock_path, 0o600)
        os.chown(sock_path, uid, gid)
        server.listen(8)
        server.settimeout(0.5)
        netns_fd = os.open(str(NETNS_DIR / NETNS), os.O_RDONLY)
        worker_pid = spawn_worker(uid, gid, args.worker_python, args.worker_script,
                                  args.app_dir, str(worker_socket), cfg, netns_fd)
        os.close(netns_fd)
        netns_fd = None
        while not stop:
            now = time.time()
            if now - last_client_check >= 2:
                last_client_check = now
                if proc_starttime(client_pid) != args.client_start:
                    message = 'The browser closed; stopping the VPN.'
                    break
                try:
                    done, _ = os.waitpid(worker_pid, os.WNOHANG)
                    if done:
                        worker_pid = None
                        state = 'ERROR'
                        message = 'The torrent worker stopped.'
                        break
                except ChildProcessError:
                    worker_pid = None
                    state = 'ERROR'
                    message = 'The torrent worker stopped.'
                    break
            ready = False
            try:
                ready = stat.S_ISSOCK(worker_socket.lstat().st_mode)
            except OSError:
                ready = False
            age = handshake_age(net, cfg)
            new_state = evaluate_state(now, started_at, age, ready, had_protected, failures)
            if new_state == 'PROTECTED':
                if state != 'PROTECTED':
                    message = 'VPN protected. Torrent traffic is isolated in the VPN namespace.'
                had_protected = True
                failures = 0
            elif new_state in ('RECONNECTING', 'AUTH_FAILED'):
                if state == 'PROTECTED':
                    message = 'VPN connection lost. Torrents are paused by the kill switch while reconnecting.'
                elif new_state == 'AUTH_FAILED':
                    message = 'VPN handshake failed. Check the private key, config, plan or subscription.'
                if now - last_retry >= 8:
                    last_retry = now
                    try:
                        net.ns(net.ip, 'link', 'del', 'dev', IFACE, check=False)
                        setup_wireguard(net, cfg, endpoint_ip)
                    except Exception:
                        failures += 1
                    if new_state != 'PROTECTED':
                        failures = min(255, failures + 1)
            else:
                message = 'Waiting for the VPN handshake.'
            state = new_state
            try:
                conn, _ = server.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                cred = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('3i'))
                _, peer_uid, _ = struct.unpack('3i', cred)
                if peer_uid != uid:
                    continue
                conn.settimeout(2)
                raw = b''
                while len(raw) < 4096 and b'\n' not in raw:
                    chunk = conn.recv(1024)
                    if not chunk:
                        break
                    raw += chunk
                try:
                    request = json.loads(raw.decode('utf-8')) if raw.strip() else {}
                except Exception:
                    request = {}
                cmd = request.get('cmd') if isinstance(request, dict) else None
                if cmd == 'down':
                    response = {'ok': True, 'state': 'STOPPED'}
                    stop = True
                elif cmd == 'reconnect':
                    try:
                        net.ns(net.ip, 'link', 'del', 'dev', IFACE, check=False)
                        setup_wireguard(net, cfg, endpoint_ip)
                        response = {'ok': True, 'state': state}
                    except Exception as exc:
                        response = {'ok': False, 'error': str(exc)[:200]}
                elif cmd == 'status':
                    response = {
                        'ok': True, 'state': state, 'message': message,
                        'handshake_age': age, 'worker_ready': ready,
                        'worker_socket': str(worker_socket), 'interface': IFACE,
                        'namespace': NETNS, 'endpoint': endpoint_ip,
                        'port': cfg['endpoint_port'],
                    }
                else:
                    response = {'ok': False, 'error': 'Unsupported request.'}
                conn.sendall((json.dumps(response) + '\n').encode('utf-8'))
            except Exception:
                pass
            finally:
                try:
                    conn.close()
                except Exception:
                    pass
    finally:
        if netns_fd is not None:
            try:
                os.close(netns_fd)
            except OSError:
                pass
        stop_worker(worker_pid)
        try:
            server.close()
        except Exception:
            pass
        try:
            sock_path.unlink()
        except OSError:
            pass
        try:
            worker_socket.unlink()
        except OSError:
            pass
        cleanup_network(net)
        shutil.rmtree(RUN_DIR, ignore_errors=True)


def main(argv=None):
    parser = argparse.ArgumentParser(add_help=True)
    sub = parser.add_subparsers(dest='command')
    sub.add_parser('check-config')
    sub.add_parser('down')
    d = sub.add_parser('daemon')
    for name in ('uid', 'gid', 'config-file', 'socket', 'worker-socket',
                 'worker-python', 'worker-script', 'app-dir', 'client-pid', 'client-start'):
        d.add_argument('--' + name, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == 'check-config':
            text = sys.stdin.read(MAX_CONFIG + 1)
            cfg = parse_wireguard(text)
            print(json.dumps({'ok': True, **config_summary(cfg)}))
            return 0
        if args.command == 'down':
            if os.geteuid() != 0:
                print('Run the VPN helper removal command with administrator rights.', file=sys.stderr)
                return 1
            net = Networks()
            cleanup_network(net)
            shutil.rmtree(RUN_DIR, ignore_errors=True)
            return 0
        if args.command == 'daemon':
            run_daemon(args)
            return 0
        parser.print_help()
        return 2
    except ConfigError as exc:
        print(json.dumps({'ok': False, 'error': str(exc)}), file=sys.stderr)
        return 2
    except Exception as exc:
        print(json.dumps({'ok': False, 'error': str(exc)[:300]}), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
