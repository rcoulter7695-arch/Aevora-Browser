#!/usr/bin/python3
# Copyright © 2026 Randall Coulter — GPL-3.0
"""Root helper for Aevora's isolated RiseupVPN torrent protection.

The installed RiseupVPN app, its OpenVPN process, the local API relay and the
torrent worker run inside a dedicated network namespace.  The host default
route and the host firewall are not changed for normal traffic.  Only the
isolated namespace is allowed to reach RiseupVPN gateways/API and its
bootstrap DNS server through a fixed veth pair; a second nftables table inside
the namespace drops all other traffic (kill switch).  IPv6 is disabled/dropped.

Only fixed, tagged resources are created and removed.  The root daemon exits
and cleans up when the owning Aevora process disappears, on timeout or on an
explicit control request from the owning user.
"""
import argparse
import ipaddress
import json
import os
import pwd
import re
import secrets
import select
import shutil
import signal
import socket
import stat
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

NETNS = 'aevora-riseup'
VETH_HOST = 'aevrh0'
VETH_NS = 'aevrns0'
HOST_TABLE = 'aevora_riseup'
GUARD_TABLE = 'aevora_riseup_guard'
HOST_IP = '10.213.254.1'
NS_IP = '10.213.254.2'
HOST_ADDR = HOST_IP + '/30'
NS_ADDR = NS_IP + '/30'
NS_GW = HOST_IP
STATE_DIR = Path('/run/aevora-riseup')
STATE_FILE = STATE_DIR / 'state.json'
CONTROL_SOCK = STATE_DIR / 'control.sock'
USER_DIR = STATE_DIR / 'user'
ETC_NETNS = Path('/etc/netns') / NETNS
IP = '/usr/bin/ip'
NFT = '/usr/bin/nft'
SYSCTL = '/usr/bin/sysctl'
MOUNT = '/usr/bin/mount'
PYTHON = '/usr/bin/python3' if os.path.isfile('/usr/bin/python3') else (shutil.which('python3') or sys.executable)
RISEUP_CANDIDATES = ('/usr/bin/riseup-vpn', '/usr/local/bin/riseup-vpn', '/opt/riseup-vpn/riseup-vpn')
MAX_CMD = 65536
ENV_KEYS = frozenset(('HOME', 'TMPDIR', 'DISPLAY', 'WAYLAND_DISPLAY', 'XDG_RUNTIME_DIR',
                      'DBUS_SESSION_BUS_ADDRESS', 'XAUTHORITY', 'LANG', 'LC_ALL', 'USER',
                      'LOGNAME', 'SHELL', 'PATH'))


def log(msg):
    print('%s %s' % (time.strftime('%Y-%m-%dT%H:%M:%S%z'), msg), flush=True)


def run(args, input_text=None, timeout=30, check=True):
    cp = subprocess.run(args, input=input_text, capture_output=True, text=True, timeout=timeout)
    if check and cp.returncode != 0:
        raise RuntimeError('command failed: %s: %s' % (' '.join(args[:4]), (cp.stderr or cp.stdout)[:400]))
    return cp


def run_ip(args, ns=False, check=True, timeout=20):
    cmd = ([IP, 'netns', 'exec', NETNS, IP] + list(args)) if ns else ([IP] + list(args))
    return run(cmd, check=check, timeout=timeout)


def nft_host(text, check=True):
    return run([NFT, '-f', '-'], input_text=text, check=check)


def nft_ns(text, check=True):
    return run([IP, 'netns', 'exec', NETNS, NFT, '-f', '-'], input_text=text, check=check)


def nft_cmd_ns(args, check=True):
    return run([IP, 'netns', 'exec', NETNS, NFT] + list(args), check=check)


def nft_cmd_host(args, check=True):
    return run([NFT] + list(args), check=check)


def netns_inode(path):
    try:
        return os.stat(path).st_ino
    except OSError:
        return None


def proc_starttime(pid):
    try:
        text = Path('/proc/%d/stat' % int(pid)).read_text()
        tail = text[text.rfind(')') + 2:].split()
        return tail[19]
    except Exception:
        return '0'


def resolve_v4(host):
    out = []
    for info in socket.getaddrinfo(host, 443, socket.AF_INET, socket.SOCK_STREAM):
        ip = info[4][0]
        ipaddress.IPv4Address(ip)
        if ip not in out:
            out.append(ip)
    return out


CALIFORNIA_LOCATION_NAMES = frozenset((
    'california', 'san francisco', 'los angeles', 'san jose', 'san diego',
    'sacramento', 'fresno', 'oakland', 'long beach', 'bakersfield', 'anaheim',
    'riverside', 'stockton', 'irvine', 'santa ana', 'santa barbara', 'berkeley',
    'palo alto', 'mountain view', 'sunnyvale', 'pasadena', 'santa monica',
    'san bernardino', 'santa clara', 'santa cruz', 'monterey', 'ventura',
    'modesto', 'chico', 'redding', 'eureka', 'burbank', 'glendale', 'torrance',
    'pomona', 'escondido', 'oceanside', 'hayward', 'fremont', 'vallejo',
    'fairfield', 'salinas', 'lancaster', 'palmdale', 'concord', 'roseville',
    'santa rosa', 'ontario', 'garden grove', 'fullerton', 'costa mesa',
    'newport beach', 'laguna beach', 'malibu', 'beverly hills', 'san mateo',
    'redwood city', 'menlo park', 'cupertino', 'walnut creek', 'san ramon',
    'livermore', 'tracy', 'merced', 'madera', 'hanford', 'porterville',
    'victorville', 'hesperia', 'apple valley', 'tustin', 'yorba linda',
    'brea', 'la habra', 'westminster', 'fountain valley', 'huntington beach',
    'seal beach', 'cerritos', 'lakewood', 'downey', 'norwalk', 'whittier',
    'compton', 'carson', 'redondo beach', 'manhattan beach', 'hermosa beach',
    'el segundo', 'inglewood', 'hawthorne', 'lawndale', 'gardena',
))
LOCATION_LABEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 .'_-]{0,63}$")


def _norm_location(value):
    return re.sub(r'\s+', ' ', str(value or '').strip().casefold().replace('_', ' ').replace('-', ' '))


def _excluded_location(location, country_code, state, excluded_terms):
    loc = _norm_location(location)
    cc = _norm_location(country_code)
    st = _norm_location(state)
    if loc and loc in excluded_terms:
        return True
    if excluded_terms & {'california', 'us ca', 'us-california', 'ca california'}:
        if loc in CALIFORNIA_LOCATION_NAMES or st in CALIFORNIA_LOCATION_NAMES:
            return True
    if cc and cc in excluded_terms:
        return True
    return False


