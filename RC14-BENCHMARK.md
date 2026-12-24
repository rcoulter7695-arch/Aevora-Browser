# RC14 — Torrent benchmark and performance investigation

Updated: 2026-12-23
Host: Windows 11, one computer and one network connection for both clients.
Torrent: `ubuntu-24.04.4-desktop-amd64.iso.torrent` from
`https://releases.ubuntu.com/24.04/` (legal, well seeded, 6.2 GB single file).
Both clients removed their test torrent after each run; no ISO was kept.

## Clients and versions

| Item | Aevora RC14 | qBittorrent 5.3.1 |
| --- | --- | --- |
| libtorrent | 2.1.3.0 (Python binding) | 2.1.3.0 (built-in, `/api/v2/app/buildInfo`) |
| Qt | 6.12.0 / WebEngine 6.140.1 | 6.11.3 |
| Discovery | DHT, UPnP, NAT-PMP, IPv6, LSD (now off by default) | DHT, PeX, LSD, UPnP, NAT-PMP, IPv6 |
| Device | Python `make_session()` in `desktop/transfers.py` | Fresh dedicated profile, WebUI API, `benchmark_qbittorrent.py` |

## Tools

- `benchmark_torrent.py` measures Aevora's session (same `make_session()` as
  the browser). It records one sample per second, median steady-state speed
  (second half), peak, peer and seed counts, CPU and peak memory.
  `--set=key=value` and `--tuned` support controlled setting tests.
- `benchmark_qbittorrent.py` uses the local WebUI API, adds the same
  torrent, samples one per second and reads qBittorrent's process CPU/RSS.
- Runs are 45 seconds, alternating Aevora and qBittorrent, so network and
  swarm conditions affect both clients in the same time window.

## What was compared

libtorrent settings were read from qBittorrent's `sessionimpl.cpp`
(release-5.3.1) and from its WebUI preferences. Both clients run the same
libtorrent version. The differences that mattered:

| Setting | libtorrent default (old Aevora) | qBittorrent 5.3.1 | Aevora RC14 new default |
| --- | --- | --- | --- |
| `mixed_mode_algorithm` | `peer_proportional` (1) | `prefer_tcp` (0) | `prefer_tcp` (0) |
| `connections_limit` | 200 | 500 | 500 |
| Per-torrent connections | default | 100 | 100 |
| `unchoke_slots_limit` | 8 | 20 | 20 |
| Per-torrent upload slots | default | 4 | 4 |
| `file_pool_size` | 40 | 100 | 100 |
| `listen_queue_size` | 5 | 30 | 30 |
| uTP | on | on (TCP + uTP) | **off by default** (new checkbox) |
| Local peer discovery | on | on | **off by default** (checkbox) |
| UPnP / NAT-PMP | on | on | on (separate checkboxes) |
| IPv6 listening | on | on | on (checkbox) |
| Download / upload limits | unlimited | unlimited | unlimited |
| Sequential download | `auto_sequential` on | flag cleared | `auto_sequential` on (kept) |
| Encryption policy | enabled | enabled (RC4 preferred) | enabled |
| Disk cache | `cache_size=2048` (32 MiB) | libtorrent 2 default (not set) | unchanged |

