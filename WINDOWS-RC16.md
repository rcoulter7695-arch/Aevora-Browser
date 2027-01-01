# Build and test Aevora 1.0.0 RC16 on Windows x64

Final RC16 Windows build: 2027-01-01. The installer is unsigned and was built
on Linux from the RC15 staged embeddable Python 3.12.10 runtime plus current
RC16 sources and the `pypdf`/`pypdfium2` wheels. It was validated under Wine
for silent install from RC15, upgrade to RC16 and uninstall. Owner-reported
manual acceptance on Windows passed **14/14** with automatic VPN protection
disabled. See "Final manual acceptance" below.

- Artifact: `../v130/Aevora-1.0.0-rc16-Windows-x64.exe`
- SHA-256: `3e20d01dd8bb041cc6f902cb62d06e7910f4908fa20e0295d233077618361609`
- Size: 245,825,948 bytes
- Build log: `.rc16-live/logs/win-build-20270101-final.log` (NSIS RC=0)

## Final manual acceptance (owner-reported)

- Owner-reported Windows manual acceptance: **14/14 passed** on 2027-01-01
  with automatic VPN protection disabled. Per-check logs are not stored in
  this repository.
- **Windows RiseupVPN automatic protection is unsupported.** The official
  Windows RiseupVPN app has no kill switch and no Linux-style local API.
  Selecting RiseupVPN on Windows detects the app or shows the official link
  and fails closed for torrents. This remains unsupported for future work.
- **Known popup defect:** the Windows VPN error popup truncates its message.
  Record this limitation for future correction. The approved installer was
  not modified.
- The approved installer was not rebuilt after manual acceptance. Its SHA-256
  remains `3e20d01dd8bb041cc6f902cb62d06e7910f4908fa20e0295d233077618361609`.

## What changed from RC15 staging

- Copy the updated shared sources from `desktop/` with
  `python3 sync_sources.py` (keeps `win/` and `AppDir/usr/app/` matching).
- Windows runtime staging includes the two new RC16 wheels:
  - `pypdf==7.4.2` (pure Python; under `win/pypdf/`)
  - `pypdfium2==5.16.1` (includes `win/pypdfium2_raw/pdfium.dll`)
- `requirements-linux.txt` pins the same package versions. Do not omit
  `pypdfium2_raw/pdfium.dll`.
- The rebuilt installer contains the current shared modules, including
  `aegis.py`, `download_shield.py`, `malware_hashes.txt`,
  `download_blocklist.txt`, `printing.py`, `credential_store.py`, `vpn.py`,
  `transfers.py`, `privado_app.py`, `riseup_app.py`, `youtube.js`, `pypdf`
  and `pypdfium2_raw/pdfium.dll`. The 7-Zip listing is in
  `.rc16-live/logs/win-archive-final-20270101.txt`.
- `files.nsh` was regenerated from the populated `.rc16-live/win-stage/win`
  tree (5,785 entries) and copied to the repository root.
- `setup.nsi` keeps the RC15 install folder `%LOCALAPPDATA%\Programs\AegisPreview`,
  Start-menu shortcuts and ARP `DisplayVersion=1.0.0-rc16`, Publisher
  `Randall Coulter`.

## Download Shield and Microsoft Defender

- `download_shield.py` is packed in the installer and integrated into the
  Downloads window, completed-torrent scanning, quarantine/rescan/restore/delete,
  signature status and settings. See `DOWNLOAD-SHIELD.md`.
- On Windows, Download Shield detects Microsoft Defender and uses
  `MpCmdRun.exe -Scan -ScanType 3 -File <path> -DisableRemediation` with a
  process timeout and exit-code handling. It can run `MpCmdRun.exe
  -SignatureUpdate` for signature updates. ClamAV is the fallback if installed.
- Focused Defender checks passed using a fake `MpCmdRun.exe` and a
  temporary ProgramData tree: detection, clean/threat/timeout/error scan
  results, update command and UI label
  (`.rc16-live/logs/windows-defender-test-20270101.log`, RC=0).
- **Not runtime-tested on Windows:** real `MpCmdRun.exe`, Defender signatures,
  quarantine behavior, Windows service/permission behavior, or native
  Defender scan output. Treat Defender integration as source-tested and
  fixture-tested only.

## Windows Python runtime smoke tests under Wine

Using the staged Windows Python 3.12.10 in the copied Wine prefix:

- `import pypdf` returned version `7.4.2`.
- `pypdfium2` opened a generated PDF and rendered a 200x200 bitmap using the
  bundled `pypdfium2_raw/pdfium.dll`
  (`.rc16-live/logs/wine-python-pdf-20270101.log`, RC=0).
- `device_unlock.dpapi()` encrypt/decrypt round trip passed
  (`.rc16-live/logs/wine-python-dpapi-20270101.log`, RC=0).
- PyQt6 started offscreen, `printing.py` imported, and page-range parsing
  passed (`.rc16-live/logs/wine-python-printing-20270101.log`, RC=0).

These are Windows-runtime import/smoke checks under Wine, not native Windows
GUI, printer, credential-store or browser acceptance.

## Wine install, upgrade from RC15 and uninstall

Final installer cycle (`.rc16-live/wine-prefix-rc16`, logs
`.rc16-live/logs/wine-final-*-20270101.log`):

1. Silent install of `Aevora-1.0.0-rc15-Windows-x64.exe /S` succeeded
   (RC=0); `pythonw.exe` and `aegis.py` were installed.
2. Wrote `AppData/Roaming/Aegis/Browser/profile.ini` with
   `marker=rc15-final-upgrade-preserved`.
