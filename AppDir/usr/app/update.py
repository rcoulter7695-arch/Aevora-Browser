# Copyright © 2026 Randall Coulter — GPL-3.0
from pathlib import Path
import hashlib
import json
import subprocess
import os, tempfile
from adblock import FilterSet, Engine, __version__ as ADBLOCK_VERSION

folder = Path.home()/'.local/share/aegis'
target = folder/'filters.txt'
if __name__ != '__main__' and not target.exists(): target=Path(__file__).with_name('filters.txt')
CACHE = folder/'engine.bin'
CACHE_META = folder/'engine.json'
SCRIPTLET_CACHE = folder/'scriptlets.json'
LISTS = ('easylist','easyprivacy')

def compile_rules(data):
    rules = FilterSet()
    rules.add_filters(data.splitlines())
    return Engine(rules)

def _digest(data):
    return hashlib.sha256(data.encode('utf8')).hexdigest()

def _load_cached(data):
    """Load a serialized engine when it matches the filter text and version."""
    try:
        if not CACHE.is_file() or not CACHE_META.is_file():
            return None
        meta = json.loads(CACHE_META.read_text(encoding='utf8'))
        if meta.get('adblock') != ADBLOCK_VERSION or meta.get('sha256') != _digest(data):
            return None
        engine = Engine(FilterSet())
        engine.deserialize_from_file(str(CACHE))
        return engine
    except Exception:
        return None

def _save_cached(engine, data):
    """Atomically write the serialized engine and its metadata; ignore errors."""
    tmp = None
    tmp_meta = None
    try:
        folder.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=folder, prefix='engine-', suffix='.bin')
        os.close(fd)
        engine.serialize_to_file(tmp)
        fd, tmp_meta = tempfile.mkstemp(dir=folder, prefix='engine-', suffix='.json')
        with os.fdopen(fd, 'w', encoding='utf8') as fh:
            json.dump({'adblock': ADBLOCK_VERSION, 'sha256': _digest(data)}, fh)
        os.replace(tmp, CACHE)
        tmp = None
        os.replace(tmp_meta, CACHE_META)
        tmp_meta = None
    except Exception:
        pass
    finally:
        for path in (tmp, tmp_meta):
            if path:
                try: os.unlink(path)
                except OSError: pass

def load_rules(data, use_cache=True):
    """Compile filters, reusing a serialized engine cache when it is valid."""
    if use_cache:
        engine = _load_cached(data)
        if engine is not None:
            return engine
    engine = compile_rules(data)
    if use_cache:
        _save_cached(engine, data)
    return engine

def _split_scriptlet_args(text):
    args = []
    current = []
    escaped = False
    for ch in text:
        if escaped:
            current.append(ch)
            escaped = False
        elif ch == '\\':
            escaped = True
        elif ch == ',':
            args.append(''.join(current).strip())
            current = []
        else:
            current.append(ch)
    if escaped: current.append('\\')
    args.append(''.join(current).strip())
    return args

def _parse_scriptlets(data):
    """Extract uBlock-style ##+js(...) rules as compact JSON-ready entries."""
    rules = []
    if '##+js(' not in data:
        return rules
    for line in data.splitlines():
        start = line.find('##+js(')
        if start < 0 or not line.endswith(')'):
            continue
        domain_text = line[:start]
        if not domain_text or domain_text[0] in '!#':
            continue
        domains, excluded = [], []
        for entry in domain_text.split(','):
            name = entry.strip().lower()
            if not name:
                continue
            if name.startswith('~'):
                if len(name) > 1: excluded.append(name[1:])
            else:
                domains.append(name)
        if not domains:
            continue
        args = _split_scriptlet_args(line[start + 6:-1])
        name = args[0].strip().lower() if args else ''
        if not name:
            continue
        rules.append([domains, excluded, name, args[1:]])
    return rules

