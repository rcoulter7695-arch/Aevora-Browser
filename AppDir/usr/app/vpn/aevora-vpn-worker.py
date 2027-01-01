#!/usr/bin/env python3
# Copyright © 2026 Randall Coulter — GPL-3.0
"""Torrent worker executed inside the isolated VPN network namespace.

The helper drops privileges to the browser user before starting this file.
It opens a local UNIX socket (never a network socket) and talks newline JSON
with Aevora's main process.  All peer traffic uses the tunnel address and
WireGuard interface; the helper's nftables kill switch drops anything else.
"""
import argparse, base64, ipaddress, json, os, signal, socket, sys, time
from pathlib import Path

MAX_LINE = 32 * 1024 * 1024
DHT_ROUTERS = ('dht.libtorrent.org:25401', 'router.bittorrent.com:6881',
               'router.utorrent.com:6881', 'dht.transmissionbt.com:6881')
RECOVERY_STALL_SECONDS = 12.0
RECOVERY_COOLDOWN_SECONDS = 30.0
RECOVERY_ZERO_PEER_COOLDOWN_SECONDS = 2.0
RECOVERY_ZERO_PEER_RETRY_SECONDS = 1.0
RECOVERY_TRACKER_COOLDOWN_SECONDS = 30.0
RECOVERY_SLOW_RATE = 128 * 1024
RECOVERY_PROGRESS_STEP = 16 * 1024


def make_session(bind_address, app_dir=None):
    if app_dir:
        sys.path.insert(0, app_dir)
    import libtorrent as lt
    opts = dict(enable_ip_notifier=False, enable_upnp=False, enable_natpmp=False,
                enable_lsd=False, enable_dht=True, ssrf_mitigation=True,
                mixed_mode_algorithm=0, enable_incoming_utp=False,
                enable_outgoing_utp=False, connections_limit=500,
                unchoke_slots_limit=20, file_pool_size=100, listen_queue_size=30,
                dht_bootstrap_nodes=','.join(DHT_ROUTERS))
    opts['listen_interfaces'] = '%s:0' % bind_address
    opts['outgoing_interfaces'] = bind_address
    return lt.session(opts)


def _seconds(value):
    if value is None:
        return None
    if hasattr(value, 'total_seconds'):
        try:
            return float(value.total_seconds())
        except Exception:
            return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def new_recovery_state(now=None):
    now = time.monotonic() if now is None else float(now)
    return {'started': now, 'last_bytes': 0, 'last_progress': now,
            'last_recover': now - RECOVERY_COOLDOWN_SECONDS,
            'last_tracker_recover': now - RECOVERY_TRACKER_COOLDOWN_SECONDS,
            'recoveries': 0, 'paused': False, 'last_actions': []}


def recovery_due(status, state, now):
    if state is None:
        return False
    now = float(now)
    if bool(getattr(status, 'paused', False)):
        state['paused'] = True
        state['last_progress'] = now
        state['last_recover'] = min(state.get('last_recover', 0.0),
                                   now - RECOVERY_COOLDOWN_SECONDS)
        return False
    if state.get('paused'):
        state['paused'] = False
        state['started'] = now
        state['last_progress'] = now
        state['last_bytes'] = int(getattr(status, 'total_wanted_done', 0) or 0)
        return False
    if bool(getattr(status, 'is_finished', False)) or bool(getattr(status, 'is_seeding', False)):
        return False
    done = int(getattr(status, 'total_wanted_done', 0) or 0)
    total = int(getattr(status, 'total_wanted', 0) or 0)
    if total > 0 and done >= total:
        return False
    if done >= state.get('last_bytes', 0) + RECOVERY_PROGRESS_STEP:
        state['last_bytes'] = done
        state['last_progress'] = now
    quiet = now - state.get('last_progress', now)
    rate = int(getattr(status, 'download_payload_rate', 0) or 0)
    seeds = int(getattr(status, 'num_seeds', 0) or 0)
    peers = int(getattr(status, 'num_peers', 0) or 0)
    zero_peers = (peers + seeds) == 0 and rate == 0
    cooldown = (RECOVERY_ZERO_PEER_COOLDOWN_SECONDS if zero_peers
                else RECOVERY_COOLDOWN_SECONDS)
    if now - state.get('last_recover', 0.0) < cooldown:
        return False
    elapsed = now - state.get('started', now)
    if elapsed < RECOVERY_STALL_SECONDS:
        return (elapsed >= RECOVERY_ZERO_PEER_RETRY_SECONDS
                and quiet >= RECOVERY_ZERO_PEER_RETRY_SECONDS and zero_peers)
    return quiet >= RECOVERY_STALL_SECONDS or (
        quiet >= 6.0 and rate < RECOVERY_SLOW_RATE and seeds < 4 and peers < 8)