Checked and not a cause: libtorrent version (identical), rate limits (both
unlimited), socket buffers (both defaults, 0 = system), disk I/O read/write
modes and cache (no disk bottleneck seen; both write on the same drive),
alert processing (Aevora has no per-alert Python loop and the benchmark only
polls status once per second), Python overhead (process CPU includes
libtorrent's C++ threads; the Python loop is idle), browser background use
(the benchmark runs the bare session), port mapping (qBittorrent logs
UPnP/NAT-PMP success; Aevora's fixed-port variant gave no gain).

## Step 1 — baseline, 45 s alternating runs

Before tuning, in one time window:

| Run | Client | Median | Peak |
| --- | --- | ---: | ---: |
| 1 | Aevora default | 18.07 MiB/s | 21.93 MiB/s |
| 2 | qBittorrent | 48.96 MiB/s | 62.22 MiB/s |
| 3 | Aevora, connection limits only | 19.16 MiB/s | 26.31 MiB/s |
| 4 | qBittorrent | 51.51 MiB/s | 58.26 MiB/s |
| 5 | Aevora, connection limits only | 15.18 MiB/s | 22.03 MiB/s |
| 6 | Aevora default | 19.97 MiB/s | 23.82 MiB/s |

Connection limits alone did not close the gap (about 2.6x slower).
Aevora connected to about 30–45 seeds while qBittorrent reached about 85.

## Step 2 — single-variable setting tests, 30 s each

| Change from defaults | Median | Peak | Peers median / max |
| --- | ---: | ---: | ---: |
| `mixed_mode_algorithm=0` (prefer TCP) | 40.61 MiB/s | 81.94 MiB/s | 37 / 58 |
| uTP disabled (TCP only) | 97.38 MiB/s | 102.40 MiB/s | 40 / 65 |
| uTP on, sequential flag cleared | 12.55 MiB/s | 14.44 MiB/s | 38 / 53 |
| fixed listen port 6881, uTP on, prefer TCP | 28.32 MiB/s | 68.90 MiB/s | 40 / 78 |
| uTP disabled, sequential flag cleared | 92.85 MiB/s | 102.78 MiB/s | 43 / 118 |

Finding: uTP over UDP was the main bottleneck on this host and network.
Preferring TCP over uTP recovered about half the gap; using TCP only closed
it and doubled seed connections (90+). Keeping libtorrent's automatic
sequential mode helped with uTP on and made little difference with TCP only,
so it stays enabled.

## Step 3 — final alternating validation (last parameters)

Aevora with the new defaults (prefer TCP, TCP-only, 500/100 connections,
20 upload slots, file pool 100, listen queue 30, LSD off, IPv6 on, UPnP and
NAT-PMP on) against qBittorrent, 45 s each, alternating order:

| Round | Aevora median | Aevora peak | Aevora peers median | Aevora CPU | Aevora peak RSS | qBittorrent median | qBittorrent peak | qBittorrent CPU | qBittorrent RSS |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 99.53 MiB/s | 108.29 MiB/s | 92 | 86.1% | 303 MiB | 77.56 MiB/s | 104.61 MiB/s | 105.8% | 110 MiB |
| 2 | 101.72 MiB/s | 110.71 MiB/s | 89 | 94.0% | 316 MiB | 117.11 MiB/s | 120.52 MiB/s | 123.3% | 102 MiB |
| 3 | 101.23 MiB/s | 113.11 MiB/s | 93 | 84.0% | 290 MiB | 102.32 MiB/s | 117.87 MiB/s | 118.6% | 113 MiB |
| Median of trials | **101.23 MiB/s** | **110.71 MiB/s** | 92 | 86.1% | 303 MiB | **102.32 MiB/s** | **117.87 MiB/s** | 118.6% | 110 MiB |

- Median-speed result: Aevora is 1.1% below qBittorrent's median of trials
  (98.9% of qBittorrent). This is within the 10% target.
- Peak result: Aevora's peak median is 6.1% below qBittorrent's (93.9%).
- Aevora's median speed is very stable (99.5–101.7 MiB/s). qBittorrent
  varied more (77.6–117.1 MiB/s).
- Aevora used less CPU (84–94% of one core vs 106–123%) but more memory
  (290–316 MiB vs 102–113 MiB peak working set; Python + libtorrent).
- About 4.2 GB of the 6.2 GB torrent downloaded in each 45 s run, so no
  run reached completion and completion time was not measured.
- CPU percent is for the whole process (all threads) as a share of one
  CPU core.

## Defaults and privacy audit

| Option | Old default | New default | Privacy effect |
| --- | --- | --- | --- |
| UPnP | on | on | Asks the router to open a listening port. Peers and trackers can see your public IP address. Keep on for incoming connections; separate checkbox. |
| NAT-PMP | on | on | Same as UPnP; separate checkbox. |
| Local peer discovery (LSD) | on | **off** | Broadcasts torrent activity to the local network. Devices on the same LAN can see that a torrent is running. Can be turned back on. |
| IPv6 listening | on | on | IPv6 peers can see the public IPv6 address. Turn off to use IPv4 only. |
| µTP (UDP) | on | **off** | TCP only is faster here. Both protocols are unencrypted unless peer encryption is used; no privacy loss in the default. |

DHT and PeX stay on as before. Peers can always see your public IP address;
torrent privacy settings do not hide it.

## Limits

- Two clients were tested on one Windows host and network at one time of
  day. Results vary with ISP congestion and swarm composition.
- The old benchmark (38.88/38.82 vs 70.84 MiB/s) was sequential and is
  superseded by the alternating measurements above.
- No claim is made for other networks. uTP off is a default that can be
  changed in the Downloads window if a network needs it.