3. Silent upgrade with the final RC16 installer `/S` succeeded (RC=0).
   Installed `vpn.py`, `transfers.py`, `download_shield.py`, `aegis.py`,
   `printing.py`, `credential_store.py`, `privado_app.py`, `riseup_app.py`
   and `youtube.js` matched `win/`; `pypdfium2_raw/pdfium.dll` was present;
   the profile marker was preserved; Start-menu shortcuts existed.
4. ARP query showed `DisplayName=Aevora Browser`,
   `DisplayVersion=1.0.0-rc16`, Publisher `Randall Coulter` and the expected
   install location. A separate reinstall confirmed the ARP values.
5. Silent `Uninstall.exe /S` succeeded (RC=0): install folder removed, ARP
   key removed, Start-menu shortcuts removed, profile marker preserved.

## Automated feature tests against Windows sources

All ten suites passed with `PYTHONPATH=win:AppDir/usr/app` and the bundled
Python 3.12 runtime in offscreen Qt mode
(`.rc16-live/logs/windows-feature-tests-final-20270101.log`,
`WINDOWS_FINAL_FAILURES=0`):

- `rc16_printing_test.py`
- `rc16_password_test.py`
- `rc16_final_usability_test.py` (homepage, torrent controls and UI checks)
- `youtube_test.py`
- `torrent_recovery_test.py`
- `download_shield_test.py`
- `rc16_privado_app_test.py`
- `rc16_riseup_app_test.py`
- `rc16_vpn_test.py`
- `source_sync_test.py`
- Plus `rc16_windows_defender_test.py` at the repository root (RC=0)

These are shared-source fixtures executed on Linux with `win/` on the import
path. They are not native Windows GUI or browser acceptance.

## VPN protection and failure modes on Windows

- **PrivadoVPN installed app (Windows default Protected method).** Aevora
  detects the official app, launches it when needed and controls it only
  through its official local MCP server (Settings > Application > MCP Server,
  version 4.1+, default port 5801). It verifies connection status and a
  PrivadoVPN adapter, binds the torrent libtorrent session only to that
  adapter's IPv4 address (UPnP, NAT-PMP, LSD and IPv6 disabled), pauses on loss,
  reconnects with backoff and disconnects only Aevora-owned sessions.
  - **Not OS isolation:** this is adapter binding plus status checks, not a
    kernel firewall, network namespace or OS kill switch. The UI summary now
    says `Protected — PrivadoVPN app connected; torrents bound to its adapter
    (not an OS kill switch)` and the Settings note says adapter binding only.
  - Tested with a fake local MCP server, fake adapter and injected launcher
    only. A real PrivadoVPN installation, network and leak test on Windows is
    **pending**; do not claim live VPN protection or leak isolation.
  - Failure mode on Windows is **pause and reconnect**. The
    continue-without-VPN option is not shown on Windows, `failure_mode()`
    returns `pause`, and `set_failure_mode('continue')` raises an error. The
    continue-without-VPN fallback is only for the isolated Linux RiseupVPN
    worker (it requires `uses_worker_session()`); Windows never silently
    continues unprotected. Explicit Unprotected mode remains a separate,
    confirmed choice.
- **RiseupVPN on Windows:** detection and official download link only;
  fail-closed for torrents. The official Windows app has no kill switch and no
  Linux-style local API. Selecting RiseupVPN does not start protected torrents.
- **WireGuard helper:** Linux-only; Windows does not install or run the
  isolated WireGuard helper.
- **No claim of isolation:** Windows has no per-process Linux-style network
  namespace. Only the adapter binding described above is implemented, and it
  has not been live-verified.

## Manual Windows verification checklist

Owner-reported manual acceptance passed 14/14 on 2027-01-01 with automatic
VPN protection disabled. Windows RiseupVPN automatic protection remains
unsupported, and the Windows VPN error popup truncates its message; document
both limitations for future correction. Keep this checklist for future
re-tests. Real Microsoft Defender runtime output and live PrivadoVPN
network/leak results are not separately logged in this report.

1. Install RC16 over an existing RC15 install and confirm bookmarks, passwords
   (including migration/unlock), settings and profile data remain.
2. Launch from the Start-menu shortcut, check Settings/About shows
   `1.0.0-rc16`, then open the homepage and test YouTube blocking.
3. Print a page (Ctrl+P, menu, right-click, preview, Save as PDF and a
   physical printer if available).
4. Test saved passwords, password change and auto-lock; note that PIN setup
   requires DPAPI on Windows.
5. Test Download Shield with a clean file and a test threat/EICAR file; confirm
   Microsoft Defender detection, scan result, quarantine/rescan/restore/delete
   and signature-update status. Do not use a real malware sample.
6. Test torrent controls (start, pause, resume, stop, delete, reconnect).
7. Optional PrivadoVPN app live test (required before relying on automatic
   Windows protection): install official PrivadoVPN 4.1+, enable Settings >
   Application > MCP Server, choose "PrivadoVPN app" in Downloads > VPN
   protection, and follow the live network/leak checklist in `VPN.md`
   (adapter binding, public IP, disconnect pause, reconnect/resume, user
   session preservation and owned-session disconnect). Also confirm that the
   VPN failure mode offers only pause/reconnect.
8. RiseupVPN Windows check: install the official app (or not) and select the
   RiseupVPN method; confirm Aevora detects it/shows the official link and
   refuses to start protected torrents.
9. Uninstall and confirm program removal keeps user profile data.

Manual Windows acceptance is complete per owner report (14/14, automatic VPN
protection disabled). Do not claim live PrivadoVPN network/leak protection,
Windows isolation or a verified Windows kill switch.

Created by Randall Coulter · © 2026 Randall Coulter