def fetch_gateways(excluded_locations=()):
    url = 'https://api.black.riseup.net/3/config/eip-service.json'
    req = urllib.request.Request(url, headers={'User-Agent': 'Aevora-RC16'})
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read(2 * 1024 * 1024).decode('utf-8'))
    excluded_terms = set()
    for item in excluded_locations or ():
        if isinstance(item, str):
            key = _norm_location(item)
            if key:
                excluded_terms.add(key)
    locations = data.get('locations') if isinstance(data.get('locations'), dict) else {}
    gw_ips, gw_ports = [], []
    for gw in data.get('gateways', []):
        ip = str(gw.get('ip_address') or '')
        try:
            ipaddress.IPv4Address(ip)
        except ValueError:
            continue
        location = str(gw.get('location') or '').strip()
        meta = locations.get(location) if isinstance(locations.get(location), dict) else {}
        country_code = gw.get('country_code') or meta.get('country_code') or ''
        state = gw.get('state') or meta.get('state') or ''
        if _excluded_location(location, country_code, state, excluded_terms):
            continue
        for tr in (gw.get('capabilities') or {}).get('transport', []):
            if tr.get('type') != 'openvpn':
                continue
            if ip not in gw_ips:
                gw_ips.append(ip)
            for port in tr.get('ports', []):
                try:
                    p = int(port)
                except (TypeError, ValueError):
                    continue
                if 1 <= p <= 65535 and p not in gw_ports:
                    gw_ports.append(p)
    if not gw_ips or not gw_ports:
        raise RuntimeError('No allowed RiseupVPN OpenVPN gateways remain after applying excluded locations; refusing to start without a kill-switched gateway allowlist.')
    return gw_ips, sorted(gw_ports)


def detect_bootstrap_dns():
    for path in ('/run/systemd/resolve/resolv.conf', '/etc/resolv.conf'):
        try:
            text = Path(path).read_text(errors='replace')
        except OSError:
            continue
        for line in text.splitlines():
            if not line.strip().startswith('nameserver'):
                continue
            parts = line.split()
            if len(parts) < 2:
                continue
            try:
                ip = ipaddress.IPv4Address(parts[1])
            except ValueError:
                continue
            if not ip.is_loopback and not ip.is_unspecified:
                return str(ip)
    route = run_ip(['route', 'show', 'default'], check=False).stdout
    m = re.search(r'\bvia\s+(\d+\.\d+\.\d+\.\d+)', route)
    if m:
        ipaddress.IPv4Address(m.group(1))
        return m.group(1)
    raise RuntimeError('Could not determine a bootstrap DNS server for the isolated namespace.')


def default_route():
    out = run_ip(['route', 'show', 'default']).stdout.strip().splitlines()
    for line in out:
        m = re.search(r'^default\s+via\s+(\d+\.\d+\.\d+\.\d+)\s+dev\s+(\S+)', line)
        if m:
            ipaddress.IPv4Address(m.group(1))
            return m.group(1), m.group(2)
    raise RuntimeError('No IPv4 default route on the host.')


def set_text(path, text, mode=0o644):
    path.write_text(text)
    os.chmod(path, mode)


def nft_tag(run_id):
    return 'aevora-riseup:' + run_id


def host_rules(run_id, api_ips, gw_ips, gw_ports, dns_ips, host_dev):
    tag = nft_tag(run_id)
    ports = ', '.join(str(int(p)) for p in gw_ports)
    api_el = ', '.join(api_ips)
    gw_el = ', '.join(gw_ips)
    dns_el = ', '.join(dns_ips)
    return """table inet %s {
  comment "%s"
  set api_v4 { type ipv4_addr; elements = { %s } }
  set gw_v4 { type ipv4_addr; elements = { %s } }
  set dns_v4 { type ipv4_addr; elements = { %s } }
  chain forward {
    type filter hook forward priority -10; policy accept;
    iifname "%s" jump ns_out
    oifname "%s" ct state established,related accept
    oifname "%s" drop
  }
  chain ns_out {
    meta nfproto ipv6 drop
    ip daddr @api_v4 tcp dport { 443, 9001 } accept
    ip daddr @gw_v4 udp dport { %s } accept
    ip daddr @gw_v4 tcp dport { %s } accept
    ip daddr @dns_v4 udp dport 53 accept
    ip daddr @dns_v4 tcp dport 53 accept
    drop
  }
  chain postrouting {
    type nat hook postrouting priority srcnat; policy accept;
    ip saddr %s oifname "%s" masquerade
  }
}
""" % (HOST_TABLE, tag, api_el, gw_el, dns_el, VETH_HOST, VETH_HOST, VETH_HOST,
       ports, ports, NS_IP, host_dev)


def guard_rules(run_id, api_ips, gw_ips, gw_ports, dns_ips, relay_port):
    tag = nft_tag(run_id)
    ports = ', '.join(str(int(p)) for p in gw_ports)
    api_el = ', '.join(api_ips)
    gw_el = ', '.join(gw_ips)
    dns_el = ', '.join(dns_ips)
    return """table inet %s {
  comment "%s"
  set api_v4 { type ipv4_addr; elements = { %s } }
  set gw_v4 { type ipv4_addr; elements = { %s } }
  set dns_v4 { type ipv4_addr; elements = { %s } }
  chain output {
    type filter hook output priority 0; policy drop;
    meta nfproto ipv6 drop
    oifname "lo" accept
    oifname "tun*" accept
    ip daddr @api_v4 tcp dport { 443, 9001 } oifname "%s" accept
    ip daddr @gw_v4 udp dport { %s } oifname "%s" accept
    ip daddr @gw_v4 tcp dport { %s } oifname "%s" accept
    ip daddr @dns_v4 udp dport 53 oifname "%s" accept
    ip daddr @dns_v4 tcp dport 53 oifname "%s" accept
    oifname "%s" ip daddr %s tcp sport %d accept
  }
  chain input {
    type filter hook input priority 0; policy drop;
    meta nfproto ipv6 drop
    iifname "lo" accept
    iifname "tun*" accept
    iifname "%s" ct state established,related accept
    iifname "%s" ip saddr %s ip daddr %s tcp dport %d accept
  }
}
""" % (GUARD_TABLE, tag, api_el, gw_el, dns_el, VETH_NS, ports, VETH_NS,
       ports, VETH_NS, VETH_NS, VETH_NS, VETH_NS, HOST_IP, int(relay_port),
       VETH_NS, VETH_NS, HOST_IP, NS_IP, int(relay_port))


