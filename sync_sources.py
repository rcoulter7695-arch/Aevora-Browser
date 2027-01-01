# Copyright 2026 Randall Coulter, GPL-3.0
"""Copy shared desktop runtime files from the authoritative desktop/ folder.

desktop/ is the source of truth for shared browser code. The Windows staging
folder (win/) and the AppImage staging folder (AppDir/usr/app/) keep copies
because packaging needs files in those trees. Keep platform-only files
(start.py, aegis.ico, python312._pth, etc.) untouched.

Run this after every shared edit and before packaging:
    python sync_sources.py
Use --check to verify the copies without writing.
"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / 'desktop'
TARGETS = [ROOT / 'win', ROOT / 'AppDir' / 'usr' / 'app']
SHARED = [
    'aegis.py', 'bookmark_ui.py', 'device_unlock.py', 'features.py',
    'importer.py', 'install_linux.py', 'launch.py', 'navigation.py',
    'nearby.py', 'pairing.py', 'passwords.py', 'player.py',
    'release_check.py', 'slim.py', 'transfers.py', 'update.py', 'vault.py',
    'backup.py', 'credential_store.py', 'printing.py', 'vpn.py', 'privado_app.py',
    'riseup_app.py',
    'fill.js', 'youtube.js', 'consent.js', 'scriptlets.js', 'filters.txt', 'channel.txt', 'aegis.png',
    'download_shield.py', 'malware_hashes.txt', 'download_blocklist.txt',
    'COPYRIGHT.txt', 'GPL.txt', 'LIBTORRENT-LICENSE.txt', 'NOTICE.txt',
]
# The desktop self-test also runs from the AppImage tree.
APP_ONLY = ['test.py']
# Shared web assets also used by the Android WebView build.
ANDROID_ASSETS = ['consent.js', 'youtube.js']
# Linux-only launchers are not part of the Windows staging tree.
WIN_ONLY_SKIP = {'install_linux.py', 'launch.py'}
# VPN installer/helper files are staged with the Linux AppImage app tree.
VPN_STAGE = ['aevora-vpn-helper.py', 'aevora-vpn-worker.py',
             'install-aevora-vpn.sh', 'uninstall-aevora-vpn.sh',
             'aevora-riseup-helper.py', 'install-aevora-riseup.sh',
             'uninstall-aevora-riseup.sh']


def plan():
    changes = []
    for target in TARGETS:
        for name in SHARED:
            if target == ROOT / 'win' and name in WIN_ONLY_SKIP:
                continue
            changes.append((SOURCE / name, target / name))
        if target == ROOT / 'AppDir' / 'usr' / 'app':
            for name in APP_ONLY:
                changes.append((SOURCE / name, target / name))
            for name in VPN_STAGE:
                changes.append((ROOT / 'vpn' / name, target / 'vpn' / name))
    for name in ANDROID_ASSETS:
        changes.append((SOURCE / name, ROOT / 'assets' / name))
    return changes


def main():
    check = '--check' in sys.argv[1:]
    missing = [str(src) for src, _ in plan() if not src.is_file()]
    if missing:
        sys.exit('Missing authoritative source files: ' + ', '.join(missing))
    stale = []
    for src, dst in plan():
        data = src.read_bytes()
        if dst.is_file() and dst.read_bytes() == data:
            continue
        stale.append(dst.relative_to(ROOT).as_posix())
        if not check:
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(data)
    if check:
        if stale:
            sys.exit('Out of date copies: ' + ', '.join(stale) + '. Run python sync_sources.py.')
        print('Desktop, win and AppImage sources match desktop/.')
    else:
        print(('Updated ' + ', '.join(stale)) if stale else 'All copies already match.')


if __name__ == '__main__':
    main()
