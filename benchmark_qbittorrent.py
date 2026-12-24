"""Measure qBittorrent over its local WebUI API for comparison with Aevora.

Usage:
    python benchmark_qbittorrent.py --url http://127.0.0.1:8090 \
        --user admin --password SECRET --torrent file.torrent [seconds] \
        [--download folder] [--label NAME] [--json FILE] [--interval SECONDS]

The qBittorrent profile must have the WebUI enabled and LocalHostAuth off (or
valid credentials). The script adds the torrent, samples the transfer every
interval, removes the torrent and deletes its temporary folder. It reads CPU
and memory of the qbittorrent process with ctypes on Windows.
"""
import ctypes, http.cookiejar, json, os, shutil, statistics, sys, tempfile, time, urllib.parse, urllib.request, uuid
from pathlib import Path


def api(opener, url, path, data=None, headers=None, raw=False):
    req = urllib.request.Request(url.rstrip('/') + path, data=data, headers=headers or {})
    with opener.open(req, timeout=20) as resp:
        body = resp.read()
        return body if raw else body.decode('utf8', 'replace')


def login(url, user, password):
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    data = urllib.parse.urlencode({'username': user, 'password': password}).encode()
    res = api(opener, url, '/api/v2/auth/login', data,
              {'Content-Type': 'application/x-www-form-urlencoded'})
    # qBittorrent returns "Ok." or an empty 204 when local host auth is off.
    if 'Fails' in res or res.strip().startswith('Your IP'):
        sys.exit('qBittorrent login failed: ' + res.strip())
    return opener


def add_torrent(opener, url, torrent, savepath):
    boundary = '----aevora' + uuid.uuid4().hex
    name = Path(torrent).name
    body = b''
    for key, value in (('savepath', savepath), ('paused', 'false'), ('autoTMM', 'false')):
        body += ('--%s\r\nContent-Disposition: form-data; name="%s"\r\n\r\n%s\r\n' % (
            boundary, key, value)).encode()
    data = Path(torrent).read_bytes()
    body += ('--%s\r\nContent-Disposition: form-data; name="torrents"; filename="%s"\r\n'
             'Content-Type: application/x-bittorrent\r\n\r\n' % (boundary, name)).encode()
    body += data + ('\r\n--%s--\r\n' % boundary).encode()
    res = api(opener, url, '/api/v2/torrents/add', body,
              {'Content-Type': 'multipart/form-data; boundary=' + boundary})
    if res.strip().startswith('{'):
        if json.loads(res).get('success_count', 0) < 1:
            sys.exit('qBittorrent add failed: ' + res)
    elif 'Ok' not in res and res.strip():
        sys.exit('qBittorrent add failed: ' + res)


def qbit_usage():
    """CPU seconds and working set (MiB) of qbittorrent.exe (Windows)."""
    if os.name != 'nt':
        return 0.0, 0.0
    class FILETIME(ctypes.Structure):
        _fields_ = [('lo', ctypes.c_ulong), ('hi', ctypes.c_ulong)]
    class PMC(ctypes.Structure):
        _fields_ = [('cb', ctypes.c_ulong), ('PageFaultCount', ctypes.c_ulong),
                    ('PeakWorkingSetSize', ctypes.c_size_t), ('WorkingSetSize', ctypes.c_size_t),
                    ('QuotaPeakPagedPoolUsage', ctypes.c_size_t), ('QuotaPagedPoolUsage', ctypes.c_size_t),
                    ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t), ('QuotaNonPagedPoolUsage', ctypes.c_size_t),
                    ('PagefileUsage', ctypes.c_size_t), ('PeakPagefileUsage', ctypes.c_size_t)]
    k32 = ctypes.windll.kernel32
    psapi = ctypes.windll.psapi
    snapshot = k32.CreateToolhelp32Snapshot(0x2, 0)
    if snapshot == -1:
        return 0.0, 0.0
    class PROCESSENTRY32(ctypes.Structure):
        _fields_ = [('dwSize', ctypes.c_ulong), ('cntUsage', ctypes.c_ulong),
                    ('th32ProcessID', ctypes.c_ulong), ('th32DefaultHeapID', ctypes.c_void_p),
                    ('th32ModuleID', ctypes.c_ulong), ('cntThreads', ctypes.c_ulong),
                    ('th32ParentProcessID', ctypes.c_ulong), ('pcPriClassBase', ctypes.c_long),
                    ('dwFlags', ctypes.c_ulong), ('szExeFile', ctypes.c_char * 260)]
    k32.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
    k32.OpenProcess.restype = ctypes.c_void_p
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong]
    psapi.GetProcessMemoryInfo.restype = ctypes.c_int
    k32.GetProcessTimes.argtypes = [ctypes.c_void_p] + [ctypes.c_void_p] * 4
    k32.GetProcessTimes.restype = ctypes.c_int
    entry = PROCESSENTRY32()
    entry.dwSize = ctypes.sizeof(PROCESSENTRY32)
    cpu = rss = 0.0
    if k32.Process32First(snapshot, ctypes.byref(entry)):
        while True:
            if entry.szExeFile.decode('mbcs', 'replace').lower() == 'qbittorrent.exe':
                h = k32.OpenProcess(0x0400 | 0x0010, False, entry.th32ProcessID)
                if h:
                    c, e, k, u = FILETIME(), FILETIME(), FILETIME(), FILETIME()
                    if k32.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(e),
                                           ctypes.byref(k), ctypes.byref(u)):
                        cpu = ((k.lo + (k.hi << 32)) + (u.lo + (u.hi << 32))) / 1e7
                    pmc = PMC()
                    pmc.cb = ctypes.sizeof(PMC)
                    if psapi.GetProcessMemoryInfo(h, ctypes.byref(pmc), pmc.cb):
                        rss = pmc.WorkingSetSize / 1048576
                    k32.CloseHandle(h)
                    break
            if not k32.Process32Next(snapshot, ctypes.byref(entry)):
                break
    k32.CloseHandle(snapshot)
    return cpu, rss


