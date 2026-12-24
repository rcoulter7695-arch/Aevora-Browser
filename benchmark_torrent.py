"""Measure Aevora's libtorrent session on a legal, well-seeded torrent.

Usage:
    python benchmark_torrent.py <magnet-or-.torrent> [seconds]
        [--download folder] [--tuned] [--label NAME] [--json FILE]
        [--interval SECONDS] [--keep]

The script prints peer, seed and speed samples. The summary contains median
steady-state download (second half of the run), peak sample, completion time,
peer counts, CPU use and peak memory of this process. It uses the same
make_session() function as the browser. Add --tuned to apply the RC14 tuning
values (or the browser's tuned defaults once they are the default).

Compare with qBittorrent using benchmark_qbittorrent.py under the same
conditions. Peers can see your public IP address.
"""
import ctypes, json, os, shutil, statistics, sys, time, tempfile
from pathlib import Path
from transfers import parameters, make_session

try:
    import libtorrent as lt
except ImportError:  # allow --help without libtorrent
    lt = None


def memory_mib():
    """Peak working set of this process in MiB (Windows) or RSS (Linux)."""
    try:
        if os.name == 'nt':
            class PMC(ctypes.Structure):
                _fields_ = [('cb', ctypes.c_ulong), ('PageFaultCount', ctypes.c_ulong),
                            ('PeakWorkingSetSize', ctypes.c_size_t), ('WorkingSetSize', ctypes.c_size_t),
                            ('QuotaPeakPagedPoolUsage', ctypes.c_size_t), ('QuotaPagedPoolUsage', ctypes.c_size_t),
                            ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t), ('QuotaNonPagedPoolUsage', ctypes.c_size_t),
                            ('PagefileUsage', ctypes.c_size_t), ('PeakPagefileUsage', ctypes.c_size_t)]
            k32 = ctypes.windll.kernel32
            psapi = ctypes.windll.psapi
            k32.GetCurrentProcess.restype = ctypes.c_void_p
            psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong]
            psapi.GetProcessMemoryInfo.restype = ctypes.c_int
            handle = k32.GetCurrentProcess()
            counters = PMC()
            counters.cb = ctypes.sizeof(PMC)
            if psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
                return counters.PeakWorkingSetSize / 1048576
        else:
            import resource
            return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    except Exception:
        pass
    return 0.0


def tuned_settings():
    """Values that match qBittorrent's defaults where they differ from
    libtorrent's own defaults, plus a larger connection limit."""
    return dict(connections_limit=500, unchoke_slots_limit=20,
                file_pool_size=100, listen_queue_size=30, peer_tos=0x01)


def main():
    raw = sys.argv[1:]
    flags = set(a for a in raw if a.startswith('--'))
    args = []
    options = {}
    i = 0
    while i < len(raw):
        a = raw[i]
        if a in ('--download', '--label', '--json', '--interval'):
            options[a[2:]] = raw[i + 1]
            i += 2
            continue
        if not a.startswith('--'):
            args.append(a)
        i += 1
    if not args:
        sys.exit(__doc__)
    source = Path(args[0]) if not args[0].lower().startswith('magnet:') else args[0]
    seconds = int(args[1]) if len(args) > 1 else 60
    interval = float(options.get('interval', 1))
    tuned = '--tuned' in flags
    keep = '--keep' in flags
    overrides = {}
    for a in raw:
        if a.startswith('--set='):
            key, _, value = a[6:].partition('=')
            try:
                overrides[key] = json.loads(value)
            except ValueError:
                overrides[key] = value
    label = options.get('label', 'Aevora tuned' if tuned else 'Aevora default')
    folder = options.get('download') or tempfile.mkdtemp(prefix='aevora-benchmark-')
    own_folder = 'download' not in options
    p = parameters(source)
    p.save_path = folder
    if '--no-seq' in flags:
        p.flags &= ~lt.torrent_flags.sequential_download
    s = make_session()
    if tuned:
        s.apply_settings(tuned_settings())
    if overrides:
        s.apply_settings(overrides)
    h = s.add_torrent(p)
    if tuned:
        h.set_max_connections(100)
        h.set_max_uploads(4)
    print('Saving to', folder, flush=True)
    started = time.monotonic()
    cpu_started = time.process_time()
    samples = []
    peer_counts = []
    last_peers = -1
    completed = None
    while time.monotonic() - started < seconds:
        time.sleep(interval)
        st = h.status()
        if st.errc.value():
            sys.exit('Torrent error: ' + st.errc.message())
        rate = st.download_payload_rate
        if st.is_seeding or st.is_finished:
            completed = time.monotonic() - started
            print('Torrent finished in %.0f s' % completed, flush=True)
            break
        samples.append(rate)
        peer_counts.append((st.num_peers, st.num_seeds))
        if st.num_peers != last_peers or not st.has_metadata:
            last_peers = st.num_peers
            print('t=%.0fs metadata=%s peers=%d seeds=%d rate=%.1f KiB/s' % (
                time.monotonic() - started, st.has_metadata, st.num_peers, st.num_seeds,
                rate / 1024), flush=True)
    wall = time.monotonic() - started
    st = h.status()
    result = {'label': label, 'seconds': round(wall, 1), 'tuned': tuned,
              'listen_port': s.listen_port(),
              'error': st.errc.message() if st.errc.value() else ''}
    if samples:
        rates = [x / 1048576 for x in samples]
        tail = rates[len(rates) // 2:] or rates
        result.update(median_mib_s=statistics.median(tail), peak_mib_s=max(rates),
                      mean_mib_s=statistics.mean(tail), samples_mib_s=rates,
                      median_peers=statistics.median([x[0] for x in peer_counts]),
                      max_peers=max(x[0] for x in peer_counts),
                      median_seeds=statistics.median([x[1] for x in peer_counts]))
        print('Samples (MiB/s): ' + ', '.join('%.1f' % x for x in rates), flush=True)
        print('Median steady-state download: %.1f KiB/s (%.2f MiB/s)' % (
            result['median_mib_s'] * 1024, result['median_mib_s']), flush=True)
        print('Peak sample: %.2f MiB/s; peers median %.0f max %.0f' % (
            result['peak_mib_s'], result['median_peers'], result['max_peers']), flush=True)
    else:
        print('No samples collected; the torrent did not load metadata in time.', flush=True)
    result.update(downloaded_mib=st.all_time_download / 1048576,
                  uploaded_mib=st.all_time_upload / 1048576,
                  completed_s=completed,
                  cpu_percent=round(100 * (time.process_time() - cpu_started) / max(wall, .001), 1),
                  peak_rss_mib=round(memory_mib(), 1))
    print('Downloaded %.2f MiB, uploaded %.2f MiB, CPU %.1f%%, peak RSS %.0f MiB' % (
        result['downloaded_mib'], result['uploaded_mib'], result['cpu_percent'],
        result['peak_rss_mib']), flush=True)
    s.remove_torrent(h)
    del h, s
    if own_folder and not keep:
        shutil.rmtree(folder, ignore_errors=True)
    if 'json' in options:
        Path(options['json']).write_text(json.dumps(result, indent=2), encoding='utf8')


if __name__ == '__main__':
    main()
