#!/usr/bin/env python3
# Copyright © 2026 Randall Coulter — GPL-3.0
"""Unprivileged, real WireGuard leak test (run inside: unshare -Urn).

Two nested network namespaces are joined by a veth pair.  The "client"
namespace mirrors Aevora's torrent namespace: one physical veth route,
one WireGuard interface, default route via WireGuard, IPv6 disabled and
the helper's generated nftables guard rules.  The "server" namespace has
a WireGuard server plus TCP/UDP listeners on both its physical and tunnel
addresses.  A direct physical connection must be dropped, the tunnel path
must work, and after WireGuard goes down nothing may leak.  No root
privileges and no external network are used.
"""
import importlib.util, json, os, shutil, socket, subprocess, sys, tempfile, time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load_helper():
    spec = importlib.util.spec_from_file_location('aevora_helper', HERE / 'aevora-vpn-helper.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def cmd(args, **kw):
    return subprocess.run(args, check=True, capture_output=True, text=True, **kw)


def genkey():
    private = cmd(['wg', 'genkey']).stdout.strip()
    public = subprocess.run(['wg', 'pubkey'], input=private + '\n', capture_output=True, text=True, check=True).stdout.strip()
    return private, public


def recv_exact(sock):
    data = b''
    while b'\n' not in data:
        chunk = sock.recv(1024)
        if not chunk:
            break
        data += chunk
    return data.decode().strip()


def child_mode():
    """Executed inside the child namespace created by `unshare -n`."""
    line = sys.stdin.readline()
    setup = json.loads(line)
    # The parent moves the veth peer into this namespace before sending setup.
    cmd(['ip', 'addr', 'add', '10.99.0.1/24', 'dev', 'phys1'])
    cmd(['ip', 'link', 'set', 'phys1', 'up'])
    cmd(['ip', 'link', 'set', 'lo', 'up'])
    tmp = tempfile.mkdtemp(prefix='aevora-netns-srv-')
    keyfile = Path(tmp) / 'srv.key'
    keyfile.write_text(setup['server_private'] + '\n')
    os.chmod(keyfile, 0o600)
    cmd(['ip', 'link', 'add', 'wgs', 'type', 'wireguard'])
    cmd(['wg', 'set', 'wgs', 'private-key', str(keyfile), 'listen-port', '51820',
         'peer', setup['client_public'], 'allowed-ips', '10.77.0.2/32'])
    cmd(['ip', 'addr', 'add', '10.77.0.1/24', 'dev', 'wgs'])
    cmd(['ip', 'link', 'set', 'wgs', 'up'])
    servers = []

    def tcp(addr, port, reply):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((addr, port))
        s.listen(4)
        servers.append(s)

        def loop():
            while True:
                try:
                    c, _ = s.accept()
                except OSError:
                    return
                try:
                    c.sendall(reply)
                except OSError:
                    pass
                c.close()
        import threading
        threading.Thread(target=loop, daemon=True).start()

    def udp(addr, port, reply):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind((addr, port))
        servers.append(s)

        def loop():
            while True:
                try:
                    data, peer = s.recvfrom(2048)
                except OSError:
                    return
                try:
                    s.sendto(reply, peer)
                except OSError:
                    pass
        import threading
        threading.Thread(target=loop, daemon=True).start()

    tcp('10.99.0.1', 8080, b'DIRECT')
    tcp('10.77.0.1', 8081, b'TUNNEL')
    udp('10.99.0.1', 5353, b'DNS_LEAK')
    udp('10.77.0.1', 5353, b'DNS_TUNNEL')
    print('READY', flush=True)
    for _ in range(300):
        if not sys.stdin.readline():
            break
    for s in servers:
        try:
            s.close()
        except OSError:
            pass
    shutil.rmtree(tmp, ignore_errors=True)


def attempt_tcp(addr, port, timeout=1.5):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect((addr, port))
        data = s.recv(64)
        return True, data
    except OSError as exc:
        return False, str(exc)
    finally:
        s.close()


def attempt_udp(addr, port, timeout=1.2):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        s.sendto(b'probe', (addr, port))
        data, _ = s.recvfrom(256)
        return True, data
    except OSError as exc:
        return False, str(exc)
    finally:
        s.close()


def parent_mode():
    helper = load_helper()
    server_private, server_public = genkey()
    client_private, client_public = genkey()
    python = shutil.which('python3') or sys.executable
    child = subprocess.Popen(['unshare', '-n', python, str(Path(__file__)), 'child'],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True)
    tmp = tempfile.mkdtemp(prefix='aevora-netns-client-')
    try:
        cmd(['ip', 'link', 'add', 'phys0', 'type', 'veth', 'peer', 'name', 'phys1'])
        cmd(['ip', 'link', 'set', 'phys1', 'netns', str(child.pid)])
        cmd(['ip', 'addr', 'add', '10.99.0.2/24', 'dev', 'phys0'])
        cmd(['ip', 'link', 'set', 'phys0', 'up'])
        cmd(['ip', 'link', 'set', 'lo', 'up'])
        child.stdin.write(json.dumps({'server_private': server_private, 'client_public': client_public}) + '\n')
        child.stdin.flush()
        line = child.stdout.readline().strip()
        if line != 'READY':
            raise RuntimeError('Child fixture did not start: ' + line + ' ' + child.stderr.read())
        for key in ('net.ipv6.conf.all.disable_ipv6', 'net.ipv6.conf.default.disable_ipv6',
                    'net.ipv6.conf.lo.disable_ipv6'):
            subprocess.run(['sysctl', '-w', key + '=1'], capture_output=True)
        keyfile = Path(tmp) / 'client.key'
        keyfile.write_text(client_private + '\n')
        os.chmod(keyfile, 0o600)
        cmd(['ip', 'link', 'add', 'wgc', 'type', 'wireguard'])
        cmd(['wg', 'set', 'wgc', 'private-key', str(keyfile), 'listen-port', '0',
             'peer', server_public, 'endpoint', '10.99.0.1:51820',
             'allowed-ips', '0.0.0.0/0', 'persistent-keepalive', '5'])
        cmd(['ip', 'addr', 'add', '10.77.0.2/24', 'dev', 'wgc'])
        cmd(['ip', 'link', 'set', 'wgc', 'up'])
        cmd(['ip', 'route', 'add', 'default', 'dev', 'wgc', 'metric', '10'])
        rules = helper.guard_rules(iface='wgc', endpoint_ip='10.99.0.1',
                                   endpoint_port=51820, veth='phys0')
        subprocess.run(['nft', '-f', '-'], input=rules, text=True, check=True)
        results = []
        # Wait up to 10s for the real WireGuard handshake and tunnel path.
        tunnel_ok = False
        for _ in range(40):
            ok, data = attempt_tcp('10.77.0.1', 8081, 0.5)
            if ok and data == b'TUNNEL':
                tunnel_ok = True
                break
            time.sleep(0.25)
        results.append(('wireguard_tunnel_works', tunnel_ok))
        # Direct physical path must be blocked while tunnel is up.
        ok, data = attempt_tcp('10.99.0.1', 8080, 1.0)
        results.append(('direct_physical_blocked', not ok))
        # Direct DNS/UDP to the physical path must be blocked; DNS via tunnel works.
        ok, data = attempt_udp('10.99.0.1', 5353, 1.0)
        results.append(('direct_dns_blocked', not ok))
        ok, data = attempt_udp('10.77.0.1', 5353, 2.0)
        results.append(('tunnel_dns_works', ok and data == b'DNS_TUNNEL'))
        # IPv6 must not leak: disabled, and no IPv6 connection is possible.
        v6_blocked = False
        try:
            s6 = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
            s6.settimeout(1.0)
            s6.connect(('2001:db8::1', 80))
            s6.close()
        except OSError:
            v6_blocked = True
        results.append(('ipv6_blocked', v6_blocked))
        addrs = subprocess.run(['ip', '-6', 'addr', 'show'], capture_output=True, text=True).stdout
        results.append(('ipv6_no_global_addresses', '2001:db8' not in addrs and 'inet6 2' not in addrs and 'inet6 3' not in addrs))
        # Kill switch: bring WireGuard down.  Direct physical path still blocked,
        # tunnel fails, and DNS to the physical path still gets no reply.
        cmd(['ip', 'link', 'set', 'wgc', 'down'])
        ok, _ = attempt_tcp('10.99.0.1', 8080, 1.0)
        results.append(('killswitch_direct_blocked_when_down', not ok))
        ok, _ = attempt_tcp('10.77.0.1', 8081, 1.0)
        results.append(('tunnel_unavailable_when_down', not ok))
        ok, _ = attempt_udp('10.99.0.1', 5353, 1.0)
        results.append(('killswitch_dns_blocked_when_down', not ok))
        ok, _ = attempt_udp('10.77.0.1', 5353, 1.0)
        results.append(('tunnel_dns_unavailable_when_down', not ok))
        failed = [name for name, passed in results if not passed]
        for name, passed in results:
            print(('PASS' if passed else 'FAIL') + ' ' + name)
        return 0 if not failed else 1
    finally:
        try:
            child.stdin.write('QUIT\n'); child.stdin.flush(); child.stdin.close()
        except Exception:
            pass
        try:
            child.wait(timeout=3)
        except Exception:
            child.kill()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'child':
        child_mode()
        sys.exit(0)
    sys.exit(parent_mode())