def bind_mount(src, dst):
    if not os.path.exists(src):
        return
    try:
        os.makedirs(dst, exist_ok=True)
    except OSError:
        pass
    subprocess.run([MOUNT, '--bind', src, dst], check=False,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def enter_namespace(uid, gid, cmd):
    """Enter the netns mount view with host DNS sockets hidden, then drop uid."""
    if os.geteuid() != 0:
        raise SystemExit('enter requires administrator rights')
    if not cmd:
        raise SystemExit('usage: enter UID GID -- COMMAND...')
    if uid <= 0 or gid <= 0:
        raise SystemExit('refusing to run as root inside the namespace')
    empty = STATE_DIR / 'empty'
    empty.mkdir(mode=0o755, parents=True, exist_ok=True)
    bind_mount(str(ETC_NETNS / 'nsswitch.conf'), '/etc/nsswitch.conf')
    if os.path.isdir('/run/systemd/resolve'):
        bind_mount(str(empty), '/run/systemd/resolve')
    try:
        os.initgroups(pwd.getpwuid(uid).pw_name, gid)
    except Exception:
        try:
            os.setgroups([gid])
        except OSError as exc:
            print('could not drop supplementary groups: %s' % exc, file=sys.stderr)
            raise SystemExit(1)
    os.setgid(gid)
    os.setuid(uid)
    try:
        os.execvpe(cmd[0], cmd, dict(os.environ))
    except Exception as exc:
        print('could not start isolated process: %s' % exc, file=sys.stderr)
        raise SystemExit(127)


def relay_connection(client, host, port):
    upstream = None
    try:
        upstream = socket.create_connection((host, port), timeout=5)
        client.settimeout(None)
        upstream.settimeout(None)
        peers = [client, upstream]
        while True:
            readable, _, _ = select.select(peers, [], [], 20)
            if not readable:
                break
            for src in readable:
                data = src.recv(65536)
                if not data:
                    return
                dst = upstream if src is client else client
                dst.sendall(data)
    except Exception:
        pass
    finally:
        for sock in (client, upstream):
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass


def run_relay(listen_host, listen_port, target_host, target_port):
    ipaddress.IPv4Address(listen_host)
    ipaddress.IPv4Address(target_host)
    if target_host != '127.0.0.1':
        raise SystemExit('relay target must be the namespace localhost API')
    if not (1 <= int(listen_port) <= 65535 and 1 <= int(target_port) <= 65535):
        raise SystemExit('invalid relay port')
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind((listen_host, int(listen_port)))
    server.listen(16)
    while True:
        try:
            client, _ = server.accept()
        except OSError:
            break
        threading.Thread(target=relay_connection, args=(client, target_host, int(target_port)),
                         daemon=True).start()


class IsolatedRiseup:
    def __init__(self, args):
        self.args = args
        self.uid = args.uid
        self.gid = args.gid
        self.api_port = args.api_port
        self.relay_port = args.relay_port
        self.timeout = args.timeout
        self.deadline = (time.time() + args.timeout) if args.timeout and args.timeout > 0 else 0
        self.owner_pid = args.client_pid
        self.owner_start = str(args.client_start or '')
        self.env_file = Path(args.env_file)
        self.worker_python = args.worker_python
        self.worker_script = args.worker_script
        self.app_dir = args.app_dir
        excluded = []
        for label in (getattr(args, 'exclude_locations', None) or [])[:32]:
            if isinstance(label, str) and LOCATION_LABEL_RE.fullmatch(label.strip()):
                label = label.strip()
                if label not in excluded:
                    excluded.append(label)
        self.excluded_locations = excluded
        self.helper = os.path.realpath(sys.argv[0])
        self.state = {}
        self.ns_fd = None
        self.server = None
        self.running = True
        self.relay_pid = None
        self.vpn_pid = None
        self.worker_pid = None
        self.worker_socket = str(USER_DIR / 'worker.sock')
        self._watchdog_at = 0.0
        self._stale_pending = {}

    def log(self, msg):
        log('[riseup-helper] ' + msg)

    def _proc_cmd(self, pid):
        try:
            return Path('/proc/%s/cmdline' % pid).read_bytes().replace(b'\0', b' ').decode('utf-8', 'replace')
        except OSError:
            return ''

    def validate_env_file(self):
        path = self.env_file
        try:
            st = os.lstat(path)
        except OSError as exc:
            raise RuntimeError('Cannot read environment file: %s' % str(exc)[:120])
        if not stat.S_ISREG(st.st_mode):
            raise RuntimeError('Environment file is not a regular file.')
        if st.st_uid != self.uid:
            raise RuntimeError('Environment file is owned by another user.')
        if st.st_mode & 0o077:
            raise RuntimeError('Environment file permissions are too open (expected 0600).')
        parent = os.lstat(str(path.parent))
        if not stat.S_ISDIR(parent.st_mode) or parent.st_uid != self.uid or (parent.st_mode & 0o077):
            raise RuntimeError('Environment file directory must be private to the user.')
        if st.st_size > 65536:
            raise RuntimeError('Environment file is too large.')
        return True

    def read_env_file(self):
        self.validate_env_file()
        env = {}
        for line in self.env_file.read_text(errors='replace').splitlines():
            if '=' not in line:
                continue
            k, v = line.split('=', 1)
            if k in ENV_KEYS and '\x00' not in v and '\n' not in v and len(v) < 4096:
                env[k] = v
        env.setdefault('PATH', '/usr/bin:/bin')
        env.setdefault('HOME', '/')
        env.setdefault('LANG', 'C.UTF-8')
        return env

    def _check_root_owned(self, path, label, want_dir=False, executable=False, readable=False):
        try:
            real = os.path.realpath(path)
            st = os.stat(real)
        except OSError:
            raise RuntimeError('%s is missing (%s).' % (label, path))
        if st.st_uid != 0:
            raise RuntimeError('%s must be owned by root, not a user account (%s).' % (label, path))
        if st.st_mode & 0o022:
            raise RuntimeError('%s must not be writable by group or other users (%s).' % (label, path))
        if want_dir and not stat.S_ISDIR(st.st_mode):
            raise RuntimeError('%s must be a directory (%s).' % (label, path))
        if not want_dir and not stat.S_ISREG(st.st_mode):
            raise RuntimeError('%s must be a regular file (%s).' % (label, path))
        if executable and not (st.st_mode & 0o111):
            raise RuntimeError('%s is not executable (%s).' % (label, path))
        if readable and not (st.st_mode & 0o444):
            raise RuntimeError('%s is not readable (%s).' % (label, path))
        return real

    def validate_paths(self):
        if self.uid <= 0 or self.gid <= 0 or not (1 <= self.api_port <= 65535) \
                or not (1024 <= self.relay_port <= 65535) or self.api_port == self.relay_port:
            raise RuntimeError('Invalid credentials or ports.')
        if self.owner_pid <= 1 or proc_starttime(self.owner_pid) != self.owner_start:
            raise RuntimeError('Owner process verification failed.')
        if not os.path.isabs(self.worker_python):
            raise RuntimeError('Worker Python runtime path must be absolute.')
        if not os.path.isabs(self.worker_script):
            raise RuntimeError('Torrent worker script path must be absolute.')
        if not os.path.isabs(self.app_dir):
            raise RuntimeError('Worker module directory path must be absolute.')
        self.worker_python = self._check_root_owned(
            self.worker_python, 'Worker Python runtime', executable=True, readable=True)
        self.worker_script = self._check_root_owned(
            self.worker_script, 'Torrent worker script', readable=True)
        self.app_dir = self._check_root_owned(
            self.app_dir, 'Worker module directory', want_dir=True)
        module_dir = self._check_root_owned(
            os.path.join(self.app_dir, 'libtorrent'), 'Torrent library directory', want_dir=True)
        try:
            entries = os.listdir(module_dir)
        except OSError:
            entries = []
        if not any(name.endswith('.so') for name in entries):
            raise RuntimeError('Torrent library is missing from %s.' % module_dir)
        for name in entries:
            if name.endswith('.so') or name == '__init__.py':
                self._check_root_owned(os.path.join(module_dir, name), 'Torrent library file',
                                       readable=True)
        self.validate_env_file()

    def _risen_processes_on_host(self):
        found = []
        for pid in os.listdir('/proc'):
            if not pid.isdigit() or int(pid) in (os.getpid(), self.owner_pid):
                continue
            cmd = self._proc_cmd(pid)
            if not cmd:
                continue
            args = cmd.split()
            names = {os.path.basename(part).lower() for part in args if '/' in part or part}
            if 'LEAPOPENVPN' in cmd or names & {'riseup-vpn', 'riseupvpn', 'riseup-vpn.launcher'}:
                found.append(int(pid))
        return found

    def save_state(self):
        tmp = STATE_FILE.with_suffix('.tmp')
        tmp.write_text(json.dumps(self.state, indent=2))
        os.chmod(tmp, 0o600)
        os.replace(tmp, STATE_FILE)

    def _pid_alive(self, pid):
        if not pid:
            return False
        try:
            os.kill(int(pid), 0)
        except OSError:
            return False
        try:
            text = Path('/proc/%d/stat' % int(pid)).read_text()
            state = text[text.rfind(')') + 2:].split()[0]
            if state == 'Z':
                try:
                    os.waitpid(int(pid), os.WNOHANG)
                except OSError:
                    pass
                return False
        except OSError:
            return False
        return True

    def _process_in_ns(self, pid):
        ino = self.state.get('ns_inode')
        return ino is not None and netns_inode('/proc/%s/ns/net' % pid) == ino

    def _netns_processes(self):
        ino = self.state.get('ns_inode')
        out = []
        if not ino:
            return out
        for pid in sorted(os.listdir('/proc')):
            if not pid.isdigit():
                continue
            if netns_inode('/proc/%s/ns/net' % pid) != ino:
                continue
            out.append({'pid': int(pid), 'cmd': self._proc_cmd(pid)[:300]})
        return out

    def spawn_in_ns(self, argv, env, chdir=None):
        full = [IP, 'netns', 'exec', NETNS, PYTHON, self.helper, 'enter',
                str(self.uid), str(self.gid), '--'] + list(argv)
        pid = os.fork()
        if pid == 0:
            try:
                os.setsid()
                if chdir and os.path.isdir(chdir):
                    os.chdir(chdir)
                os.execve(IP, full, env)
            except BaseException:
                os._exit(127)
        return pid

    def run_in_ns(self, argv, timeout=20):
        env = self.read_env_file()
        full = [IP, 'netns', 'exec', NETNS, PYTHON, self.helper, 'enter',
                str(self.uid), str(self.gid), '--'] + list(argv)
        cp = subprocess.run(full, capture_output=True, text=True, timeout=timeout, env=env)
        return {'rc': cp.returncode, 'out': cp.stdout[:8000], 'err': cp.stderr[:1000]}

    def _stale_cleanup(self):
        if not STATE_FILE.exists():
            return
        # If a live daemon answers on the control socket, do not touch it.
        test = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        test.settimeout(0.5)
        try:
            test.connect(str(CONTROL_SOCK))
            test.sendall(b'{"cmd":"status"}\n')
            if test.recv(1024):
                raise RuntimeError('An isolated RiseupVPN session is already active.')
        except RuntimeError:
            raise
        except Exception:
            pass
        finally:
            test.close()
        self.log('Removing stale tagged resources from an earlier session')
        try:
            self.state = json.loads(STATE_FILE.read_text())
        except Exception:
            self.state = {}
        report = self.cleanup()
        if not report.get('ok'):
            raise RuntimeError('Stale isolated session cleanup failed: %s' % '; '.join(report.get('errors', []))[:300])

    def setup(self):
        if os.geteuid() != 0:
            raise RuntimeError('The isolated RiseupVPN helper must run as root.')
        pk = os.environ.get('PKEXEC_UID')
        if pk is not None:
            try:
                if int(pk) != self.uid:
                    raise RuntimeError('Requested user does not match the authenticated caller.')
            except ValueError:
                raise RuntimeError('Invalid authenticated caller identity.')
        self.validate_paths()
        self._stale_cleanup()
        if not os.path.isdir('/var/run/netns'):
            os.makedirs('/var/run/netns', mode=0o755, exist_ok=True)
        if Path('/var/run/netns/' + NETNS).exists():
            raise RuntimeError('The isolated RiseupVPN network namespace already exists.')
        for name in (VETH_HOST, VETH_NS):
            if Path('/sys/class/net/' + name).exists():
                raise RuntimeError('Fixed interface already exists: ' + name)
        if STATE_DIR.exists() and any(STATE_DIR.iterdir()):
            raise RuntimeError('Helper state directory is not empty; remove stale state first.')
        if self._risen_processes_on_host():
            raise RuntimeError('RiseupVPN or OpenVPN is already running on the host. Quit it before '
                               'starting isolated protection.')
        riseup_bin = ''
        for candidate in RISEUP_CANDIDATES:
            if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
                riseup_bin = candidate
                break
        if not riseup_bin:
            raise RuntimeError('The official RiseupVPN app is not installed.')

        self.run_id = secrets.token_hex(8)
        self.tag = nft_tag(self.run_id)
        resolved = {}
        api_ips = []
        for host in ('api.black.riseup.net', 'static.riseup.net', 'downloads.leap.se'):
            ips = resolve_v4(host)
            if not ips:
                raise RuntimeError('Could not resolve ' + host)
            resolved[host] = ips
            for ip in ips:
                if ip not in api_ips:
                    api_ips.append(ip)
        gw_ips, gw_ports = fetch_gateways(self.excluded_locations)
        dns_ip = detect_bootstrap_dns()
        host_gw, host_dev = default_route()
        old_forward = run([SYSCTL, '-n', 'net.ipv4.ip_forward']).stdout.strip()
        if old_forward not in ('0', '1'):
            old_forward = '0'

        self.state = {
            'run_id': self.run_id, 'tag': self.tag,
            'netns': NETNS, 'veth_host': VETH_HOST, 'veth_ns': VETH_NS,
            'host_table': HOST_TABLE, 'guard_table': GUARD_TABLE,
            'host_ip': HOST_IP, 'ns_ip': NS_IP,
            'api_port': self.api_port, 'relay_port': self.relay_port,
            'uid': self.uid, 'gid': self.gid,
            'ip_forward_old': old_forward,
            'host_dev': host_dev, 'host_gw': host_gw,
            'bootstrap_dns': dns_ip,
            'api_ips': api_ips, 'gw_ips': gw_ips, 'gw_ports': gw_ports,
            'exclude_locations': self.excluded_locations,
            'relay_pid': None, 'vpn_pid': None, 'worker_pid': None,
            'tunnel_ip': None, 'dns_locked': False,
            'riseup_bin': riseup_bin,
            'original_routes': run_ip(['route', 'show', 'default']).stdout.strip(),
        }
        STATE_DIR.mkdir(mode=0o755, parents=True, exist_ok=True)
        USER_DIR.mkdir(mode=0o700, exist_ok=True)
        os.chown(USER_DIR, self.uid, self.gid)
        os.chmod(USER_DIR, 0o700)
        self.save_state()
        try:
            if old_forward != '1':
                run([SYSCTL, '-w', 'net.ipv4.ip_forward=1'])
            run_ip(['netns', 'add', NETNS])
            self.state['ns_inode'] = netns_inode('/var/run/netns/' + NETNS)
            self.save_state()
            run_ip(['link', 'add', VETH_HOST, 'type', 'veth', 'peer', 'name', VETH_NS])
            run_ip(['link', 'set', 'dev', VETH_HOST, 'alias', self.tag])
            run_ip(['link', 'set', VETH_NS, 'netns', NETNS])
            run_ip(['addr', 'add', HOST_ADDR, 'dev', VETH_HOST])
            run_ip(['link', 'set', VETH_HOST, 'up'])
            run_ip(['-4', 'addr', 'add', NS_ADDR, 'dev', VETH_NS], ns=True)
            run_ip(['link', 'set', VETH_NS, 'up'], ns=True)
            run_ip(['link', 'set', 'lo', 'up'], ns=True)
            run_ip(['route', 'add', 'default', 'via', NS_GW, 'dev', VETH_NS, 'metric', '200'], ns=True)
            for key in ('net.ipv6.conf.all.disable_ipv6', 'net.ipv6.conf.default.disable_ipv6',
                        'net.ipv6.conf.lo.disable_ipv6'):
                run([IP, 'netns', 'exec', NETNS, SYSCTL, '-w', key + '=1'], check=False)
            run([IP, 'netns', 'exec', NETNS, SYSCTL, '-w',
                 'net.ipv6.conf.%s.disable_ipv6=1' % VETH_NS], check=False)
            self.state['ns_inode'] = netns_inode('/var/run/netns/' + NETNS)
            self.ns_fd = os.open('/var/run/netns/' + NETNS, os.O_RDONLY | os.O_CLOEXEC)
            nft_host(host_rules(self.run_id, api_ips, gw_ips, gw_ports, [dns_ip], host_dev))
            nft_ns(guard_rules(self.run_id, api_ips, gw_ips, gw_ports, [dns_ip], self.relay_port))
            ETC_NETNS.mkdir(mode=0o755, parents=True, exist_ok=True)
            (STATE_DIR / 'empty').mkdir(mode=0o755, exist_ok=True)
            set_text(ETC_NETNS / 'resolv.conf', 'nameserver %s\n' % dns_ip, 0o644)
            set_text(ETC_NETNS / 'nsswitch.conf',
                     'passwd: files\ngroup: files\nshadow: files\n'
                     'hosts: files myhostname dns\nnetworks: files\n'
                     'protocols: files\nservices: files\n', 0o644)
            self.save_state()
            self.log('SETUP complete run_id=%s tag=%s ns_inode=%s' %
                     (self.run_id, self.tag, self.state['ns_inode']))
        except Exception:
            self.cleanup()
            raise

    def current_tunnel(self, require_up=False):
        out = run_ip(['-br', 'addr', 'show'], ns=True, check=False).stdout
        allowed = ('UP',) if require_up else ('UP', 'UNKNOWN')
        for line in out.splitlines():
            m = re.match(r'^(tun\d+)\s+(\S+)\s+(\d+\.\d+\.\d+\.\d+)/', line.strip())
            if m and m.group(2).upper() in allowed:
                return m.group(1), m.group(3)
        return '', ''

    def cmd_status(self):
        tunnel_dev, tunnel_ip = self.current_tunnel()
        worker_alive = self._pid_alive(self.worker_pid)
        worker_ready = worker_alive and os.path.exists(self.worker_socket)
        state = {
            'namespace': NETNS, 'relay_host': NS_IP, 'relay_port': self.relay_port,
            'api_port': self.api_port, 'worker_socket': self.worker_socket if worker_ready else '',
            'worker_ready': bool(worker_ready), 'tunnel': tunnel_dev,
            'tunnel_ip': tunnel_ip or self.state.get('tunnel_ip') or '',
            'dns_locked': bool(self.state.get('dns_locked')),
            'ip_forward_now': run([SYSCTL, '-n', 'net.ipv4.ip_forward'], check=False).stdout.strip(),
            'pids_alive': {
                'vpn': self._pid_alive(self.vpn_pid),
                'relay': self._pid_alive(self.relay_pid),
                'worker': worker_alive,
            },
        }
        return {'ok': True, 'state': state}

    def _proc_pid_for_marker(self, marker):
        alive = []
        for pid in os.listdir('/proc'):
            if pid.isdigit() and self._process_in_ns(pid) and marker in self._proc_cmd(pid):
                alive.append(int(pid))
        return alive

    def _kill_pid(self, pid):
        if not pid:
            return
        try:
            os.kill(int(pid), signal.SIGTERM)
        except OSError:
            pass
        deadline = time.time() + 4
        while time.time() < deadline:
            try:
                wpid, _ = os.waitpid(int(pid), os.WNOHANG)
                if wpid == int(pid):
                    return
            except (ChildProcessError, OSError):
                pass
            if not self._pid_alive(pid):
                return
            time.sleep(0.1)
        if self._pid_alive(pid):
            try:
                os.kill(int(pid), signal.SIGKILL)
            except OSError:
                pass
            time.sleep(0.2)
            try:
                os.waitpid(int(pid), os.WNOHANG)
            except OSError:
                pass

    def cmd_relay_start(self):
        if self._pid_alive(self.relay_pid):
            return {'ok': True, 'pid': self.relay_pid, 'host': NS_IP, 'port': self.relay_port}
        env = self.read_env_file()
        argv = [PYTHON, '-u', self.helper, 'relay', '--listen', NS_IP,
                '--listen-port', str(self.relay_port), '--target-port', str(self.api_port)]
        self.relay_pid = self.spawn_in_ns(argv, env, chdir=env.get('HOME'))
        self.state['relay_pid'] = self.relay_pid
        self.save_state()
        time.sleep(0.25)
        if not self._pid_alive(self.relay_pid):
            raise RuntimeError('The isolated API relay failed to start.')
        return {'ok': True, 'pid': self.relay_pid, 'host': NS_IP, 'port': self.relay_port}

    def cmd_launch_vpn(self):
        if self._pid_alive(self.vpn_pid):
            return {'ok': True, 'pid': self.vpn_pid}
        env = self.read_env_file()
        env.pop('QT_QPA_PLATFORM', None)
        binary = self.state.get('riseup_bin')
        if not binary:
            for candidate in RISEUP_CANDIDATES:
                if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
                    binary = candidate
                    break
        if not binary:
            raise RuntimeError('The official RiseupVPN app is not installed.')
        argv = [binary, '--web-api', '--web-port', str(self.api_port)]
        self.vpn_pid = self.spawn_in_ns(argv, env, chdir=env.get('HOME'))
        self.state['vpn_pid'] = self.vpn_pid
        self.save_state()
        time.sleep(0.2)
        if not self._pid_alive(self.vpn_pid):
            raise RuntimeError('RiseupVPN failed to start in the isolated namespace.')
        return {'ok': True, 'pid': self.vpn_pid}

    def cmd_lock_dns(self):
        for ips, table, ns in (([self.state['bootstrap_dns']], HOST_TABLE, False),
                               ([self.state['bootstrap_dns']], GUARD_TABLE, True)):
            for ip in ips:
                args = ['delete', 'element', 'inet', table, 'dns_v4', '{ %s }' % ip]
                (nft_cmd_ns(args, check=False) if ns else nft_cmd_host(args, check=False))
        host_set = nft_cmd_host(['list', 'set', 'inet', HOST_TABLE, 'dns_v4'], check=False).stdout
        ns_set = nft_cmd_ns(['list', 'set', 'inet', GUARD_TABLE, 'dns_v4'], check=False).stdout
        empty = ('elements' not in host_set) and ('elements' not in ns_set)
        self.state['dns_locked'] = empty
        self.save_state()
        if not empty:
            raise RuntimeError('The bootstrap DNS set is not empty after locking.')
        return {'ok': True, 'dns_locked': True}

    def _worker_rpc(self, request, timeout=4):
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        try:
            sock.connect(self.worker_socket)
            sock.sendall((json.dumps(request) + '\n').encode('utf-8'))
            raw = b''
            while b'\n' not in raw and len(raw) < 65536:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                raw += chunk
            return json.loads(raw.split(b'\n', 1)[0].decode('utf-8')) if raw.strip() else {}
        except Exception:
            return {}
        finally:
            sock.close()

    def cmd_start_worker(self):
        tunnel_dev, tunnel_ip = self.current_tunnel(require_up=True)
        if not tunnel_ip:
            raise RuntimeError('No active VPN tunnel was found inside the isolated namespace.')
        if not self._pid_alive(self.worker_pid):
            self.worker_pid = None
            if Path(self.worker_socket).exists() or Path(self.worker_socket).is_symlink():
                try:
                    Path(self.worker_socket).unlink()
                except OSError:
                    pass
        if self._pid_alive(self.worker_pid):
            if self.state.get('tunnel_ip') != tunnel_ip:
                response = self._worker_rpc({'cmd': 'rebind', 'bind_address': tunnel_ip})
                if not response.get('ok'):
                    self.log('Worker rebind failed; restarting worker')
                    self._kill_pid(self.worker_pid)
                    self.worker_pid = None
                    try:
                        if Path(self.worker_socket).exists():
                            Path(self.worker_socket).unlink()
                    except OSError:
                        pass
                else:
                    self.state['tunnel_ip'] = tunnel_ip
                    self.state['owned_tuns'] = list(dict.fromkeys(
                        self.state.get('owned_tuns', []) + [tunnel_dev]))
                    self.save_state()
                    return {'ok': True, 'pid': self.worker_pid, 'socket': self.worker_socket,
                            'tunnel_ip': tunnel_ip, 'rebound': True}
            elif os.path.exists(self.worker_socket):
                return {'ok': True, 'pid': self.worker_pid, 'socket': self.worker_socket,
                        'tunnel_ip': tunnel_ip}
            else:
                self._kill_pid(self.worker_pid)
                self.worker_pid = None
        if Path(self.worker_socket).exists() or Path(self.worker_socket).is_symlink():
            try:
                Path(self.worker_socket).unlink()
            except OSError:
                pass
        env = self.read_env_file()
        argv = [self.worker_python, '-u', '-I', '-S', '-B', self.worker_script,
                '--socket', self.worker_socket, '--bind-address', tunnel_ip,
                '--app-dir', self.app_dir, '--parent-pid', str(self.owner_pid)]
        self.worker_pid = self.spawn_in_ns(argv, env, chdir=env.get('HOME'))
        self.state['worker_pid'] = self.worker_pid
        self.state['tunnel_ip'] = tunnel_ip
        self.state['owned_tuns'] = list(dict.fromkeys(
            self.state.get('owned_tuns', []) + [tunnel_dev]))
        self.save_state()
        deadline = time.time() + 10
        while time.time() < deadline:
            if not self._pid_alive(self.worker_pid):
                raise RuntimeError('The torrent worker exited before creating its socket.')
            if os.path.exists(self.worker_socket):
                return {'ok': True, 'pid': self.worker_pid, 'socket': self.worker_socket,
                        'tunnel_ip': tunnel_ip}
            time.sleep(0.1)
        raise RuntimeError('The torrent worker socket did not appear.')

    def cmd_cleanup_stale_tun(self):
        ns_ino = self.state.get('ns_inode')
        if not ns_ino or netns_inode('/var/run/netns/' + NETNS) != ns_ino:
            raise RuntimeError('The isolated namespace ownership check failed.')
        alive = self._proc_pid_for_marker('LEAPOPENVPN')
        if alive:
            return {'ok': False, 'error': 'OpenVPN process is still alive.', 'pids': alive}
        links = run_ip(['-br', 'link', 'show'], ns=True, check=False).stdout
        removed, seen = [], []
        for line in links.splitlines():
            parts = line.split()
            if len(parts) < 2 or not re.fullmatch(r'tun\d+', parts[0]):
                continue
            name, st = parts[0], parts[1]
            seen.append({'name': name, 'state': st})
            if 'DOWN' not in st.upper():
                continue
            run_ip(['link', 'set', name, 'down'], ns=True, check=False)
            run_ip(['link', 'del', name], ns=True, check=False)
            check = run_ip(['link', 'show', 'dev', name], ns=True, check=False)
            if check.returncode != 0:
                removed.append(name)
                self.state['owned_tuns'] = list(dict.fromkeys(
                    self.state.get('owned_tuns', []) + [name]))
        if removed:
            self.save_state()
        return {'ok': True, 'removed': removed, 'seen': seen,
                'already_absent': not seen}

    def watchdog_tick(self):
        now = time.time()
        if now - self._watchdog_at < 0.5:
            return
        self._watchdog_at = now
        ns_ino = self.state.get('ns_inode')
        if not ns_ino or netns_inode('/var/run/netns/' + NETNS) != ns_ino:
            return
        if self._proc_pid_for_marker('LEAPOPENVPN'):
            self._stale_pending.clear()
            return
        links = run_ip(['-br', 'link', 'show'], ns=True, check=False).stdout
        for line in links.splitlines():
            parts = line.split()
            if len(parts) < 2 or not re.fullmatch(r'tun\d+', parts[0]):
                continue
            name, st = parts[0], parts[1]
            if 'DOWN' not in st.upper():
                continue
            first = self._stale_pending.setdefault(name, now)
            if now - first < 1.0:
                continue
            run_ip(['link', 'set', name, 'down'], ns=True, check=False)
            run_ip(['link', 'del', name], ns=True, check=False)
            check = run_ip(['link', 'show', 'dev', name], ns=True, check=False)
            if check.returncode != 0:
                self.log('WATCHDOG removed stale %s (OpenVPN not running)' % name)
                self.state['owned_tuns'] = list(dict.fromkeys(
                    self.state.get('owned_tuns', []) + [name]))
                self.state['watchdog_removed'] = self.state.get('watchdog_removed', 0) + 1
                self.save_state()
                self._stale_pending.pop(name, None)

    def cleanup(self):
        report = {'ok': True, 'removed': [], 'errors': []}
        if not self.state:
            try:
                self.state = json.loads(STATE_FILE.read_text())
            except Exception:
                self.state = {}
        tag = self.state.get('tag')
        ns_ino = self.state.get('ns_inode')
        self.log('CLEANUP start run_id=%s' % self.state.get('run_id'))
        # 1. Stop only processes positively identified by the recorded netns inode.
        if ns_ino:
            for pid in sorted(os.listdir('/proc')):
                if not pid.isdigit():
                    continue
                if netns_inode('/proc/%s/ns/net' % pid) == ns_ino:
                    try:
                        os.kill(int(pid), signal.SIGTERM)
                    except OSError:
                        pass
            time.sleep(0.7)
            for pid in sorted(os.listdir('/proc')):
                if not pid.isdigit():
                    continue
                if netns_inode('/proc/%s/ns/net' % pid) == ns_ino:
                    try:
                        os.kill(int(pid), signal.SIGKILL)
                    except OSError:
                        pass
            report['removed'].append('namespace processes')
        # 2. Host nft table: verify the comment tag matches before deleting.
        if self.state.get('host_table') == HOST_TABLE and tag:
            listed = nft_cmd_host(['list', 'table', 'inet', HOST_TABLE], check=False)
            if listed.returncode == 0:
                if ('comment "%s"' % tag) in listed.stdout:
                    nft_cmd_host(['delete', 'table', 'inet', HOST_TABLE], check=False)
                    report['removed'].append('host nft table ' + HOST_TABLE)
                else:
                    report['ok'] = False
                    report['errors'].append('host nft table tag mismatch; not deleted')
            else:
                report['removed'].append('host nft table already absent')
        # 3. Netns: verify inode and guard table comment tag before deleting.
        ns_path = '/var/run/netns/' + NETNS
        if self.state.get('netns') == NETNS and os.path.exists(ns_path):
            now_ino = netns_inode(ns_path)
            if ns_ino and now_ino == ns_ino:
                guard = run([IP, 'netns', 'exec', NETNS, NFT, 'list', 'table', 'inet', GUARD_TABLE],
                            check=False)
                if guard.returncode == 0 and tag and ('comment "%s"' % tag) not in guard.stdout:
                    report['ok'] = False
                    report['errors'].append('guard nft table tag mismatch; netns not deleted')
                else:
                    run_ip(['netns', 'del', NETNS], check=False)
                    report['removed'].append('netns ' + NETNS)
            else:
                report['ok'] = False
                report['errors'].append('netns inode mismatch; not deleted')
        # 4. Host veth: verify alias tag before deleting.
        if self.state.get('veth_host') == VETH_HOST and Path('/sys/class/net/' + VETH_HOST).exists():
            link = run_ip(['link', 'show', 'dev', VETH_HOST], check=False).stdout
            if tag and ('alias ' + tag) in link:
                run_ip(['link', 'del', VETH_HOST], check=False)
                report['removed'].append('veth ' + VETH_HOST)
            else:
                report['ok'] = False
                report['errors'].append('veth alias mismatch; not deleted')
        # 5. Restore IPv4 forwarding to the recorded original value.
        old_forward = self.state.get('ip_forward_old')
        if old_forward in ('0', '1'):
            run([SYSCTL, '-w', 'net.ipv4.ip_forward=' + old_forward], check=False)
            report['ip_forward_restored'] = old_forward
        # 6. Remove only our /etc/netns directory.
        if self.state.get('netns') == NETNS and ETC_NETNS.exists():
            shutil.rmtree(ETC_NETNS, ignore_errors=True)
            report['removed'].append(str(ETC_NETNS))
        # 7. Verify normal host state.
        default = run_ip(['route', 'show', 'default'], check=False).stdout.strip()
        report['host_default'] = default
        if self.state.get('host_dev') and ('dev ' + self.state['host_dev']) not in default:
            report['ok'] = False
            report['errors'].append('normal default route missing')
        report['ip_forward_now'] = run([SYSCTL, '-n', 'net.ipv4.ip_forward'], check=False).stdout.strip()
        if old_forward in ('0', '1') and report['ip_forward_now'] != old_forward:
            report['ok'] = False
            report['errors'].append('ip_forward not restored')
        try:
            if self.ns_fd is not None:
                os.close(self.ns_fd)
                self.ns_fd = None
        except OSError:
            pass
        if report['ok'] and self.state.get('run_id'):
            if not Path('/sys/class/net/' + VETH_HOST).exists() and not os.path.exists(ns_path):
                shutil.rmtree(STATE_DIR, ignore_errors=True)
        self.log('CLEANUP done ' + json.dumps(report))
        self.state = {}
        return report

    def dispatch(self, req):
        cmd = req.get('cmd') if isinstance(req, dict) else None
        if cmd == 'status':
            return self.cmd_status()
        if cmd == 'relay-start':
            return self.cmd_relay_start()
        if cmd == 'launch-vpn':
            return self.cmd_launch_vpn()
        if cmd == 'lock-dns':
            return self.cmd_lock_dns()
        if cmd == 'start-worker':
            return self.cmd_start_worker()
        if cmd == 'cleanup-stale-tun':
            return self.cmd_cleanup_stale_tun()
        if cmd in ('cleanup', 'quit'):
            result = self.cleanup()
            self.running = False
            return result
        return {'ok': False, 'error': 'Unsupported request.'}

    def serve(self):
        if CONTROL_SOCK.exists():
            CONTROL_SOCK.unlink()
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.server.bind(str(CONTROL_SOCK))
        os.chmod(CONTROL_SOCK, 0o600)
        os.chown(CONTROL_SOCK, self.uid, self.gid)
        self.server.listen(64)
        self.server.setblocking(False)
        self.log('DAEMON ready control=%s' % CONTROL_SOCK)
        while self.running:
            if self.deadline and time.time() > self.deadline:
                self.log('DAEMON timeout; cleaning up')
                self.cleanup()
                break
            if not self._pid_alive(self.owner_pid) or proc_starttime(self.owner_pid) != self.owner_start:
                self.log('DAEMON owner process gone; cleaning up')
                self.cleanup()
                break
            try:
                self.watchdog_tick()
            except Exception as exc:
                self.log('WATCHDOG error: %s' % exc)
            try:
                rlist, _, _ = select.select([self.server], [], [], 0.5)
            except Exception:
                break
            if not rlist:
                continue
            conn, _ = self.server.accept()
            try:
                conn.settimeout(5)
                cred = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
                _, peer_uid, _ = (int.from_bytes(cred[0:4], sys.byteorder),
                                  int.from_bytes(cred[4:8], sys.byteorder),
                                  int.from_bytes(cred[8:12], sys.byteorder))
                if peer_uid != self.uid:
                    conn.sendall(b'{"ok": false, "error": "peer uid mismatch"}\n')
                    continue
                raw = b''
                while len(raw) < MAX_CMD and b'\n' not in raw:
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    raw += chunk
                try:
                    req = json.loads(raw.split(b'\n', 1)[0].decode('utf-8'))
                    result = self.dispatch(req)
                except Exception as exc:
                    result = {'ok': False, 'error': str(exc)[:500]}
                conn.sendall((json.dumps(result) + '\n').encode('utf-8'))
            except Exception as exc:
                self.log('control error: %s' % exc)
            finally:
                try:
                    conn.close()
                except Exception:
                    pass
        try:
            self.server.close()
        except Exception:
            pass
        if not self.state:
            try:
                CONTROL_SOCK.unlink()
            except OSError:
                pass


def cleanup_from_state():
    if os.geteuid() != 0:
        raise SystemExit('cleanup requires administrator rights')
    if not STATE_FILE.exists():
        print(json.dumps({'ok': True, 'removed': [], 'note': 'no isolated RiseupVPN state file'}))
        return 0
    try:
        state = json.loads(STATE_FILE.read_text())
    except Exception as exc:
        raise SystemExit('invalid isolated state file: %s' % exc)
    args = argparse.Namespace(uid=state.get('uid', 0), gid=state.get('gid', 0),
                              api_port=state.get('api_port', 0), relay_port=state.get('relay_port', 0),
                              timeout=0, client_pid=0, client_start='', env_file='/dev/null',
                              worker_python='', worker_script='', app_dir='',
                              exclude_locations=state.get('exclude_locations', []))
    helper = IsolatedRiseup(args)
    helper.state = state
    result = helper.cleanup()
    print(json.dumps(result))
    return 0 if result.get('ok') else 1


def main(argv=None):
    parser = argparse.ArgumentParser(add_help=True)
    sub = parser.add_subparsers(dest='command')
    sub.add_parser('down')
    d = sub.add_parser('daemon')
    for name in ('uid', 'gid'):
        d.add_argument('--' + name, type=int, required=True)
    for name in ('api-port', 'relay-port'):
        d.add_argument('--' + name, type=int, required=True)
    for name in ('env-file', 'worker-python', 'worker-script', 'app-dir', 'client-start'):
        d.add_argument('--' + name, required=True)
    d.add_argument('--client-pid', type=int, required=True)
    d.add_argument('--timeout', type=int, default=43200)
    d.add_argument('--exclude-location', action='append', default=[], dest='exclude_locations')
    e = sub.add_parser('enter')
    e.add_argument('uid', type=int)
    e.add_argument('gid', type=int)
    e.add_argument('cmd', nargs=argparse.REMAINDER)
    r = sub.add_parser('relay')
    r.add_argument('--listen', required=True)
    r.add_argument('--listen-port', type=int, required=True)
    r.add_argument('--target-port', type=int, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == 'down':
            raise SystemExit(cleanup_from_state())
        if args.command == 'enter':
            cmd = list(args.cmd)
            if cmd and cmd[0] == '--':
                cmd = cmd[1:]
            enter_namespace(args.uid, args.gid, cmd)
            return 0
        if args.command == 'relay':
            run_relay(args.listen, args.listen_port, '127.0.0.1', args.target_port)
            return 0
        if args.command == 'daemon':
            helper = IsolatedRiseup(args)
            try:
                helper.setup()
                helper.serve()
            except (Exception, SystemExit) as exc:
                log('[riseup-helper] STOP: %r' % (exc,))
                try:
                    helper.cleanup()
                except Exception as exc2:
                    log('[riseup-helper] cleanup failed: %s' % exc2)
                return 1
            return 0
        parser.print_help()
        return 2
    except SystemExit:
        raise
    except Exception as exc:
        print(json.dumps({'ok': False, 'error': str(exc)[:300]}), file=sys.stderr)
        return 1


def _stop(signum, frame):
    raise SystemExit(0)


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    sys.exit(main())
