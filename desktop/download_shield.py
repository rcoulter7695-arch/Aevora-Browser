# Copyright 2026 Randall Coulter, GPL-3.0
"""Aevora Download Shield.

Local-only download scanning, staging, quarantine and signature status.
Nothing in this module uploads files, file hashes or URLs anywhere.

Statuses are intentionally limited to five user-facing values:
  Scanning, No Threats Detected, Threat Detected, Suspicious, Scan Unavailable
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import queue
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import uuid
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

try:
    from PyQt6.QtCore import QObject, pyqtSignal
except Exception:  # Core helpers stay importable without Qt in tests.
    class QObject:
        def __init__(self, *args, **kwargs):
            pass
    def pyqtSignal(*args, **kwargs):
        return None

SCANNING = 'Scanning'
CLEAN = 'No Threats Detected'
THREAT = 'Threat Detected'
SUSPICIOUS = 'Suspicious'
UNAVAILABLE = 'Scan Unavailable'
STATUSES = (SCANNING, CLEAN, THREAT, SUSPICIOUS, UNAVAILABLE)
TERMINAL = (CLEAN, THREAT, SUSPICIOUS, UNAVAILABLE)

EICAR_SHA256 = '275a021bbfb6489e54d471899f7db9d1663fc695ec2fe2a2c4538aabf651fd0f'

# High-risk executable and installer types. These are not automatically
# malware, but Aevora holds them in quarantine until the user explicitly
# restores them or a rescan clears them.
EXECUTABLE_EXTENSIONS = {
    '.exe', '.com', '.scr', '.pif', '.msi', '.msp', '.mst', '.cpl', '.hta',
    '.vbs', '.vbe', '.js', '.jse', '.wsf', '.wsh', '.ps1', '.psm1', '.bat',
    '.cmd', '.lnk', '.reg', '.jar', '.msc', '.gadget', '.application',
    '.appref-ms', '.sh', '.run', '.appimage', '.command', '.desktop', '.deb',
    '.rpm', '.dmg', '.pkg', '.apk',
}
DOCUMENT_EXTENSIONS = {
    '.pdf', '.doc', '.docx', '.xls', '.xlsx', '.ppt', '.pptx', '.rtf', '.odt',
    '.jpg', '.jpeg', '.png', '.gif', '.bmp', '.webp', '.txt', '.csv', '.md',
    '.mp3', '.mp4', '.mov', '.avi', '.mkv', '.flac', '.wav', '.ogg',
}
DOUBLE_EXT_RE = re.compile(
    r'(?i)\.(?:pdf|docx?|xlsx?|pptx?|jpe?g|png|gif|txt|csv|zip|rar|7z|mp3|mp4|'
    r'mov|avi|mkv)\.(?:exe|scr|com|bat|cmd|ps1|vbs|js|jse|jar|lnk|pif|hta|msi)$')
RANSOM_NAME_RE = re.compile(
    r'(?i)(how[ _-]?to[ _-]?decrypt|decrypt[ _-]?instructions|restore[ _-]?my[ _-]?files|'
    r'readme[ _-]?decrypt|ransom[ _-]?note|your[ _-]?files[ _-]?are[ _-]?encrypted|'
    r'files[ _-]?encrypted|decrypt[ _-]?your[ _-]?files)')
RANSOM_TEXT = (
    b'your files have been encrypted', b'all your files are encrypted',
    b'your files are encrypted', b'decrypt your files', b'pay the ransom',
)
CONTROL_RE = re.compile(r'[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]')
SAFE_SCHEMES = {'https', 'data', 'blob'}
ARCHIVE_MAX_ENTRIES = 2000
ARCHIVE_MAX_TOTAL = 1024 * 1024 * 1024          # 1 GiB declared uncompressed
ARCHIVE_MAX_RATIO = 200
ARCHIVE_RATIO_MIN_SIZE = 50 * 1024 * 1024       # ratio check after 50 MiB
ARCHIVE_MAX_NESTED = 16 * 1024 * 1024
ARCHIVE_MAX_DEPTH = 3
TORRENT_MAX_FILES = 5000

# Limit simultaneous external scanner runs process-wide. A single worker
# thread already serializes each DownloadShield queue; this guard also covers
# rescan races, multiple shield instances and UI-triggered scans. One scanner
# at a time keeps peak RAM bounded (ClamAV standalone loads a full database
# copy per invocation).
def _scan_limit_value():
    try:
        return max(1, min(4, int(os.environ.get('AEVORA_MAX_CONCURRENT_SCANS', '1'))))
    except (TypeError, ValueError):
        return 1

SCAN_CONCURRENCY_LIMIT = _scan_limit_value()
_SCAN_SEMAPHORE = threading.BoundedSemaphore(SCAN_CONCURRENCY_LIMIT)
_SCAN_STATS_LOCK = threading.Lock()
_SCAN_ACTIVE = 0
_SCAN_MAX_ACTIVE = 0


def scan_concurrency_stats():
    with _SCAN_STATS_LOCK:
        return {'limit': SCAN_CONCURRENCY_LIMIT, 'active': _SCAN_ACTIVE,
                'max_active': _SCAN_MAX_ACTIVE}


def reset_scan_concurrency_stats():
    global _SCAN_ACTIVE, _SCAN_MAX_ACTIVE
    with _SCAN_STATS_LOCK:
        _SCAN_ACTIVE = 0
        _SCAN_MAX_ACTIVE = 0


def data_root():
    base = os.environ.get('XDG_DATA_HOME')
    root = Path(base) if base else Path.home() / '.local' / 'share'
    return root / 'aegis' / 'download_shield'


def safe_filename(raw):
    """Return one harmless file name without path separators or controls."""
    name = str(raw or '').replace('\\', '/').split('/')[-1]
    name = CONTROL_RE.sub('', name).strip().rstrip('. ')
    if not name or name in ('.', '..'):
        name = 'download'
    if len(name.encode('utf-8')) > 180:
        p = Path(name)
        stem, suffix = p.stem[:120], p.suffix[:30]
        name = stem + suffix
    return name


def filename_warnings(raw):
    warnings = []
    raw = str(raw or '')
    if CONTROL_RE.search(raw):
        warnings.append('Filename contains control or text-direction characters')
    if raw.replace('\\', '/').split('/')[-1] in ('.', '..'):
        warnings.append('Filename contains a path traversal component')
    if '\\' in raw or '/' in raw:
        if any(part in ('..', '.') for part in raw.replace('\\', '/').split('/')):
            warnings.append('Filename contains a path traversal component')
    name = safe_filename(raw)
    lower = name.lower()
    p = Path(lower)
    if DOUBLE_EXT_RE.search(lower):
        warnings.append('Double file extension: ' + name)
    if p.suffix in EXECUTABLE_EXTENSIONS:
        warnings.append('Executable or installer file type: ' + p.suffix)
    if RANSOM_NAME_RE.search(name):
        warnings.append('Filename matches a ransomware note pattern')
    return warnings


def parse_url(raw):
    try:
        return urlsplit(str(raw or ''))
    except ValueError:
        return None


def _host_blocked(host, blocklist):
    host = (host or '').lower().rstrip('.')
    if not host:
        return False
    for entry in blocklist:
        entry = entry.lower().strip().rstrip('.')
        if not entry:
            continue
        if entry.startswith('.') and host.endswith(entry):
            return True
        if host == entry or host.endswith('.' + entry):
            return True
    return False


def load_line_set(*paths):
    items = []
    for path in paths:
        try:
            for line in Path(path).read_text(encoding='utf8').splitlines():
                line = line.lstrip('\ufeff').strip()
                if not line or line.startswith('#'):
                    continue
                if '#' in line:
                    line = line.split('#', 1)[0].strip()
                if line:
                    items.append(line)
        except OSError:
            pass
    return items


def load_known_hashes(*paths):
    return {line.lower() for line in load_line_set(*paths)
            if re.fullmatch(r'[0-9a-fA-F]{64}', line)}


def sniff_magic(header):
    if header.startswith(b'MZ') and len(header) >= 64:
        return 'Windows executable'
    if header.startswith(b'\x7fELF'):
        return 'Linux executable'
    if header[:4] in (b'\xfe\xed\xfa\xce', b'\xce\xfa\xed\xfe', b'\xfe\xed\xfa\xcf',
                      b'\xcf\xfa\xed\xfe', b'\xca\xfe\xba\xbe'):
        return 'macOS executable'
    if header.startswith(b'#!'):
        first = header.splitlines()[0][:80].decode('latin1', 'replace').lower()
        if any(x in first for x in ('sh', 'bash', 'zsh', 'dash', 'python', 'perl', 'ruby', 'node')):
            return 'Script'
    if header.startswith(b'PK\x03\x04'):
        return 'ZIP archive'
    if header.startswith(b'7z\xbc\xaf\x27\x1c'):
        return '7z archive'
    if header.startswith(b'Rar!\x1a\x07'):
        return 'RAR archive'
    if header.startswith(b'\x1f\x8b'):
        return 'gzip archive'
    if header.startswith(b'%PDF-'):
        return 'PDF document'
    if header.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'PNG image'
    if header.startswith(b'\xff\xd8\xff'):
        return 'JPEG image'
    if header.startswith(b'GIF87a') or header.startswith(b'GIF89a'):
        return 'GIF image'
    low = header[:512].lstrip().lower()
    if low.startswith((b'<!doctype html', b'<html', b'<script', b'<head', b'<body')):
        return 'HTML document'
    return ''


def magic_warnings(path, filename):
    warnings = []
    name = safe_filename(filename)
    ext = Path(name).suffix.lower()
    try:
        with open(path, 'rb') as fh:
            header = fh.read(512)
    except OSError:
        return ['File could not be read for type inspection']
    kind = sniff_magic(header)
    if not kind:
        return warnings
    executable_magic = kind in ('Windows executable', 'Linux executable', 'macOS executable')
    if executable_magic and ext not in EXECUTABLE_EXTENSIONS:
        warnings.append('Disguised file type: ' + (ext or 'no extension') + ' contains ' + kind)
    elif executable_magic and ext in DOCUMENT_EXTENSIONS:
        warnings.append('Disguised file type: ' + ext + ' contains ' + kind)
    elif kind == 'Script' and ext in DOCUMENT_EXTENSIONS:
        warnings.append('Disguised file type: ' + ext + ' contains a script')
    elif kind == 'HTML document' and ext in ('.pdf', '.jpg', '.jpeg', '.png', '.doc', '.docx', '.xls', '.xlsx'):
        warnings.append('Disguised file type: ' + ext + ' contains HTML')
    elif ext in EXECUTABLE_EXTENSIONS and not executable_magic and kind != 'Script':
        warnings.append('Executable file type: ' + ext)
    if ext in ('.zip', '.jar', '.docx', '.xlsx', '.pptx') and kind and kind != 'ZIP archive':
        if executable_magic:
            warnings.append('Disguised file type: ' + ext + ' contains ' + kind)
    if ext not in EXECUTABLE_EXTENSIONS and not executable_magic and kind in ('7z archive', 'RAR archive'):
        pass
    return warnings


def _unsafe_archive_name(name):
    if not name:
        return False
    fixed = name.replace('\\', '/')
    if fixed.startswith('/') or re.match(r'^[A-Za-z]:', fixed):
        return True
    return any(part == '..' for part in fixed.split('/'))


def _inspect_zip_bytes(data, depth, warnings, seen):
    if depth > ARCHIVE_MAX_DEPTH:
        warnings.append('Archive nesting is too deep')
        return
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            _inspect_zipfile(zf, depth, warnings)
    except Exception:
        warnings.append('Archive could not be inspected safely')


def _inspect_zipfile(zf, depth, warnings):
    infos = zf.infolist()
    if len(infos) > ARCHIVE_MAX_ENTRIES:
        warnings.append('Archive contains too many entries (archive bomb protection)')
    total = 0
    ratio_hit = False
    for info in infos:
        name = info.filename
        if _unsafe_archive_name(name):
            warnings.append('Archive contains an unsafe path traversal entry: ' + name[:100])
        mode = (info.external_attr >> 16) & 0xffff
        if mode and stat.S_ISLNK(mode):
            warnings.append('Archive contains an unsafe symbolic link: ' + name[:100])
        if info.flag_bits & 0x1:
            warnings.append('Archive is encrypted and cannot be fully scanned')
        total += max(0, info.file_size)
        if info.file_size > ARCHIVE_RATIO_MIN_SIZE and info.compress_size > 0:
            if info.file_size / info.compress_size > ARCHIVE_MAX_RATIO:
                ratio_hit = True
        inner = Path(name.rstrip('/')).name.lower()
        if Path(inner).suffix in EXECUTABLE_EXTENSIONS:
            warnings.append('Archive contains an executable file: ' + name[:100])
        if name.lower().endswith('.zip') and depth < ARCHIVE_MAX_DEPTH:
            if info.file_size <= ARCHIVE_MAX_NESTED and not (info.flag_bits & 0x1):
                try:
                    nested = zf.read(info)
                    _inspect_zip_bytes(nested, depth + 1, warnings, None)
                except Exception:
                    warnings.append('Nested archive could not be inspected safely')
        elif name.lower().endswith(('.rar', '.7z', '.tar', '.tgz', '.gz')) and depth < ARCHIVE_MAX_DEPTH:
            warnings.append('Archive contains a nested archive that is checked by the malware scanner limits')
    if total > ARCHIVE_MAX_TOTAL:
        warnings.append('Archive expands beyond the safe size limit (archive bomb protection)')
    if ratio_hit:
        warnings.append('Archive compression ratio is unsafe (archive bomb protection)')


def _inspect_tarfile(tf, warnings):
    count = 0
    total = 0
    for member in tf:
        count += 1
        if count > ARCHIVE_MAX_ENTRIES:
            warnings.append('Archive contains too many entries (archive bomb protection)')
            break
        if _unsafe_archive_name(member.name):
            warnings.append('Archive contains an unsafe path traversal entry: ' + member.name[:100])
        if member.issym() or member.islnk():
            warnings.append('Archive contains an unsafe symbolic link: ' + member.name[:100])
        if member.ischr() or member.isblk() or member.isfifo():
            warnings.append('Archive contains an unsafe special file: ' + member.name[:100])
        total += max(0, int(member.size or 0))
        if total > ARCHIVE_MAX_TOTAL:
            warnings.append('Archive expands beyond the safe size limit (archive bomb protection)')
            break
        inner = Path(member.name.rstrip('/')).name.lower()
        if Path(inner).suffix in EXECUTABLE_EXTENSIONS:
            warnings.append('Archive contains an executable file: ' + member.name[:100])
        if member.isfile() and member.size > ARCHIVE_RATIO_MIN_SIZE and member.size > ARCHIVE_MAX_TOTAL // 2:
            warnings.append('Archive inner file is very large (archive bomb protection)')


def archive_warnings(path):
    """Inspect archive metadata without extracting any entry to disk."""
    warnings = []
    lower = str(path).lower()
    try:
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as zf:
                _inspect_zipfile(zf, 0, warnings)
            return warnings
    except Exception:
        warnings.append('Archive could not be inspected safely')
        return warnings
    try:
        with open(path, 'rb') as fh:
            head = fh.read(512)
        # Compressed tar streams can decompress without bound during header
        # reads. ClamAV checks those with scan-size limits instead; only raw
        # tar metadata is walked here.
        compressed = head.startswith((b'\x1f\x8b', b'BZh', b'\xfd7zXZ', b'\x28\xb5\x2f\xfd'))
        is_tar = lower.endswith('.tar') or head[257:262] == b'ustar'
        if is_tar and not compressed:
            with tarfile.open(path, 'r:') as tf:
                _inspect_tarfile(tf, warnings)
        return warnings
    except Exception:
        pass
    return warnings


def content_warnings(path, filename):
    """Look for small, specific ransomware-note indicators in text/scripts."""
    warnings = []
    name = safe_filename(filename)
    ext = Path(name).suffix.lower()
    try:
        with open(path, 'rb') as fh:
            head = fh.read(512)
            kind = sniff_magic(head)
            if kind not in ('Script', 'HTML document') and ext not in ('.txt', '.md', '.html', '.htm', '.xml', '.json'):
                return warnings
            data = (head + fh.read(256 * 1024)).lower()
    except OSError:
        return warnings
    hits = sum(1 for phrase in RANSOM_TEXT if phrase in data)
    if hits >= 2:
        warnings.append('Content contains ransomware-note phrases')
    return warnings


def _dedupe(items):
    out = []
    for item in items:
        if item and item not in out:
            out.append(item)
    return out


def scan_target_info(path, filename=None):
    """Return quick local heuristic warnings for one file (no subprocess)."""
    path = Path(path)
    name = filename or path.name
    warnings = []
    warnings += filename_warnings(name)
    if path.is_symlink():
        warnings.append('Symbolic links are not opened or followed')
        return _dedupe(warnings)
    if not path.is_file():
        warnings.append('Path is not a regular file')
        return _dedupe(warnings)
    warnings += magic_warnings(path, name)
    warnings += archive_warnings(path)
    warnings += content_warnings(path, name)
    return _dedupe(warnings)


def sha256_file(path):
    h = hashlib.sha256()
    size = 0
    with open(path, 'rb') as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            h.update(chunk)
    return h.hexdigest(), size


def _run_command(cmd, timeout):
    """Run a scanner without a shell. Never executes the inspected file."""
    kwargs = dict(stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                  errors='replace', stdin=subprocess.DEVNULL)
    if os.name == 'nt':
        kwargs['creationflags'] = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    else:
        kwargs['start_new_session'] = True
    proc = subprocess.Popen(cmd, **kwargs)
    try:
        out, err = proc.communicate(timeout=timeout)
        return proc.returncode, out or '', err or '', False
    except subprocess.TimeoutExpired:
        try:
            if os.name == 'nt':
                proc.kill()
            else:
                os.killpg(proc.pid, 9)
        except OSError:
            pass
        try:
            out, err = proc.communicate(timeout=3)
        except Exception:
            out, err = '', ''
        return None, out or '', err or '', True


def _defender_command():
    candidates = []
    if os.name == 'nt':
        for env in ('ProgramFiles', 'ProgramFiles(x86)'):
            base = os.environ.get(env)
            if base:
                candidates.append(Path(base) / 'Windows Defender' / 'MpCmdRun.exe')
        platform = Path(os.environ.get('ProgramData', r'C:\ProgramData')) / 'Microsoft' / 'Windows Defender' / 'Platform'
        try:
            versions = sorted([p for p in platform.iterdir() if p.is_dir()],
                              key=lambda p: p.name, reverse=True)
            candidates += [v / 'MpCmdRun.exe' for v in versions[:4]]
        except OSError:
            pass
        found = shutil.which('MpCmdRun.exe')
        if found:
            candidates.append(Path(found))
    for c in candidates:
        if c.is_file():
            return c
    return None


def _clamscan_command():
    for name in ('clamscan', 'clamscan.exe'):
        found = shutil.which(name)
        if found:
            return found
    return None


def _clamdscan_command():
    for name in ('clamdscan', 'clamdscan.exe'):
        found = shutil.which(name)
        if found:
            return found
    return None


def _clamdscan_config_args():
    custom = os.environ.get('AEVORA_CLAMDSCAN_CONFIG')
    if custom and Path(custom).is_file():
        return ['--config-file=' + str(Path(custom))]
    return []


_CLAMD_CACHE = {'key': None, 'at': 0.0, 'ok': False, 'detail': ''}
_CLAMD_CACHE_LOCK = threading.Lock()


def clamd_available(refresh=False):
    """Return True when a local shared clamd responds to clamdscan --ping."""
    command = _clamdscan_command()
    if not command:
        return False
    config_args = _clamdscan_config_args()
    key = (command, tuple(config_args))
    now = time.monotonic()
    with _CLAMD_CACHE_LOCK:
        if (not refresh and _CLAMD_CACHE.get('key') == key and
                now - float(_CLAMD_CACHE.get('at') or 0) < 5.0):
            return bool(_CLAMD_CACHE.get('ok'))
    ok = False
    detail = ''
    try:
        code, out, err, timed_out = _run_command([command] + config_args + ['--ping', '1'], 3)
        text = ((out or '') + '\n' + (err or '')).strip()
        ok = (not timed_out and code == 0 and ('PONG' in text.upper() or not text))
        if not ok:
            detail = (text or ('exit code %s' % code))[:160]
    except Exception as exc:
        detail = str(exc)[:160]
    with _CLAMD_CACHE_LOCK:
        _CLAMD_CACHE.update({'key': key, 'at': time.monotonic(), 'ok': ok, 'detail': detail})
    return ok


def reset_clamd_cache():
    with _CLAMD_CACHE_LOCK:
        _CLAMD_CACHE.update({'key': None, 'at': 0.0, 'ok': False, 'detail': ''})


def _clamav_dirs():
    dirs = []
    custom = os.environ.get('AEVORA_CLAMAV_DIR')
    if custom:
        dirs.append(Path(custom))
    if os.name == 'nt':
        for env in ('ProgramFiles', 'ProgramFiles(x86)'):
            base = os.environ.get(env)
            if base:
                dirs.append(Path(base) / 'ClamAV' / 'database')
        dirs.append(Path(os.environ.get('ProgramData', r'C:\ProgramData')) / 'ClamAV' / 'database')
        dirs.append(Path.home() / '.clamav')
    else:
        dirs += [Path('/var/lib/clamav'), Path('/usr/local/share/clamav'),
                 Path.home() / '.local' / 'share' / 'clamav']
    return dirs


def clamav_database_info():
    newest = None
    newest_path = None
    for folder in _clamav_dirs():
        try:
            for pattern in ('daily.*', 'main.*', 'bytecode.*'):
                for p in folder.glob(pattern):
                    if p.is_file() and not p.name.endswith('.sign'):
                        m = p.stat().st_mtime
                        if newest is None or m > newest:
                            newest = m
                            newest_path = p
        except OSError:
            pass
    if newest is None:
        return {'present': False, 'path': '', 'date': '', 'age_days': None}
    age = max(0.0, (time.time() - newest) / 86400.0)
    return {'present': True, 'path': str(newest_path),
            'date': time.strftime('%Y-%m-%d', time.localtime(newest)),
            'age_days': round(age, 1)}


def _signature_age_text(db):
    age = db.get('age_days')
    if age is None:
        return ''
    if age > 7:
        return ' (%d days old, outdated — update signatures)' % int(round(age))
    if age >= 1:
        return ' (%d days old)' % int(round(age))
    return ' (less than 1 day old)'


def clamav_install_info(which=None):
    """Return the user-approved package-manager command for Linux ClamAV.

    Nothing is executed here. The GUI asks for explicit confirmation before
    starting pkexec; no shell is used. Returns available=False when ClamAV is
    already installed, another platform is active, or no supported installer
    or administrator prompt exists.
    """
    which = which or shutil.which
    if os.name == 'nt' or not sys.platform.startswith('linux'):
        return {'available': False, 'supported': False, 'display': '',
                'manager': '', 'argv': [], 'note': ''}
    if _clamscan_command():
        return {'available': False, 'supported': False, 'display': '',
                'manager': '', 'argv': [], 'note': 'ClamAV is already installed.'}
    installers = [
        ('pacman', ['pacman', '-S', '--needed', '--noconfirm', 'clamav'],
         'sudo pacman -S --needed clamav'),
        ('apt-get', ['apt-get', 'install', '-y', 'clamav', 'clamav-freshclam'],
         'sudo apt-get install -y clamav clamav-freshclam'),
        ('dnf', ['dnf', 'install', '-y', 'clamav', 'clamav-update'],
         'sudo dnf install -y clamav clamav-update'),
        ('zypper', ['zypper', '--non-interactive', 'install', 'clamav'],
         'sudo zypper --non-interactive install clamav'),
        ('apk', ['apk', 'add', 'clamav'], 'sudo apk add clamav'),
    ]
    for manager, args, display in installers:
        if which(manager):
            pkexec = which('pkexec')
            argv = [pkexec] + args if pkexec else []
            return {'available': bool(argv), 'supported': True,
                    'display': display, 'manager': manager, 'argv': argv,
                    'note': '' if argv else 'Administrator prompt (pkexec) was not found. Run the displayed command in a terminal.'}
    return {'available': False, 'supported': True, 'display': '', 'manager': '',
            'argv': [], 'note': 'No supported Linux package manager was found. Install the clamav package with your system tools.'}


def detect_scanner():
    """Return local scanner availability. Does not spawn Python or install tools."""
    if os.name == 'nt':
        defender = _defender_command()
        if defender:
            return {'backend': 'Microsoft Defender', 'command': str(defender),
                    'available': True, 'message': 'Microsoft Defender is built into Windows.'}
        clam = _clamscan_command()
        if clam:
            db = clamav_database_info()
            if db['present']:
                return {'backend': 'ClamAV', 'command': clam, 'available': True,
                        'message': 'ClamAV signatures: ' + db['date'] + _signature_age_text(db)}
            return {'backend': 'ClamAV', 'command': clam, 'available': False,
                    'message': 'ClamAV signature database not found. Run freshclam or enable clamav-freshclam.'}
        return {'backend': '', 'command': '', 'available': False,
                'message': 'No supported scanner found. Install ClamAV or use Windows Defender.'}
    clam = _clamscan_command()
    clamd = _clamdscan_command()
    db = clamav_database_info()
    daemon = bool(clamd and clamd_available())
    if daemon:
        message = 'shared ClamAV service (clamd) — one database in memory'
        if db['present']:
            message += ' • signatures: ' + db['date'] + _signature_age_text(db)
        else:
            message += ' • local signature database metadata not found'
        return {'backend': 'ClamAV', 'command': clam or clamd, 'available': True,
                'daemon': True, 'daemon_command': clamd, 'message': message}
    if not clam:
        if clamd:
            return {'backend': 'ClamAV', 'command': clamd, 'available': False, 'daemon': False,
                    'message': 'ClamAV shared service (clamd) is not running. Start clamav-daemon or install clamscan.'}
        return {'backend': '', 'command': '', 'available': False,
                'message': 'ClamAV is not installed. Install the clamav package to enable scanning.'}
    if not db['present']:
        return {'backend': 'ClamAV', 'command': clam, 'available': False, 'daemon': False,
                'message': 'ClamAV signature database not found. Run freshclam or enable clamav-freshclam.'}
    return {'backend': 'ClamAV', 'command': clam, 'available': True, 'daemon': False,
            'message': 'ClamAV signatures: ' + db['date'] + _signature_age_text(db)}


class DownloadShield(QObject):
    updated = pyqtSignal(str)
    signature_status = pyqtSignal(object)
    install_status = pyqtSignal(object)
    activity = pyqtSignal(bool)

    def __init__(self, parent=None, root=None, enabled=None, auto_update=None,
                 scan_timeout=60, scanner=None, update_runner=None,
                 installer=None, bundled_hashes=True):
        super().__init__(parent)
        self.root = Path(root) if root else data_root()
        self.staging_root = self.root / 'staging'
        self.quarantine_dir = self.root / 'quarantine'
        self.records_path = self.root / 'records.json'
        self._lock = threading.RLock()
        self._records = {}
        self._active = 0
        self._queue = queue.Queue()
        self._worker = None
        self.scan_timeout = float(scan_timeout)
        self._enabled_override = enabled
        self._auto_override = auto_update
        self._scan_override = scanner
        self._update_runner = update_runner
        self._install_runner = installer
        self._update_running = False
        self._install_running = False
        self._last_activity = False
        self._update_elevate = False
        self._service_running = False
        self._signature_status_path = self.root / 'signature_status.json'
        self._update_status = self._load_signature_status()
        module_dir = Path(__file__).resolve().parent
        bundled_paths = [module_dir / 'malware_hashes.txt'] if bundled_hashes else []
        self._known_hashes = load_known_hashes(*bundled_paths, self.root / 'malware_hashes.txt')
        self._url_blocklist = load_line_set(module_dir / 'download_blocklist.txt',
                                            self.root / 'download_blocklist.txt')
        try:
            for d in (self.root, self.staging_root, self.quarantine_dir):
                d.mkdir(parents=True, exist_ok=True, mode=0o700)
                try:
                    os.chmod(d, 0o700)
                except OSError:
                    pass
        except OSError:
            pass
        self._load_records()
        self._cleanup_staging()

    # ---- settings ---------------------------------------------------------
    def _pref(self, key, default):
        try:
            from PyQt6.QtCore import QSettings
            s = QSettings('Aegis', 'Browser')
            return s.value(key, default, type=bool)
        except Exception:
            return default

    def is_enabled(self):
        if self._enabled_override is not None:
            return bool(self._enabled_override)
        return bool(self._pref('shieldEnabled', True))

    def auto_update_enabled(self):
        if self._auto_override is not None:
            return bool(self._auto_override)
        return bool(self._pref('shieldAutoUpdate', True))

    # ---- persistence ------------------------------------------------------
    def _load_records(self):
        try:
            data = json.loads(self.records_path.read_text(encoding='utf8'))
            if isinstance(data, dict):
                for rid, rec in data.items():
                    if isinstance(rec, dict) and rec.get('id') == rid and rec.get('status') in STATUSES:
                        self._records[rid] = rec
            elif isinstance(data, list):
                for rec in data:
                    if isinstance(rec, dict) and rec.get('id') and rec.get('status') in STATUSES:
                        self._records[str(rec['id'])] = rec
        except Exception:
            pass
        # Stale in-progress records from a previous crash are not trusted as clean.
        for rec in self._records.values():
            if rec.get('status') == SCANNING:
                rec['status'] = UNAVAILABLE
                rec['reason'] = 'Scan was interrupted before it finished'
        self._trim()

    def _trim(self):
        clean = sorted([r for r in self._records.values() if r.get('status') == CLEAN],
                       key=lambda r: r.get('created', 0), reverse=True)
        remove = {r['id'] for r in clean[100:]}
        for rid in remove:
            self._records.pop(rid, None)

    def _save_records(self):
        with self._lock:
            self._trim()
            payload = {rid: rec for rid, rec in self._records.items()}
        tmp = None
        try:
            self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
            fd, tmp = tempfile.mkstemp(dir=self.root, prefix='records-', suffix='.json')
            with os.fdopen(fd, 'w', encoding='utf8') as fh:
                json.dump(payload, fh, indent=2, sort_keys=True)
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.records_path)
            tmp = None
        except Exception:
            pass
        finally:
            if tmp:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass

    def _cleanup_staging(self):
        try:
            for child in self.staging_root.iterdir():
                if child.is_dir():
                    shutil.rmtree(child, ignore_errors=True)
                else:
                    try:
                        child.unlink()
                    except OSError:
                        pass
        except OSError:
            pass

    # ---- URL and filename checks -----------------------------------------
    def check_download_url(self, url, filename='', mime='', redirect_chain=None):
        """Check the download URL, recent redirect chain and suggested name.

        Returns {'allowed': bool, 'reason': str, 'warnings': [str]}.
        Hash checks happen after staging because the bytes do not exist yet.
        """
        name = safe_filename(filename)
        warnings = filename_warnings(filename)
        chain = [u for u in (redirect_chain or []) if u]
        if url and url not in chain:
            chain.append(url)
        for raw in chain:
            parts = parse_url(raw)
            if parts is None:
                return {'allowed': False, 'reason': 'Download address is not a valid URL.', 'warnings': warnings}
            scheme = (parts.scheme or '').lower()
            if scheme not in SAFE_SCHEMES:
                return {'allowed': False,
                        'reason': 'Download blocked: insecure or unsupported address scheme (' + (scheme or 'unknown') + ').',
                        'warnings': warnings}
            if parts.username is not None or parts.password is not None:
                return {'allowed': False,
                        'reason': 'Download blocked: the address contains login details.', 'warnings': warnings}
            host = (parts.hostname or '').lower()
            if scheme == 'https' and not host:
                return {'allowed': False, 'reason': 'Download blocked: the address has no host.', 'warnings': warnings}
            if _host_blocked(host, self._url_blocklist):
                return {'allowed': False,
                        'reason': 'Download blocked: the host is on the local blocked list (' + host + ').',
                        'warnings': warnings}
            if host.startswith('xn--') or '.xn--' in host:
                warnings.append('Download address uses a punycode host name')
        lower = name.lower()
        p = Path(lower)
        if DOUBLE_EXT_RE.search(lower):
            warnings.append('Double file extension: ' + name)
        if p.suffix in EXECUTABLE_EXTENSIONS:
            warnings.append('Executable or installer file type: ' + p.suffix)
        if RANSOM_NAME_RE.search(name):
            warnings.append('Filename matches a ransomware note pattern')
        return {'allowed': True, 'reason': '', 'warnings': _dedupe(warnings)}

    # ---- staging and records ---------------------------------------------
    def stage_target(self, destination):
        """Create a private staging directory and return (dir, staged_path)."""
        destination = Path(destination)
        sid = uuid.uuid4().hex[:16]
        stage_dir = self.staging_root / sid
        stage_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            os.chmod(stage_dir, 0o700)
        except OSError:
            pass
        stage_path = stage_dir / (sid + '.stage')
        return stage_dir, stage_path

    def add_known_hash(self, digest):
        digest = str(digest or '').lower()
        if re.fullmatch(r'[0-9a-f]{64}', digest):
            with self._lock:
                self._known_hashes.add(digest)

    def submit_web(self, stage_path, destination, name='', source_url='',
                   mime='', warnings=None, kind='web'):
        stage_path = Path(stage_path)
        destination = Path(destination)
        rid = uuid.uuid4().hex[:16]
        parts = parse_url(source_url)
        host = (parts.hostname or '').lower() if parts else ''
        scheme = (parts.scheme or '').lower() if parts else ''
        rec = {
            'id': rid, 'kind': 'metadata' if kind == 'metadata' else 'web',
            'name': safe_filename(name or destination.name),
            'status': SCANNING, 'reason': '', 'findings': [], 'warnings': _dedupe(warnings or []),
            'size': 0, 'sha256': '', 'source_host': host, 'source_scheme': scheme,
            'dest': str(destination), 'stage': str(stage_path), 'final_path': '',
            'quarantine_path': '', 'quarantined_files': [], 'delivered': False,
            'restored': False, 'restored_to': '', 'scanner': '',
            'created': time.time(), 'updated': time.time(), 'completed': None,
        }
        with self._lock:
            self._records[rid] = rec
        self._save_records()
        self._enqueue(('web', rid))
        self._emit_updated(rid)
        return rid

    def submit_torrent(self, folder, name=''):
        folder = Path(folder)
        rid = uuid.uuid4().hex[:16]
        rec = {
            'id': rid, 'kind': 'torrent', 'name': safe_filename(name or folder.name),
            'status': SCANNING, 'reason': '', 'findings': [], 'warnings': [],
            'size': 0, 'sha256': '', 'source_host': '', 'source_scheme': '',
            'dest': str(folder), 'folder': str(folder), 'final_path': '',
            'quarantine_path': '', 'quarantined_files': [], 'delivered': False,
            'restored': False, 'restored_to': '', 'scanner': '',
            'created': time.time(), 'updated': time.time(), 'completed': None,
        }
        with self._lock:
            self._records[rid] = rec
        self._save_records()
        self._enqueue(('torrent', rid))
        self._emit_updated(rid)
        return rid

    def rescan(self, rid):
        with self._lock:
            rec = self._records.get(rid)
            if not rec:
                return False
            rec['status'] = SCANNING
            rec['reason'] = 'Rescanning…'
            rec['updated'] = time.time()
            rec['warnings'] = []
            rec['findings'] = []
        self._save_records()
        self._enqueue(('rescan', rid))
        self._emit_updated(rid)
        return True

    def restore(self, rid, destination=None):
        """Explicit user restore: move quarantined files back to a chosen path."""
        with self._lock:
            rec = self._records.get(rid)
            if not rec:
                return None
        if rec.get('kind') in ('web', 'metadata'):
            q = rec.get('quarantine_path')
            if not q or not Path(q).is_file():
                return None
            dest = Path(destination or rec.get('dest') or (Path.home() / 'Downloads' / rec.get('name', 'download')))
            dest = dest.expanduser()
            if dest.exists():
                dest = self._unique_path(dest)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(q), str(dest))
            with self._lock:
                rec['quarantine_path'] = ''
                rec['restored'] = True
                rec['restored_to'] = str(dest)
                rec['updated'] = time.time()
            self._save_records()
            self._emit_updated(rid)
            return str(dest)
        if rec.get('kind') == 'torrent':
            folder = Path(rec.get('folder') or rec.get('dest') or '')
            restored = []
            remaining = []
            for item in list(rec.get('quarantined_files') or []):
                q = Path(item.get('quarantine_path', ''))
                original = Path(item.get('original_path', ''))
                if not q.is_file():
                    continue
                try:
                    original.resolve().relative_to(folder.resolve())
                except Exception:
                    remaining.append(item)
                    continue
                original.parent.mkdir(parents=True, exist_ok=True)
                target = original if not original.exists() else self._unique_path(original)
                try:
                    shutil.move(str(q), str(target))
                    restored.append(str(target))
                except OSError:
                    remaining.append(item)
            with self._lock:
                rec['quarantined_files'] = remaining
                rec['restored'] = bool(restored)
                rec['restored_to'] = '; '.join(restored)
                rec['updated'] = time.time()
            self._save_records()
            self._emit_updated(rid)
            return rec['restored_to']
        return None

    @staticmethod
    def _unique_path(path):
        path = Path(path)
        for i in range(1, 1000):
            candidate = path.with_name(path.stem + ' (' + str(i) + ')' + path.suffix)
            if not candidate.exists():
                return candidate
        return path.with_name(path.name + '.' + uuid.uuid4().hex[:6])

    def delete(self, rid):
        with self._lock:
            rec = self._records.get(rid)
            if not rec:
                return False
            paths = []
            if rec.get('quarantine_path'):
                paths.append(rec['quarantine_path'])
            for item in rec.get('quarantined_files') or []:
                if item.get('quarantine_path'):
                    paths.append(item['quarantine_path'])
            self._records.pop(rid, None)
        for p in paths:
            try:
                Path(p).unlink(missing_ok=True)
            except OSError:
                pass
        self._save_records()
        self._emit_updated(rid)
        return True

    # ---- worker -----------------------------------------------------------
    def _enqueue(self, job):
        with self._lock:
            self._active += 1
            self._start_worker()
        self._queue.put(job)
        self._set_activity(True)

    def _start_worker(self):
        if self._worker is not None and self._worker.is_alive():
            return
        self._worker = threading.Thread(target=self._worker_loop, name='AevoraDownloadShield', daemon=True)
        self._worker.start()

    def _worker_loop(self):
        while True:
            job = self._queue.get()
            try:
                if job is None:
                    return
                kind, rid = job
                try:
                    if kind == 'web':
                        self._process_web(rid)
                    elif kind == 'torrent':
                        self._process_torrent(rid)
                    elif kind == 'rescan':
                        self._process_rescan(rid)
                except Exception as exc:
                    self._fail_record(rid, 'Scan failed safely: ' + str(exc)[:160])
            finally:
                self._queue.task_done()
                with self._lock:
                    self._active = max(0, self._active - 1)
                    idle = self._active == 0
                if idle:
                    self._set_activity(False)

    def _set_activity(self, active):
        if active != self._last_activity:
            self._last_activity = active
            try:
                self.activity.emit(active)
            except Exception:
                pass

    def wait(self, timeout=30):
        """Wait for queued jobs in tests and shutdown paths without UI blocking."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self._lock:
                if self._active == 0:
                    return True
            time.sleep(0.02)
        return False

    def _emit_updated(self, rid):
        try:
            self.updated.emit(rid)
        except Exception:
            pass

    def _update_record(self, rid, **fields):
        with self._lock:
            rec = self._records.get(rid)
            if not rec:
                return None
            rec.update(fields)
            rec['updated'] = time.time()
            return dict(rec)

    def _fail_record(self, rid, reason, status=UNAVAILABLE):
        with self._lock:
            rec = self._records.get(rid)
            if not rec:
                return
            if rec.get('kind') in ('web', 'metadata'):
                stage = Path(rec.get('stage', ''))
                if stage.is_file():
                    q = self._move_to_quarantine(stage, rid)
                    if q:
                        rec['quarantine_path'] = str(q)
            rec.update(status=status, reason=reason, updated=time.time(), completed=time.time())
        self._save_records()
        self._emit_updated(rid)

    def _move_to_quarantine(self, src, rid, suffix=''):
        src = Path(src)
        if not src.is_file() or src.is_symlink():
            return None
        qdir = self.quarantine_dir
        qdir.mkdir(parents=True, exist_ok=True, mode=0o700)
        dest = qdir / (rid + suffix + '.bin')
        i = 1
        while dest.exists():
            i += 1
            dest = qdir / (rid + suffix + '-' + str(i) + '.bin')
        try:
            if os.stat(src).st_dev == os.stat(qdir).st_dev:
                os.replace(src, dest)
            else:
                shutil.move(str(src), str(dest))
            os.chmod(dest, 0o600)
        except OSError:
            return None
        try:
            if src.parent != self.staging_root and src.parent.parent == self.staging_root:
                src.parent.rmdir()
        except OSError:
            pass
        return dest

    def _scan(self, target, recursive=False):
        """Return {'status','reason','findings','scanner'} for a file or folder."""
        global _SCAN_ACTIVE, _SCAN_MAX_ACTIVE
        with _SCAN_SEMAPHORE:
            with _SCAN_STATS_LOCK:
                _SCAN_ACTIVE += 1
                _SCAN_MAX_ACTIVE = max(_SCAN_MAX_ACTIVE, _SCAN_ACTIVE)
            try:
                return self._scan_locked(target, recursive)
            finally:
                with _SCAN_STATS_LOCK:
                    _SCAN_ACTIVE = max(0, _SCAN_ACTIVE - 1)

    def _scan_locked(self, target, recursive=False):
        """Run one scan; caller holds the process-wide scan concurrency slot."""
        if self._scan_override is not None:
            try:
                result = self._scan_override(Path(target), recursive)
            except subprocess.TimeoutExpired:
                return {'status': SUSPICIOUS, 'reason': 'Scan timed out', 'findings': [], 'scanner': 'test'}
            except TimeoutError:
                return {'status': SUSPICIOUS, 'reason': 'Scan timed out', 'findings': [], 'scanner': 'test'}
            except Exception as exc:
                return {'status': UNAVAILABLE, 'reason': 'Scanner failed: ' + str(exc)[:160],
                        'findings': [], 'scanner': 'test'}
            if isinstance(result, dict):
                result.setdefault('findings', [])
                result.setdefault('reason', '')
                result.setdefault('scanner', 'test')
                return result
            return {'status': UNAVAILABLE, 'reason': 'Scanner returned no result', 'findings': [], 'scanner': 'test'}
        info = detect_scanner()
        if not info.get('available'):
            return {'status': UNAVAILABLE, 'reason': info.get('message') or 'Scanner unavailable',
                    'findings': [], 'scanner': info.get('backend') or ''}
        backend = info.get('backend')
        if backend == 'ClamAV':
            if info.get('daemon') and info.get('daemon_command'):
                result = self._scan_clamd(Path(info['daemon_command']), target, recursive)
                if result.get('status') != UNAVAILABLE:
                    return result
                # The shared service can stop between detection and scanning.
                # Fall back to one-shot clamscan only when it is installed.
                clam = _clamscan_command()
                if not clam:
                    return result
                fallback = self._scan_clamav(Path(clam), target, recursive)
                if fallback.get('status') != UNAVAILABLE:
                    return fallback
                return result
            return self._scan_clamav(Path(info['command']), target, recursive)
        if backend == 'Microsoft Defender':
            return self._scan_defender(Path(info['command']), target, recursive)
        return {'status': UNAVAILABLE, 'reason': 'No supported scanner found', 'findings': [], 'scanner': ''}

    def _scan_clamav(self, command, target, recursive):
        cmd = [
            str(command), '--no-summary', '--infected', '--stdout',
            '--scan-archive=yes', '--heuristic-alerts=yes',
            '--alert-exceeds-max=yes', '--alert-encrypted=yes',
            '--max-filesize=256M', '--max-scansize=512M', '--max-files=10000',
            '--max-recursion=5', '--max-dir-recursion=10',
            '--max-scantime=' + str(int(self.scan_timeout * 1000)),
        ]
        if recursive:
            cmd.append('-r')
        cmd.append(str(target))
        try:
            code, out, err, timed_out = _run_command(cmd, self.scan_timeout + 5)
        except FileNotFoundError:
            return {'status': UNAVAILABLE, 'reason': 'ClamAV (clamscan) was not found',
                    'findings': [], 'scanner': 'ClamAV'}
        if timed_out:
            return {'status': SUSPICIOUS, 'reason': 'Scan timed out after ' + str(int(self.scan_timeout)) + ' seconds',
                    'findings': [], 'scanner': 'ClamAV'}
        findings = []
        for line in out.splitlines():
            line = line.strip()
            if not line.endswith(' FOUND'):
                continue
            body = line[:-6]
            if ': ' not in body:
                continue
            path_part, sig = body.rsplit(': ', 1)
            heuristic = sig.lower().startswith(('heuristics.', 'pua.'))
            findings.append({'file': path_part, 'signature': sig.strip(), 'heuristic': heuristic})
        if code == 1 and findings:
            threat = [f for f in findings if not f['heuristic']]
            if threat:
                reason = 'Malware detected: ' + ', '.join(sorted({f['signature'] for f in threat})[:4])
                return {'status': THREAT, 'reason': reason, 'findings': findings, 'scanner': 'ClamAV'}
            reason = 'Archive or scan limit warning: ' + ', '.join(sorted({f['signature'] for f in findings})[:4])
            return {'status': SUSPICIOUS, 'reason': reason, 'findings': findings, 'scanner': 'ClamAV'}
        if code == 0:
            return {'status': CLEAN, 'reason': 'ClamAV found no threats', 'findings': [], 'scanner': 'ClamAV'}
        detail = ''
        for line in reversed((err or out).splitlines()):
            line = line.strip()
            if line and not line.startswith(('LibClamAV Warning', '***')):
                detail = line
                break
        reason = 'ClamAV could not complete the scan'
        if detail:
            reason += ': ' + detail[:160]
        elif code is not None:
            reason += ' (exit code ' + str(code) + ')'
        return {'status': UNAVAILABLE, 'reason': reason, 'findings': [], 'scanner': 'ClamAV'}

    def _scan_clamd(self, command, target, recursive):
        cmd = [str(command)] + _clamdscan_config_args() + [
            '--no-summary', '--infected', '--stdout', '--stream']
        cmd.append(str(target))
        try:
            code, out, err, timed_out = _run_command(cmd, self.scan_timeout + 5)
        except FileNotFoundError:
            return {'status': UNAVAILABLE, 'reason': 'ClamAV shared service client (clamdscan) was not found',
                    'findings': [], 'scanner': 'ClamAV shared service'}
        label = 'ClamAV shared service'
        if timed_out:
            return {'status': SUSPICIOUS, 'reason': 'Scan timed out after ' + str(int(self.scan_timeout)) + ' seconds',
                    'findings': [], 'scanner': label}
        text = (out or '') + '\n' + (err or '')
        if ('could not connect' in text.lower() or 'connection refused' in text.lower() or
                'no such file or directory' in text.lower()):
            detail = ''
            for line in reversed(text.splitlines()):
                line = line.strip()
                if line and not line.startswith(('LibClamAV Warning', '***')):
                    detail = line
                    break
            return {'status': UNAVAILABLE,
                    'reason': 'ClamAV shared service is not running' + (': ' + detail[:140] if detail else ''),
                    'findings': [], 'scanner': label}
        findings = []
        for line in out.splitlines():
            line = line.strip()
            if not line.endswith(' FOUND'):
                continue
            body = line[:-6]
            if ': ' not in body:
                continue
            path_part, sig = body.rsplit(': ', 1)
            heuristic = sig.lower().startswith(('heuristics.', 'pua.'))
            findings.append({'file': path_part, 'signature': sig.strip(), 'heuristic': heuristic})
        if code == 1 and findings:
            threat = [f for f in findings if not f['heuristic']]
            if threat:
                reason = 'Malware detected: ' + ', '.join(sorted({f['signature'] for f in threat})[:4])
                return {'status': THREAT, 'reason': reason, 'findings': findings, 'scanner': label}
            reason = 'Archive or scan limit warning: ' + ', '.join(sorted({f['signature'] for f in findings})[:4])
            return {'status': SUSPICIOUS, 'reason': reason, 'findings': findings, 'scanner': label}
        if code == 0:
            return {'status': CLEAN, 'reason': 'ClamAV shared service found no threats',
                    'findings': [], 'scanner': label}
        detail = ''
        for line in reversed(text.splitlines()):
            line = line.strip()
            if line and not line.startswith(('LibClamAV Warning', '***')):
                detail = line
                break
        reason = 'ClamAV shared service could not complete the scan'
        if detail:
            reason += ': ' + detail[:160]
        elif code is not None:
            reason += ' (exit code ' + str(code) + ')'
        return {'status': UNAVAILABLE, 'reason': reason, 'findings': [], 'scanner': label}

    def _scan_defender(self, command, target, recursive):
        cmd = [str(command), '-Scan', '-ScanType', '3', '-File', str(target), '-DisableRemediation']
        try:
            code, out, err, timed_out = _run_command(cmd, max(self.scan_timeout, 90))
        except FileNotFoundError:
            return {'status': UNAVAILABLE, 'reason': 'Microsoft Defender (MpCmdRun.exe) was not found',
                    'findings': [], 'scanner': 'Microsoft Defender'}
        if timed_out:
            return {'status': SUSPICIOUS, 'reason': 'Microsoft Defender scan timed out',
                    'findings': [], 'scanner': 'Microsoft Defender'}
        text = (out or '') + '\n' + (err or '')
        if code == 0:
            return {'status': CLEAN, 'reason': 'Microsoft Defender found no threats',
                    'findings': [], 'scanner': 'Microsoft Defender'}
        if code == 2:
            findings = []
            for m in re.finditer(r'(?im)(?:threat|malware)\s*(?:name)?\s*[:=]\s*(.+)', text):
                sig = m.group(1).strip()
                if sig and len(sig) < 200:
                    findings.append({'file': str(target), 'signature': sig, 'heuristic': False})
            if not findings:
                findings.append({'file': str(target), 'signature': 'Microsoft Defender detection', 'heuristic': False})
            return {'status': THREAT, 'reason': 'Microsoft Defender detected: ' + findings[0]['signature'],
                    'findings': findings, 'scanner': 'Microsoft Defender'}
        detail = ''
        for line in reversed(text.splitlines()):
            if line.strip():
                detail = line.strip()
                break
        return {'status': UNAVAILABLE,
                'reason': 'Microsoft Defender could not complete the scan' + (': ' + detail[:160] if detail else ''),
                'findings': [], 'scanner': 'Microsoft Defender'}

    # ---- web download processing -----------------------------------------
    def _process_web(self, rid):
        with self._lock:
            rec = dict(self._records.get(rid) or {})
        if not rec:
            return
        stage = Path(rec.get('stage', ''))
        if not self.is_enabled():
            self._fail_record(rid, 'Download Shield is disabled')
            return
        if not stage.is_file() or stage.is_symlink():
            self._fail_record(rid, 'Staged download file is missing')
            return
        warnings = list(rec.get('warnings') or [])
        try:
            digest, size = sha256_file(stage)
        except OSError as exc:
            self._fail_record(rid, 'Could not read downloaded file: ' + str(exc)[:120])
            return
        with self._lock:
            real = self._records.get(rid)
            if real is not None:
                real['sha256'] = digest
                real['size'] = size
        if digest in self._known_hashes:
            self._finish_web(rid, THREAT, 'Matches a known malicious file hash (SHA-256)', [], 'Local hash list')
            return
        warnings += scan_target_info(stage, rec.get('name', ''))
        warnings = _dedupe(warnings)
        result = self._scan(stage, False)
        self._finish_web(rid, result['status'], result['reason'], result['findings'],
                         result.get('scanner', ''), warnings=warnings)

    def _finish_web(self, rid, status, reason, findings, scanner, warnings=None):
        with self._lock:
            rec = self._records.get(rid)
            if not rec:
                return
            warnings = _dedupe((rec.get('warnings') or []) + (warnings or []))
            if status == CLEAN and warnings:
                status = SUSPICIOUS
                reason = '; '.join(warnings[:3])
            rec['warnings'] = warnings
            rec['findings'] = findings or []
            rec['scanner'] = scanner or ''
            rec['reason'] = reason
            rec['completed'] = time.time()
            stage = Path(rec.get('stage', ''))
            dest = Path(rec.get('dest', ''))
            if status == CLEAN:
                try:
                    self._deliver(stage, dest)
                    rec['final_path'] = str(dest)
                    rec['delivered'] = True
                    rec['status'] = CLEAN
                    try:
                        stage.parent.rmdir()
                    except OSError:
                        pass
                except OSError as exc:
                    rec['status'] = UNAVAILABLE
                    rec['reason'] = 'Scanned clean, but could not save the file: ' + str(exc)[:140]
                    if stage.is_file():
                        q = self._move_to_quarantine(stage, rid)
                        rec['quarantine_path'] = str(q) if q else ''
            else:
                if stage.is_file():
                    q = self._move_to_quarantine(stage, rid)
                    rec['quarantine_path'] = str(q) if q else ''
                    try:
                        stage.parent.rmdir()
                    except OSError:
                        pass
                rec['status'] = status
            rec['updated'] = time.time()
        self._save_records()
        self._emit_updated(rid)

    @staticmethod
    def _deliver(stage, dest):
        stage = Path(stage)
        dest = Path(dest)
        if dest.exists() and dest.is_dir():
            raise OSError('destination is a folder')
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            if os.stat(stage).st_dev == os.stat(dest.parent).st_dev:
                os.replace(stage, dest)
                return
        except OSError:
            pass
        fd, tmp = tempfile.mkstemp(dir=dest.parent, prefix='.aevora-shield-', suffix='.tmp')
        os.close(fd)
        try:
            shutil.copyfile(stage, tmp)
            os.chmod(tmp, 0o644)
            os.replace(tmp, dest)
            tmp = None
            stage.unlink(missing_ok=True)
        finally:
            if tmp:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass

    # ---- torrent processing ----------------------------------------------
    def _collect_torrent_files(self, folder):
        folder = Path(folder)
        files = []
        warnings = []
        if not folder.is_dir() or folder.is_symlink():
            return files, ['Torrent folder is missing or unsafe']
        for base, dirs, names in os.walk(folder, followlinks=False):
            base_path = Path(base)
            for d in list(dirs):
                p = base_path / d
                if p.is_symlink():
                    warnings.append('Torrent contains an unsafe symbolic link: ' + str(p.relative_to(folder))[:120])
                    dirs.remove(d)
            for name in names:
                p = base_path / name
                if p.is_symlink():
                    warnings.append('Torrent contains an unsafe symbolic link: ' + str(p.relative_to(folder))[:120])
                    continue
                if not p.is_file():
                    warnings.append('Torrent contains an unsafe special file: ' + str(p.relative_to(folder))[:120])
                    continue
                files.append(p)
                if len(files) > TORRENT_MAX_FILES:
                    warnings.append('Torrent has too many files for a full scan')
                    return files[:TORRENT_MAX_FILES], warnings
        return files, warnings

    def _process_torrent(self, rid):
        with self._lock:
            rec = dict(self._records.get(rid) or {})
        if not rec:
            return
        folder = Path(rec.get('folder') or rec.get('dest') or '')
        if not self.is_enabled():
            self._fail_record(rid, 'Download Shield is disabled')
            return
        files, warnings = self._collect_torrent_files(folder)
        if not files:
            warn = warnings or ['No regular files found to scan']
            self._update_record(rid, status=SUSPICIOUS if warnings else UNAVAILABLE,
                                reason='; '.join(warn[:3]), warnings=warn,
                                completed=time.time())
            self._save_records()
            self._emit_updated(rid)
            return
        file_warnings = {}
        target_files = {}
        total_size = 0
        hash_hit = []
        for p in files:
            try:
                digest, size = sha256_file(p)
                total_size += size
            except OSError:
                digest, size = '', 0
                warnings.append('Could not read file: ' + p.name[:100])
            target_files[p] = digest
            if digest and digest in self._known_hashes:
                hash_hit.append((p, 'Matches a known malicious file hash (SHA-256)'))
            warns = scan_target_info(p, p.name)
            file_warnings[p] = warns
            warnings += warns
        warnings = _dedupe(warnings)
        if hash_hit:
            self._finish_torrent(rid, folder, THREAT,
                                 'Known malicious file hash: ' + ', '.join(p.name for p, _ in hash_hit[:3]),
                                 [{'file': str(p), 'signature': 'Known malicious hash', 'heuristic': False} for p, _ in hash_hit],
                                 'Local hash list', warnings, [p for p, _ in hash_hit])
            return
        result = self._scan(folder, True)
        status, reason, findings = result['status'], result['reason'], result['findings']
        suspicious_files = []
        if status != THREAT:
            for p, warns in file_warnings.items():
                if warns:
                    suspicious_files.append(p)
        threat_files = []
        for f in findings:
            if f.get('heuristic'):
                continue
            fp = Path(f.get('file', ''))
            try:
                fp = fp.resolve()
                if fp.is_file() and (fp == folder.resolve() or folder.resolve() in fp.parents):
                    threat_files.append(fp)
            except OSError:
                pass
        if status == THREAT:
            if not threat_files:
                # Defender/fake backend may report the folder instead of a file.
                # Hold every regular file when the specific threat is not named.
                threat_files = suspicious_files or files
            self._finish_torrent(rid, folder, THREAT, reason, findings,
                                 result.get('scanner', ''), warnings, threat_files)
            return
        if status == CLEAN and (warnings or suspicious_files or findings):
            suspicious_files = [p for p in suspicious_files if p not in threat_files]
            warn_text = list(warnings)
            if findings:
                warn_text += [f.get('signature', 'Scanner warning') for f in findings]
            if suspicious_files:
                warn_text += ['Suspicious file type or content: ' + p.name[:100] for p in suspicious_files[:3]]
            self._finish_torrent(rid, folder, SUSPICIOUS, '; '.join(_dedupe(warn_text)[:4]),
                                 findings, result.get('scanner', ''), warnings, suspicious_files)
            return
        self._update_record(rid, status=status, reason=reason,
                            findings=findings or [], warnings=warnings,
                            scanner=result.get('scanner', ''), size=total_size,
                            completed=time.time())
        self._save_records()
        self._emit_updated(rid)

    def _finish_torrent(self, rid, folder, status, reason, findings, scanner, warnings, files_to_quarantine):
        quarantined = []
        seen = set()
        for p in files_to_quarantine:
            try:
                p = Path(p)
                if p in seen or not p.is_file() or p.is_symlink():
                    continue
                seen.add(p)
                q = self._move_to_quarantine(p, rid, suffix='-' + str(len(quarantined) + 1))
                if q:
                    quarantined.append({'original_path': str(p), 'quarantine_path': str(q),
                                        'name': p.name})
            except OSError:
                pass
        if files_to_quarantine and not quarantined:
            status = UNAVAILABLE
            reason = (reason + '; quarantining the file failed').strip('; ')
        self._update_record(rid, status=status, reason=reason, findings=findings or [],
                            warnings=warnings, scanner=scanner, quarantined_files=quarantined,
                            completed=time.time())
        self._save_records()
        self._emit_updated(rid)

    # ---- rescan -----------------------------------------------------------
    def _process_rescan(self, rid):
        with self._lock:
            rec = dict(self._records.get(rid) or {})
        if not rec:
            return
        kind = rec.get('kind')
        if kind in ('web', 'metadata'):
            targets = []
            if rec.get('quarantine_path') and Path(rec['quarantine_path']).is_file():
                targets = [Path(rec['quarantine_path'])]
            elif rec.get('final_path') and Path(rec['final_path']).is_file():
                targets = [Path(rec['final_path'])]
            elif rec.get('restored_to') and Path(rec['restored_to']).is_file():
                targets = [Path(rec['restored_to'])]
            elif rec.get('stage') and Path(rec['stage']).is_file():
                targets = [Path(rec['stage'])]
            if not targets:
                self._fail_record(rid, 'File is no longer available to rescan')
                return
            target = targets[0]
            warnings = scan_target_info(target, rec.get('name', ''))
            try:
                digest, size = sha256_file(target)
            except OSError:
                self._fail_record(rid, 'Could not read file for rescan')
                return
            if digest in self._known_hashes:
                self._apply_rescan(rid, THREAT, 'Matches a known malicious file hash (SHA-256)', [], 'Local hash list', warnings)
                return
            result = self._scan(target, False)
            self._apply_rescan(rid, result['status'], result['reason'], result['findings'],
                               result.get('scanner', ''), warnings)
            return
        if kind == 'torrent':
            # Rescan quarantined files, or the folder if the folder remains.
            folder = Path(rec.get('folder') or rec.get('dest') or '')
            qfiles = [Path(item['quarantine_path']) for item in (rec.get('quarantined_files') or [])
                      if item.get('quarantine_path') and Path(item['quarantine_path']).is_file()]
            if qfiles:
                # Scan in quarantine; restore only if the rescan finds no threats.
                findings = []
                worst = CLEAN
                reasons = []
                scanner = ''
                for q in qfiles:
                    r = self._scan(q, False)
                    scanner = r.get('scanner', scanner)
                    if r['status'] == THREAT:
                        worst = THREAT
                    elif r['status'] == SUSPICIOUS and worst != THREAT:
                        worst = SUSPICIOUS
                    elif r['status'] == UNAVAILABLE and worst == CLEAN:
                        worst = UNAVAILABLE
                    reasons.append(r.get('reason', ''))
                    findings += r.get('findings', [])
                if worst == CLEAN:
                    # Clean on rescan: restore quarantined files into their folder.
                    self._restore_torrent_files(rid, rec)
                    self._update_record(rid, status=CLEAN, reason='Rescan found no threats and restored files',
                                        findings=[], scanner=scanner, completed=time.time())
                    self._save_records()
                    self._emit_updated(rid)
                else:
                    self._update_record(rid, status=worst, reason='; '.join(_dedupe(reasons)[:3]),
                                        findings=findings, scanner=scanner, completed=time.time())
                    self._save_records()
                    self._emit_updated(rid)
                return
            if not folder.is_dir():
                self._fail_record(rid, 'Torrent folder is no longer available to rescan')
                return
            # Reuse torrent scan flow without adding a new record.
            self._rescan_torrent_folder(rid, folder)
            return
        self._fail_record(rid, 'Unsupported record for rescan')

    def _restore_torrent_files(self, rid, rec):
        folder = Path(rec.get('folder') or rec.get('dest') or '')
        remaining = []
        for item in list(rec.get('quarantined_files') or []):
            q = Path(item.get('quarantine_path', ''))
            original = Path(item.get('original_path', ''))
            if not q.is_file():
                continue
            try:
                original.resolve().relative_to(folder.resolve())
            except Exception:
                continue
            original.parent.mkdir(parents=True, exist_ok=True)
            target = original if not original.exists() else self._unique_path(original)
            try:
                shutil.move(str(q), str(target))
            except OSError:
                remaining.append(item)
        with self._lock:
            if rid in self._records:
                self._records[rid]['quarantined_files'] = remaining
                self._records[rid]['restored'] = True if remaining != (rec.get('quarantined_files') or []) else self._records[rid].get('restored', False)

    def _rescan_torrent_folder(self, rid, folder):
        files, warnings = self._collect_torrent_files(folder)
        if not files:
            self._fail_record(rid, 'No regular files found to rescan')
            return
        warnings = list(warnings)
        for p in files:
            warnings += scan_target_info(p, p.name)
        try:
            digest, _ = sha256_file(files[0]) if len(files) == 1 else ('', 0)
        except OSError:
            digest = ''
        if digest and digest in self._known_hashes:
            self._apply_rescan(rid, THREAT, 'Matches a known malicious file hash (SHA-256)', [], 'Local hash list', warnings)
            return
        result = self._scan(folder, True)
        status, reason, findings = result['status'], result['reason'], result['findings']
        if status == CLEAN and (warnings or findings):
            status = SUSPICIOUS
            reason = '; '.join(_dedupe(warnings + [f.get('signature', '') for f in findings])[:5])
        self._apply_rescan(rid, status, reason, findings, result.get('scanner', ''), warnings)

    def _apply_rescan(self, rid, status, reason, findings, scanner, warnings):
        with self._lock:
            rec = self._records.get(rid)
            if not rec:
                return
            warnings = _dedupe(warnings)
            if status == CLEAN and warnings:
                status = SUSPICIOUS
                reason = '; '.join(warnings[:3])
            if status == CLEAN:
                if rec.get('kind') in ('web', 'metadata') and rec.get('quarantine_path'):
                    q = Path(rec['quarantine_path'])
                    dest = Path(rec.get('dest') or (Path.home() / 'Downloads' / rec.get('name', 'download')))
                    if dest.exists():
                        dest = self._unique_path(dest)
                    try:
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        shutil.move(str(q), str(dest))
                        rec['quarantine_path'] = ''
                        rec['final_path'] = str(dest)
                        rec['delivered'] = True
                    except OSError as exc:
                        rec.update(status=UNAVAILABLE,
                                   reason='Rescan clean, but could not deliver file: ' + str(exc)[:140])
                        rec['warnings'] = warnings
                        rec['findings'] = findings or []
                        rec['scanner'] = scanner or ''
                        rec['updated'] = time.time()
                        return
                rec.update(status=CLEAN, reason='Rescan found no threats', findings=[],
                           warnings=warnings, scanner=scanner or '', completed=time.time())
            else:
                if status == THREAT and rec.get('kind') in ('web', 'metadata'):
                    # A previously clean delivered file that is now detected must be quarantined.
                    final = Path(rec.get('final_path') or '')
                    if final.is_file() and not final.is_symlink() and not rec.get('quarantine_path'):
                        q = self._move_to_quarantine(final, rid)
                        if q:
                            rec['quarantine_path'] = str(q)
                            rec['delivered'] = False
                rec.update(status=status, reason=reason, findings=findings or [],
                           warnings=warnings, scanner=scanner or '', completed=time.time())
            rec['updated'] = time.time()
        self._save_records()
        self._emit_updated(rid)

    # ---- records access ---------------------------------------------------
    def record(self, rid):
        with self._lock:
            rec = self._records.get(rid)
            return dict(rec) if rec else None

    def records(self):
        with self._lock:
            items = [dict(r) for r in self._records.values()]
        items.sort(key=lambda r: r.get('created', 0), reverse=True)
        return items

    def summary(self):
        counts = {s: 0 for s in STATUSES}
        with self._lock:
            for r in self._records.values():
                if r.get('status') in counts:
                    counts[r['status']] += 1
        quarantined = len([r for r in self._records.values()
                           if r.get('quarantine_path') or r.get('quarantined_files')])
        return {'counts': counts, 'quarantined': quarantined, 'active': self._active}

    def _load_signature_status(self):
        try:
            data = json.loads(self._signature_status_path.read_text(encoding='utf-8'))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
        return {}

    def _save_signature_status(self):
        try:
            self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
            tmp = self._signature_status_path.with_suffix('.tmp')
            tmp.write_text(json.dumps(self._update_status, indent=2, sort_keys=True), encoding='utf-8')
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
            os.replace(tmp, self._signature_status_path)
        except OSError:
            pass

    def _record_signature_result(self, result):
        timestamp = float(result.get('time') or time.time())
        history = dict(self._update_status or {})
        history.update({
            'last_attempt': timestamp,
            'ok': bool(result.get('ok')),
            'message': str(result.get('message') or '')[:400],
            'needs_approval': bool(result.get('needs_approval')),
            'elevated': bool(result.get('elevate')),
            'method': str(result.get('method') or ''),
            'manual': bool(result.get('manual')),
        })
        db = result.get('database_after') or {}
        if isinstance(db, dict) and db.get('present'):
            history['database_date'] = db.get('date') or ''
            history['database_age_days'] = db.get('age_days')
        if result.get('ok'):
            history['last_success'] = timestamp
            history['last_success_message'] = str(result.get('message') or '')[:400]
            history['last_error'] = ''
        else:
            history['last_error'] = str(result.get('message') or '')[:400]
        self._update_status = history
        self._save_signature_status()

    def signature_info(self):
        info = detect_scanner()
        result = dict(info)
        if info.get('backend') == 'ClamAV':
            db = clamav_database_info()
            result.update(db)
        else:
            result.update({'present': False, 'path': '', 'date': '', 'age_days': None})
        result['update_running'] = self._update_running
        result['last_update'] = dict(self._update_status or {})
        result['last_success'] = (self._update_status or {}).get('last_success')
        result['update_message'] = (self._update_status or {}).get('message', '')
        result['shared_service'] = bool(info.get('daemon'))
        result['scan_limit'] = SCAN_CONCURRENCY_LIMIT
        return result

    def signature_summary(self):
        info = self.signature_info()
        if info.get('available'):
            text = info.get('backend', 'Scanner') + ' • ' + info.get('message', 'available')
        else:
            text = 'Scan Unavailable • ' + info.get('message', 'scanner unavailable')
        last = info.get('last_update') or {}
        if last.get('last_success'):
            try:
                stamp = time.strftime('%Y-%m-%d %H:%M', time.localtime(float(last['last_success'])))
            except (TypeError, ValueError, OSError):
                stamp = str(last['last_success'])
            text += ' • last successful update: ' + stamp
        else:
            text += ' • last successful update: none recorded'
        if last.get('needs_approval'):
            text += ' • update needs administrator approval'
        elif last.get('ok') is False and last.get('message'):
            text += ' • last update failed: ' + str(last.get('message'))[:140]
        elif last.get('ok') is True and last.get('message'):
            text += ' • last update: ' + str(last.get('message'))[:100]
        return text

    # ---- shared ClamAV service -------------------------------------------
    def shared_clamav_service_info(self):
        if os.name == 'nt' or not sys.platform.startswith('linux'):
            return {'supported': False, 'available': False, 'argv': [], 'display': '',
                    'note': 'Shared ClamAV daemon setup is Linux-only.'}
        if clamd_available():
            return {'supported': True, 'available': False, 'argv': [], 'display': '',
                    'note': 'Shared ClamAV service (clamd) is already running. Scans use it automatically.'}
        systemctl = shutil.which('systemctl')
        pkexec = shutil.which('pkexec')
        if not shutil.which('clamd'):
            return {'supported': False, 'available': False, 'argv': [], 'display': '',
                    'note': 'The clamd daemon package is not installed. Install ClamAV first.'}
        if not systemctl or not pkexec:
            return {'supported': True, 'available': False, 'argv': [],
                    'display': 'sudo systemctl enable --now clamav-daemon',
                    'note': 'systemctl or pkexec was not found. Run the displayed command in a terminal.'}
        return {'supported': True, 'available': True,
                'argv': [pkexec, systemctl, 'enable', '--now', 'clamav-daemon'],
                'display': 'sudo systemctl enable --now clamav-daemon',
                'note': 'Starts the system ClamAV daemon once so scans share one database in memory instead of loading ~1 GiB for every scan.'}

    def shared_service_running(self):
        return self._service_running

    def start_shared_clamav(self, manual=True):
        if self._service_running:
            return False
        info = self.shared_clamav_service_info()
        if not info.get('available'):
            return False
        self._service_running = True
        threading.Thread(target=self._service_worker, args=(list(info['argv']), bool(manual)),
                         name='AevoraSharedClamAV', daemon=True).start()
        return True

    def _service_worker(self, argv, manual):
        result = {'ok': False, 'message': '', 'manual': manual, 'time': time.time(),
                  'service': True}
        try:
            code, out, err, timed_out = _run_command(argv, 120)
            reset_clamd_cache()
            if timed_out:
                result['message'] = 'Starting the shared ClamAV service timed out.'
            elif code == 0:
                result.update({'ok': True, 'message': 'Shared ClamAV service started. Scans now use one shared in-memory database.'})
            elif code in (126, 127):
                result['message'] = 'Shared ClamAV service setup was cancelled or not authorised.'
            else:
                detail = ''
                for line in reversed(((err or '') + '\n' + (out or '')).splitlines()):
                    if line.strip():
                        detail = line.strip()
                        break
                result['message'] = 'Shared ClamAV service could not start' + (': ' + detail[:140] if detail else '.')
        except Exception as exc:
            result['message'] = 'Shared ClamAV service setup failed: ' + str(exc)[:160]
        finally:
            self._service_running = False
            try:
                self.install_status.emit(result)
            except Exception:
                pass

    # ---- ClamAV installation (explicit user approval) --------------------
    def clamav_install_info(self):
        return clamav_install_info()

    def install_running(self):
        return self._install_running

    def install_clamav(self, manual=True):
        """Start an asynchronous, user-approved ClamAV installation."""
        if self._install_running:
            return False
        self._install_running = True
        threading.Thread(target=self._install_worker, args=(bool(manual),),
                         name='AevoraClamAVInstall', daemon=True).start()
        return True

    def _install_worker(self, manual):
        result = {'ok': False, 'message': '', 'manual': manual, 'time': time.time()}
        try:
            if self._install_runner is not None:
                try:
                    res = self._install_runner(manual)
                    if isinstance(res, dict):
                        result.update(res)
                    else:
                        result.update({'ok': bool(res), 'message': 'Install finished' if res else 'Install failed'})
                except Exception as exc:
                    result.update({'ok': False, 'message': 'Install failed: ' + str(exc)[:160]})
            else:
                info = clamav_install_info()
                argv = info.get('argv') or []
                if not info.get('supported'):
                    result['message'] = info.get('note') or 'ClamAV installation is not available on this system.'
                elif not argv:
                    result['message'] = info.get('note') or 'Administrator prompt is not available.'
                else:
                    code, out, err, timed_out = _run_command(argv, 600)
                    if timed_out:
                        result['message'] = 'ClamAV installation timed out.'
                    elif code == 0:
                        result.update({'ok': True, 'message': 'ClamAV installed. Use Update signatures to fetch the malware database.'})
                    elif code in (126, 127):
                        result['message'] = 'ClamAV installation was cancelled or not authorised.'
                    else:
                        detail = ''
                        for line in reversed(((err or '') + '\n' + (out or '')).splitlines()):
                            if line.strip():
                                detail = line.strip()
                                break
                        result['message'] = 'ClamAV installation failed' + (': ' + detail[:140] if detail else '.')
                        if detail:
                            result['message'] += ' (' + info.get('display', '') + ')'
        finally:
            self._install_running = False
            try:
                self.install_status.emit(result)
            except Exception:
                pass

    # ---- signature updates -----------------------------------------------
    def _freshclam_command(self):
        if os.name == 'nt':
            return shutil.which('freshclam') or shutil.which('freshclam.exe')
        return shutil.which('freshclam')

    def signature_update_needs_admin(self):
        """True when freshclam needs administrator rights for the database folder."""
        if os.name == 'nt' or not self._freshclam_command():
            return False
        try:
            for folder in _clamav_dirs():
                if not folder.is_dir():
                    continue
                has_db = any(any(folder.glob(pattern)) for pattern in ('daily.*', 'main.*'))
                if has_db or folder == Path('/var/lib/clamav'):
                    if not os.access(folder, os.W_OK):
                        return True
        except OSError:
            pass
        return False

    def _update_command(self, elevate=False):
        if os.name == 'nt':
            defender = _defender_command()
            if defender:
                return [str(defender), '-SignatureUpdate']
            fresh = self._freshclam_command()
            if fresh:
                return [fresh, '--quiet']
            return None
        fresh = self._freshclam_command()
        if not fresh:
            return None
        if elevate:
            pkexec = shutil.which('pkexec')
            if not pkexec:
                return None
            return [pkexec, fresh, '--quiet']
        return [fresh, '--quiet']

    def _update_permission_note(self):
        if os.name == 'nt':
            return 'Run Windows Update or click Update signatures again.'
        if self.signature_update_needs_admin():
            return ('The system ClamAV database folder is not writable by this user. '
                    'Click "Update signatures" and approve the administrator prompt, or enable '
                    'clamav-freshclam.service.')
        return 'Install the clamav package or configure freshclam first.'

    def update_signatures(self, manual=True, elevate=False):
        """Start an asynchronous signature update. Never blocks the UI.

        ``elevate`` is set only after explicit user approval in the UI; it runs
        the fixed command ``pkexec freshclam --quiet``. Automatic background
        updates never elevate silently.
        """
        if self._update_running:
            return False
        self._update_running = True
        self._update_elevate = bool(elevate)
        threading.Thread(target=self._update_worker, args=(bool(manual), bool(elevate)),
                         name='AevoraSignatureUpdate', daemon=True).start()
        return True

    def _update_worker(self, manual, elevate=False):
        result = {'ok': False, 'message': '', 'manual': manual, 'elevate': bool(elevate),
                  'time': time.time()}
        try:
            if self._update_runner is not None:
                try:
                    res = self._update_runner(manual)
                    if isinstance(res, dict):
                        result.update(res)
                    else:
                        result.update({'ok': bool(res), 'message': 'Update finished' if res else 'Update failed'})
                except Exception as exc:
                    result.update({'ok': False, 'message': 'Update failed: ' + str(exc)[:160]})
            else:
                needs_admin = self.signature_update_needs_admin()
                result['admin_required'] = needs_admin
                if os.name != 'nt' and needs_admin and not elevate:
                    result['needs_approval'] = True
                    if not shutil.which('pkexec'):
                        result['message'] = ('The system ClamAV database needs administrator rights, but '
                                             'pkexec was not found. Run "sudo freshclam" or enable '
                                             'clamav-freshclam.service.')
                    else:
                        result['message'] = ('Administrator approval is needed to update the system ClamAV '
                                             'database. Approve the administrator prompt or enable '
                                             'clamav-freshclam.service.')
                    return
                cmd = self._update_command(elevate=elevate)
                if not cmd:
                    result['message'] = 'No supported signature updater found. ' + self._update_permission_note()
                else:
                    result['method'] = ('freshclam (administrator)' if elevate else
                                        'Microsoft Defender' if os.name == 'nt' and
                                        _defender_command() else 'freshclam')
                    before = clamav_database_info() if os.name != 'nt' else {}
                    code, out, err, timed_out = _run_command(cmd, 300 if elevate else (180 if manual else 120))
                    after = clamav_database_info() if os.name != 'nt' else {}
                    result['database_before'] = before
                    result['database_after'] = after
                    if timed_out:
                        result['message'] = 'Signature update timed out'
                    elif code == 0:
                        if (os.name != 'nt' and after.get('present') and
                                after.get('age_days') is not None and after.get('age_days') > 7):
                            result['ok'] = False
                            result['message'] = ('freshclam finished, but the signature database is still '
                                                 '%d days old (%s). Check freshclam output, network access '
                                                 'and the system clock.' %
                                                 (int(round(after['age_days'])), after.get('date', 'unknown')))
                        else:
                            result['ok'] = True
                            result['message'] = 'Malware signatures updated'
                            if after.get('present'):
                                result['message'] += (' • database ' + after.get('date', '') +
                                                      _signature_age_text(after))
                    elif code in (126, 127):
                        result['message'] = ('Administrator approval was cancelled or pkexec could not run; '
                                             'malware signatures were not updated.')
                    else:
                        detail = ''
                        for line in reversed(((err or '') + '\n' + (out or '')).splitlines()):
                            if line.strip():
                                detail = line.strip()
                                break
                        result['message'] = ('Signature update failed' + (': ' + detail[:140] if detail else ''))
                        result['message'] += '. ' + self._update_permission_note()
        finally:
            result.setdefault('time', time.time())
            self._record_signature_result(result)
            self._update_running = False
            self._emit_signature(result)

    def _emit_signature(self, result):
        try:
            self.signature_status.emit(result)
        except Exception:
            pass