def recover_torrent(handle, session, status, state, now):
    actions = []
    now = float(now)
    try:
        running = bool(session is not None and
                       getattr(session, 'is_dht_running', lambda: False)())
        fn = getattr(handle, 'force_dht_announce', None)
        if running and callable(fn):
            fn()
            actions.append('dht')
    except Exception:
        pass
    try:
        announcing = bool(getattr(status, 'announcing_to_trackers', False))
        interval = _seconds(getattr(status, 'announce_interval', None)) or 0.0
        next_announce = _seconds(getattr(status, 'next_announce', None))
        respects_interval = interval > 0 and next_announce is not None and next_announce > 1.0
        fn = getattr(handle, 'force_reannounce', None)
        last_tracker = state.get('last_tracker_recover', -1e18)
        tracker_cool = now - last_tracker >= RECOVERY_TRACKER_COOLDOWN_SECONDS
        if not announcing and not respects_interval and callable(fn) and tracker_cool:
            # No ignore-min-interval flag: libtorrent still enforces tracker limits.
            fn()
            state['last_tracker_recover'] = now
            actions.append('tracker')
    except Exception:
        pass
    state['last_recover'] = now
    state['recoveries'] = state.get('recoveries', 0) + 1
    state['last_actions'] = actions
    return actions


class Worker:
    def __init__(self, bind_address, app_dir=None):
        self.bind_address = self._check_address(bind_address)
        self.session = make_session(self.bind_address, app_dir)
        self.handles = {}
        self.recovery = {}
        self.next_id = 1

    @staticmethod
    def _check_address(bind_address):
        ip = ipaddress.ip_address(str(bind_address))
        if ip.version != 4 or ip.is_loopback or ip.is_unspecified or ip.is_multicast:
            raise ValueError('Invalid tunnel bind address.')
        return str(ip)

    def add(self, req):
        import libtorrent as lt
        source_type = req.get('source_type')
        source = req.get('source')
        save_path = req.get('save_path')
        if not isinstance(save_path, str) or not save_path.startswith('/') or '\x00' in save_path or len(save_path) > 4096:
            raise ValueError('Invalid save path.')
        if source_type == 'magnet':
            if not isinstance(source, str) or not source.startswith('magnet:?') or len(source) > 65536:
                raise ValueError('Invalid magnet link.')
            p = lt.parse_magnet_uri(source)
        elif source_type == 'torrent':
            if not isinstance(source, str) or len(source) > MAX_LINE:
                raise ValueError('Invalid torrent file data.')
            try:
                raw = base64.b64decode(source, validate=True)
            except Exception:
                raise ValueError('Torrent file data is not valid base64.')
            if len(raw) > 16 * 1024 * 1024:
                raise ValueError('Torrent metadata exceeds 16 MiB.')
            p = lt.load_torrent_buffer(raw)
        else:
            raise ValueError('Unsupported torrent source.')
        p.save_path = save_path
        p.flags &= ~(lt.torrent_flags.paused | lt.torrent_flags.auto_managed)
        p.flags |= lt.torrent_flags.duplicate_is_error
        handle = self.session.add_torrent(p)
        try:
            handle.set_max_connections(100)
            handle.set_max_uploads(4)
        except Exception:
            self.session.remove_torrent(handle)
            raise
        try:
            handle.force_dht_announce()
        except Exception:
            pass
        ident = str(self.next_id)
        self.next_id += 1
        self.handles[ident] = handle
        self.recovery[ident] = new_recovery_state()
        return {'ok': True, 'id': ident}

    def maintenance(self, now=None):
        """Recover slow or stalled torrents without manual restarting."""
        now = time.monotonic() if now is None else float(now)
        for ident, handle in list(self.handles.items()):
            try:
                status = handle.status()
                state = self.recovery.get(ident)
                if state is None:
                    state = new_recovery_state(now)
                    self.recovery[ident] = state
                if recovery_due(status, state, now):
                    recover_torrent(handle, self.session, status, state, now)
            except Exception:
                pass

    def handle(self, req, name):
        ident = str(req.get('id', ''))
        if ident not in self.handles:
            raise ValueError('Unknown torrent.')
        handle = self.handles[ident]
        if name == 'pause':
            handle.pause()
            return {'ok': True}
        if name == 'resume':
            handle.resume()
            return {'ok': True}
        if name == 'remove':
            self.recovery.pop(ident, None)
            self.session.remove_torrent(handle)
            del self.handles[ident]
            return {'ok': True}
        if name == 'info':
            if not handle.status().has_metadata:
                raise ValueError('Wait for the torrent metadata to load.')
            ti = handle.torrent_file()
            fs = ti.files()
            try:
                priorities = list(handle.get_file_priorities())
            except Exception:
                priorities = list(handle.file_priorities())
            try:
                progresses = list(handle.file_progress())
            except Exception:
                progresses = [0.0] * ti.num_files()
            files = []
            for i in range(ti.num_files()):
                files.append({'path': fs.file_path(i), 'size': fs.file_size(i),
                              'progress': progresses[i] if i < len(progresses) else 0.0,
                              'priority': priorities[i] if i < len(priorities) else 0})
            return {'ok': True, 'name': ti.name(), 'files': files}
        if name == 'prioritize':
            priorities = req.get('priorities')
            if not isinstance(priorities, list) or len(priorities) > 100000:
                raise ValueError('Invalid file priorities.')
            vals = []
            for value in priorities:
                if not isinstance(value, int) or not 0 <= value <= 7:
                    raise ValueError('Invalid file priority value.')
                vals.append(value)
            if vals:
                handle.prioritize_files(vals)
            return {'ok': True}
        raise ValueError('Unsupported handle request.')

    def status_one(self, ident, handle):
        try:
            s = handle.status()
        except RuntimeError:
            return None
        return {
            'id': ident,
            'name': s.name,
            'errc_value': s.errc.value(),
            'errc_message': s.errc.message(),
            'is_seeding': bool(s.is_seeding),
            'is_finished': bool(s.is_finished),
            'paused': bool(s.paused),
            'has_metadata': bool(s.has_metadata),
            'progress': float(s.progress),
            'download_rate': int(s.download_rate),
            'upload_rate': int(s.upload_rate),
            'total_wanted': int(s.total_wanted),
            'total_wanted_done': int(s.total_wanted_done),
            'download_payload_rate': int(s.download_payload_rate),
            'num_seeds': int(s.num_seeds),
            'num_peers': int(s.num_peers),
            'all_time_upload': int(s.all_time_upload),
            'all_time_download': int(s.all_time_download),
            'num_complete': int(s.num_complete),
            'num_incomplete': int(s.num_incomplete),
            'announce_interval': _seconds(getattr(s, 'announce_interval', None)),
            'next_announce': _seconds(getattr(s, 'next_announce', None)),
            'announcing_to_trackers': bool(getattr(s, 'announcing_to_trackers', False)),
            'recovery_count': int((self.recovery.get(ident) or {}).get('recoveries', 0)),
        }

    def dispatch(self, req):
        if not isinstance(req, dict):
            raise ValueError('Invalid request.')
        cmd = req.get('cmd')
        if cmd == 'ping':
            return {'ok': True}
        if cmd == 'rebind':
            address = self._check_address(req.get('bind_address', ''))
            self.session.apply_settings({'listen_interfaces': '%s:0' % address,
                                         'outgoing_interfaces': address})
            self.bind_address = address
            return {'ok': True, 'bind_address': address}
        if cmd == 'add':
            return self.add(req)
        if cmd == 'status':
            ident = str(req.get('id', ''))
            if ident not in self.handles:
                raise ValueError('Unknown torrent.')
            item = self.status_one(ident, self.handles[ident])
            if item is None:
                raise ValueError('Torrent is no longer available.')
            return {'ok': True, 'item': item}
        if cmd == 'status_all':
            items = []
            for ident, handle in list(self.handles.items()):
                item = self.status_one(ident, handle)
                if item is not None:
                    items.append(item)
            return {'ok': True, 'items': items}
        if cmd == 'pause_all':
            for handle in self.handles.values():
                try:
                    handle.pause()
                except RuntimeError:
                    pass
            return {'ok': True}
        if cmd == 'resume_all':
            for handle in self.handles.values():
                try:
                    handle.resume()
                except RuntimeError:
                    pass
            return {'ok': True}
        if cmd == 'recover':
            self.maintenance()
            return {'ok': True, 'recoveries': {k: int((self.recovery.get(k) or {}).get('recoveries', 0))
                                               for k in self.handles}}
        if cmd == 'limits':
            down = req.get('download_limit', 0)
            up = req.get('upload_limit', 0)
            if not isinstance(down, int) or not isinstance(up, int) or down < 0 or up < 0:
                raise ValueError('Invalid limits.')
            self.session.apply_settings({'download_rate_limit': down * 1024,
                                         'upload_rate_limit': up * 1024})
            return {'ok': True}
        if cmd in ('pause', 'resume', 'remove', 'info', 'prioritize'):
            return self.handle(req, cmd)
        if cmd in ('shutdown', 'remove_all'):
            for handle in list(self.handles.values()):
                try:
                    self.session.remove_torrent(handle)
                except Exception:
                    pass
            self.handles.clear()
            self.recovery.clear()
            return {'ok': True, 'shutdown': cmd == 'shutdown'}
        raise ValueError('Unsupported request.')


