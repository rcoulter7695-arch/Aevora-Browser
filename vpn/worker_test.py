#!/usr/bin/env python3
# Copyright © 2026 Randall Coulter — GPL-3.0
"""Runs inside: unshare -Urn.  Starts the real torrent worker on a private
tunnel-like dummy address and exercises its JSON protocol with a real
.torrent file: add, status, pause, resume, limits, file listing, priority,
remove and shutdown.  No external network is used."""
import base64, json, os, shutil, socket, subprocess, sys, tempfile, time
from pathlib import Path


def rpc(path, payload, timeout=10.0):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    s.connect(path)
    s.sendall((json.dumps(payload) + '\n').encode())
    raw = b''
    while b'\n' not in raw:
        chunk = s.recv(65536)
        if not chunk:
            break
        raw += chunk
    s.close()
    return json.loads(raw.split(b'\n', 1)[0].decode())


def main():
    torrent_path = sys.argv[1]
    app_dir = sys.argv[2]
    worker_script = sys.argv[3]
    work = tempfile.mkdtemp(prefix='aevora-worker-test-')
    sock_path = os.path.join(work, 'worker.sock')
    save_dir = os.path.join(work, 'save')
    os.makedirs(save_dir)
    subprocess.run(['ip', 'link', 'add', 'dummy0', 'type', 'dummy'], check=True)
    subprocess.run(['ip', 'addr', 'add', '10.77.0.2/32', 'dev', 'dummy0'], check=True)
    subprocess.run(['ip', 'link', 'set', 'lo', 'up'], check=True)
    subprocess.run(['ip', 'link', 'set', 'dummy0', 'up'], check=True)
    worker = subprocess.Popen([sys.executable, worker_script, '--socket', sock_path,
                               '--bind-address', '10.77.0.2', '--app-dir', app_dir,
                               '--parent-pid', str(os.getpid())])
    try:
        end = time.time() + 8
        while not os.path.exists(sock_path):
            if worker.poll() is not None:
                raise RuntimeError('Worker exited early: %s' % worker.returncode)
            if time.time() > end:
                raise RuntimeError('Worker socket did not appear')
            time.sleep(0.1)
        assert rpc(sock_path, {'cmd': 'ping'}) == {'ok': True}
        encoded = base64.b64encode(Path(torrent_path).read_bytes()).decode()
        added = rpc(sock_path, {'cmd': 'add', 'source_type': 'torrent',
                                'source': encoded, 'save_path': save_dir})
        assert added.get('ok') and added.get('id'), added
        ident = added['id']
        end = time.time() + 8
        item = None
        while time.time() < end:
            st = rpc(sock_path, {'cmd': 'status', 'id': ident})
            item = st.get('item')
            if item and item.get('has_metadata') and item.get('name'):
                break
            time.sleep(0.15)
        assert item and item['name'] == 'rc16-worker-fixture', item
        assert item['errc_value'] == 0
        rpc(sock_path, {'cmd': 'pause', 'id': ident})
        assert rpc(sock_path, {'cmd': 'status', 'id': ident})['item']['paused'] is True
        rpc(sock_path, {'cmd': 'resume', 'id': ident})
        assert rpc(sock_path, {'cmd': 'status', 'id': ident})['item']['paused'] is False
        assert rpc(sock_path, {'cmd': 'limits', 'download_limit': 512, 'upload_limit': 64})['ok']
        info = rpc(sock_path, {'cmd': 'info', 'id': ident})
        assert info['ok'] and len(info['files']) == 1, info
        assert info['files'][0]['size'] == 65536, info
        assert rpc(sock_path, {'cmd': 'prioritize', 'id': ident, 'priorities': [0]})['ok']
        files_after = []
        end = time.time() + 3
        while time.time() < end:
            files_after = rpc(sock_path, {'cmd': 'info', 'id': ident})['files']
            if files_after and files_after[0]['priority'] == 0:
                break
            time.sleep(0.1)
        assert files_after[0]['priority'] == 0, files_after
        # Invalid input is rejected, not executed.
        bad = rpc(sock_path, {'cmd': 'add', 'source_type': 'magnet', 'source': 'not-a-magnet', 'save_path': save_dir})
        assert bad['ok'] is False
        assert rpc(sock_path, {'cmd': 'status_all'})['items'][0]['id'] == ident
        assert rpc(sock_path, {'cmd': 'remove', 'id': ident})['ok']
        assert rpc(sock_path, {'cmd': 'status_all'})['items'] == []
        assert rpc(sock_path, {'cmd': 'shutdown'})['ok']
        end = time.time() + 5
        while worker.poll() is None and time.time() < end:
            time.sleep(0.1)
        assert worker.poll() is not None, 'worker did not exit on shutdown'
        print('WORKER_OK add/status/pause/resume/limits/files/prioritize/remove/shutdown')
        return 0
    finally:
        if worker.poll() is None:
            worker.terminate()
            try:
                worker.wait(timeout=3)
            except Exception:
                worker.kill()
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    sys.exit(main())