def _save_scriptlets(rules, digest):
    tmp = None
    try:
        folder.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=folder, prefix='scriptlets-', suffix='.json')
        with os.fdopen(fd, 'w', encoding='utf8') as fh:
            json.dump({'adblock': ADBLOCK_VERSION, 'sha256': digest, 'rules': rules}, fh,
                      ensure_ascii=False, separators=(',', ':'))
        os.replace(tmp, SCRIPTLET_CACHE)
        tmp = None
    except Exception:
        pass
    finally:
        if tmp:
            try: os.unlink(tmp)
            except OSError: pass

def load_scriptlet_rules(data, use_cache=True):
    """Return parsed scriptlet rules, reusing a small digest-keyed cache."""
    digest = _digest(data)
    if use_cache:
        try:
            if SCRIPTLET_CACHE.is_file():
                cached = json.loads(SCRIPTLET_CACHE.read_text(encoding='utf8'))
                if (cached.get('adblock') == ADBLOCK_VERSION and cached.get('sha256') == digest
                        and isinstance(cached.get('rules'), list)):
                    return cached['rules']
        except Exception:
            pass
    rules = _parse_scriptlets(data)
    if use_cache:
        _save_scriptlets(rules, digest)
    return rules

def _curl():
    if os.name == 'nt':
        return str(Path(os.environ['SystemRoot'])/'System32'/'curl.exe')
    return 'curl'

def _fetch_list(url, cachefile, etagfile):
    """Download one filter list using ETag validation.

    Returns (bytes, modified). A 304 response reuses the saved list and avoids
    recompiling the filter engine. Raises on network or format errors.
    """
    cachefile, etagfile = Path(cachefile), Path(etagfile)
    cachefile.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(dir=cachefile.parent, prefix='list-', suffix='.tmp')
        os.close(fd)
        cmd = [_curl(), '-q', '--fail', '--silent', '--show-error', '--compressed',
               '--proto', '=https' if url.startswith('https://') else '=http,https',
               '--max-time', '60', '--max-filesize', '12000000',
               '--etag-save', str(etagfile), '-o', tmp]
        if etagfile.is_file():
            cmd += ['--etag-compare', str(etagfile)]
        cmd += [url, '--write-out', '%{http_code}']
        code = subprocess.check_output(cmd, timeout=75).decode('ascii', 'replace').strip()
        if code == '304' and cachefile.is_file():
            data = cachefile.read_bytes()
            if len(data) < 100000 or b'[Adblock' not in data[:100]:
                raise ValueError('Unexpected filter list')
            return data, False
        if code != '200':
            raise ValueError('Unexpected HTTP status '+code)
        data = Path(tmp).read_bytes()
        if len(data) < 100000 or b'[Adblock' not in data[:100]:
            raise ValueError('Unexpected filter list')
        os.replace(tmp, cachefile)
        tmp = None
        return data, True
    finally:
        if tmp:
            try: os.unlink(tmp)
            except OSError: pass

def refresh():
    folder.mkdir(parents=True, exist_ok=True)
    lists_dir = folder/'lists'
    lists_dir.mkdir(parents=True, exist_ok=True)
    data_lists = []
    changed = False
    for name in LISTS:
        print('Fetching', name, flush=True)
        data, modified = _fetch_list(f'https://easylist.to/easylist/{name}.txt',
                                     lists_dir/f'{name}.txt', lists_dir/f'{name}.etag')
        data_lists.append(data.decode('utf-8-sig'))
        changed = changed or modified
    combined = '\n'.join(data_lists)
    destination = folder/'filters.txt'
    same = (destination.is_file() and destination.read_text(encoding='utf8') == combined
            and CACHE.is_file() and CACHE_META.is_file())
    if not changed and same:
        print('Filters unchanged.', flush=True)
        return load_rules(combined)
    engine = compile_rules(combined)
    with tempfile.NamedTemporaryFile(dir=folder, delete=False, mode='w', encoding='utf8') as f:
        f.write(combined)
    os.replace(f.name, destination)
    _save_cached(engine, combined)
    print('Filters updated.', flush=True)
    return engine

if __name__ == "__main__":
    refresh()
    print('Filters ready. Restart Aevora to activate.')