def serve(socket_path, bind_address, app_dir=None, parent_pid=None):
    socket_path = Path(socket_path)
    if not socket_path.is_absolute() or len(str(socket_path)) > 100:
        raise ValueError('Invalid worker socket path.')
    if socket_path.exists() or socket_path.is_symlink():
        raise RuntimeError('Worker socket already exists.')
    worker = Worker(bind_address, app_dir)
    old_umask = os.umask(0o177)
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        server.bind(str(socket_path))
        os.umask(old_umask)
        os.chmod(socket_path, 0o600)
        server.listen(8)
        server.settimeout(0.5)
        running = True
        while running:
            try:
                worker.maintenance()
            except Exception:
                pass
            if parent_pid is not None:
                try:
                    os.kill(int(parent_pid), 0)
                except OSError:
                    break
            try:
                conn, _ = server.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                cred = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
                _, peer_uid, _ = (int.from_bytes(cred[0:4], sys.byteorder),
                                  int.from_bytes(cred[4:8], sys.byteorder),
                                  int.from_bytes(cred[8:12], sys.byteorder))
                if peer_uid not in (0, os.getuid()):
                    continue
                conn.settimeout(10)
                raw = b''
                while len(raw) < MAX_LINE and b'\n' not in raw:
                    chunk = conn.recv(65536)
                    if not chunk:
                        break
                    raw += chunk
                if b'\n' not in raw and len(raw) >= MAX_LINE:
                    response = {'ok': False, 'error': 'Request is too large.'}
                else:
                    try:
                        req = json.loads(raw.decode('utf-8')) if raw.strip() else {}
                        response = worker.dispatch(req)
                    except Exception as exc:
                        response = {'ok': False, 'error': str(exc)[:300]}
                data = (json.dumps(response) + '\n').encode('utf-8')
                conn.sendall(data)
                if response.get('shutdown'):
                    running = False
            except Exception:
                pass
            finally:
                try:
                    conn.close()
                except Exception:
                    pass
        try:
            worker.session.apply_settings({'enable_dht': False})
        except Exception:
            pass
    finally:
        os.umask(old_umask)
        try:
            server.close()
        except Exception:
            pass
        try:
            socket_path.unlink()
        except OSError:
            pass


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--socket', required=True)
    parser.add_argument('--bind-address', required=True)
    parser.add_argument('--app-dir', default=None)
    parser.add_argument('--parent-pid', type=int, default=None)
    args = parser.parse_args(argv)
    try:
        serve(args.socket, args.bind_address, args.app_dir, args.parent_pid)
        return 0
    except Exception as exc:
        print(str(exc)[:300], file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