def main():
    raw = sys.argv[1:]
    options, args = {}, []
    i = 0
    while i < len(raw):
        a = raw[i]
        if a in ('--url', '--user', '--password', '--torrent', '--download', '--label', '--json', '--interval'):
            options[a[2:]] = raw[i + 1]
            i += 2
            continue
        if not a.startswith('--'):
            args.append(a)
        i += 1
    if 'torrent' not in options:
        sys.exit(__doc__)
    seconds = int(args[0]) if args else 60
    interval = float(options.get('interval', 1))
    url = options.get('url', 'http://127.0.0.1:8090')
    opener = login(url, options.get('user', 'admin'), options.get('password', ''))
    folder = options.get('download') or tempfile.mkdtemp(prefix='qbittorrent-benchmark-')
    own_folder = 'download' not in options
    info = json.loads(api(opener, url, '/api/v2/app/buildInfo'))
    print('qBittorrent libtorrent', info.get('libtorrent'), flush=True)
    # Clear leftovers in this dedicated benchmark profile.
    for old in json.loads(api(opener, url, '/api/v2/torrents/info')):
        try:
            api(opener, url, '/api/v2/torrents/delete', urllib.parse.urlencode(
                {'hashes': old['hash'], 'deleteFiles': 'true'}).encode(),
                {'Content-Type': 'application/x-www-form-urlencoded'})
        except Exception:
            pass
    add_torrent(opener, url, options['torrent'], folder)
    started = time.monotonic()
    cpu0, _ = qbit_usage()
    samples, peers = [], []
    peak_rss = 0.0
    completed = None
    hash_ = None
    while time.monotonic() - started < seconds:
        time.sleep(interval)
        torrents = json.loads(api(opener, url, '/api/v2/torrents/info'))
        if not torrents:
            continue
        t = torrents[0]
        hash_ = t.get('hash', hash_)
        if t.get('state') in ('uploading', 'stalledUP', 'forcedUP', 'pausedUP', 'queuedUP', 'checkingUP') and t.get('progress', 0) >= 1:
            completed = time.monotonic() - started
            print('Torrent finished in %.0f s' % completed, flush=True)
            break
        dlspeed = t.get('dlspeed', 0)
        samples.append(dlspeed)
        peers.append((t.get('num_seeds', 0), t.get('num_leechs', 0)))
        _, rss = qbit_usage()
        peak_rss = max(peak_rss, rss)
        print('t=%.0fs peers=%s seeds=%s rate=%.1f KiB/s' % (
            time.monotonic() - started, t.get('num_leechs', 0), t.get('num_seeds', 0),
            dlspeed / 1024), flush=True)
    wall = time.monotonic() - started
    cpu1, _ = qbit_usage()
    result = {'label': options.get('label', 'qBittorrent'), 'seconds': round(wall, 1),
              'libtorrent': info.get('libtorrent')}
    if samples:
        rates = [x / 1048576 for x in samples]
        tail = rates[len(rates) // 2:] or rates
        result.update(median_mib_s=statistics.median(tail), peak_mib_s=max(rates),
                      mean_mib_s=statistics.mean(tail), samples_mib_s=rates,
                      median_peers=statistics.median([x[1] for x in peers]),
                      max_peers=max(x[1] for x in peers),
                      median_seeds=statistics.median([x[0] for x in peers]))
        print('Samples (MiB/s): ' + ', '.join('%.1f' % x for x in rates), flush=True)
        print('Median steady-state download: %.2f MiB/s, peak %.2f MiB/s, peers median %.0f max %.0f' % (
            result['median_mib_s'], result['peak_mib_s'], result['median_peers'], result['max_peers']),
            flush=True)
    else:
        print('No samples collected.', flush=True)
    result.update(completed_s=completed,
                  cpu_percent=round(100 * max(0.0, cpu1 - cpu0) / max(wall, .001), 1),
                  peak_rss_mib=round(peak_rss, 1))
    print('CPU %.1f%%, peak RSS %.0f MiB' % (result['cpu_percent'], result['peak_rss_mib']), flush=True)
    try:
        if hash_:
            api(opener, url, '/api/v2/torrents/delete', urllib.parse.urlencode(
                {'hashes': hash_, 'deleteFiles': 'true'}).encode(),
                {'Content-Type': 'application/x-www-form-urlencoded'})
    except Exception:
        pass
    if own_folder:
        shutil.rmtree(folder, ignore_errors=True)
    if 'json' in options:
        Path(options['json']).write_text(json.dumps(result, indent=2), encoding='utf8')


if __name__ == '__main__':
    main()
