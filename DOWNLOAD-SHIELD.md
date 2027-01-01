# Aevora Download Shield

Download Shield is the integrated malware protection in Aevora RC16. It checks
browser download addresses, stages files in a private folder, scans them locally,
and keeps uncertain or dangerous downloads out of reach until the user explicitly
rescans, restores or deletes them. Completed torrent files are scanned in place.

Nothing is uploaded. Files, file hashes, URLs and scan results stay on the local
device. Aevora does not call a cloud reputation or upload service.

## Statuses

| Status | Meaning |
| --- | --- |
| Scanning | A local scan is queued or running in the background. |
| No Threats Detected | The local scan found no threats and no suspicious indicators. Browser downloads are released to the chosen save path. |
| Threat Detected | A known malicious hash was matched or the scanner reported malware. The file is quarantined. |
| Suspicious | The file or archive needs review (for example executable, disguised type, traversal, encrypted archive, bomb warning, ransomware note, timeout or a scanner limit warning). The file is quarantined. |
| Scan Unavailable | No scanner is available, the signature database is missing, or the scanner failed. The file is held in quarantine instead of being released. |

## Browser downloads

1. Before accepting the download, Download Shield checks the final download URL
   and recent mainframe navigation redirects from the Guard trail. HTTPS is
   required; HTTP, credential-bearing URLs, invalid URLs and hosts on the local
   blocked list are rejected. Suspicious names (double extensions, executable
   types, ransomware-note names, control characters, traversal components) add
   warnings.
2. The download is written to a per-download private staging folder (0700) under
   the local Download Shield data folder, not directly to the destination.
3. After the transfer finishes, the worker computes the SHA-256 hash locally,
   compares it with `malware_hashes.txt` (including the EICAR test hash) and
   inspects file type, filename and archive metadata. It then runs the local
   scanner with limits and a timeout.
4. Only a clean result with no warnings is atomically delivered to the chosen
   destination. A threat, suspicion or unavailable scan moves the staged file
   into quarantine (0600) and keeps the chosen destination empty.
5. The Downloads window has a Shield status column and tooltip. The Shield
   manager shows details and provides Open file (clean only), Rescan,
   Restore…, Delete and Update signatures. Opening a non-clean item is blocked.

## Torrent files

When a torrent transfer finishes, the completed folder is scanned by the same
background worker. Clean items show `No Threats Detected`. A threat or suspicious
file is moved from the torrent folder to quarantine, while the transfer status
stays `Complete`. Restore puts held files back only after explicit confirmation;
Rescan can restore files if the rescan finds them clean. Symlinks and special
files are never followed.

## Detection and limits

- ClamAV on Linux and Microsoft Defender on Windows. ClamAV is run with archive
  scanning, heuristic alerts, alerts for exceeded limits or encrypted archives,
  recursion limits and time limits: max file 256M, max scan 512M, max files
  10000, scan timeout default 60 seconds. The outer process timeout is the scan
  timeout plus 5 seconds, and the process group is killed on timeout.
- Measured scan cost on the build host (2026-12-31, ClamAV 1.5.5/28126,
  database 2026-09-17): a clean 1 MiB file took 5.47 s, a clean 100 MiB file
  6.84 s, and the 68-byte EICAR file 5.43 s (detected as
  `Eicar-Test-Signature`). The scanner process peaked at 149% CPU and about
  975–1047 MiB RSS while loading the local signature database. During a
  concurrent 100 MiB scan, offscreen Aevora window-ready median moved from
  371 ms to 387 ms (+16 ms) and the local page-load median stayed 31 ms.
  Scans run asynchronously in one serialized background worker so the browser
  UI is not blocked; scan results and release/quarantine actions are reported
  when the scan finishes.
- Windows uses `MpCmdRun.exe -Scan -ScanType 3 -File <path> -DisableRemediation`
  when Microsoft Defender is present; ClamAV is the fallback if installed.
- Before calling a scanner, Aevora inspects metadata without extracting archives:
  ZIP/ZIP-based containers (including nested ZIPs up to 16 MiB and depth 3) and
  raw TAR. Warnings cover unsafe paths (`..`, absolute paths, drive paths),
  symlinks, special files, encrypted entries, executable entries, nested
  archives, too many entries (>2000), total expanded size (>1 GiB) and
  compression ratio (>200 after 50 MiB). An archive that cannot be inspected is
  suspicious. File magic is checked against the extension (for example PE/ELF
  in a document or double extension), scripts and HTML disguised as documents
  are flagged, and small text files are checked for ransomware-note phrases.
- Downloaded files are never executed during inspection. Scans run in one
  background daemon worker with a queue, so startup and browsing are not blocked.
  Scanner binaries are only started when a file needs scanning.
- Records and quarantine are stored in
  `$XDG_DATA_HOME/aegis/download_shield/` (default
  `~/.local/share/aegis/download_shield/`): `records.json`, `staging/` and
  `quarantine/` with private permissions. Records keep metadata, hashes,
  findings and paths locally. Clean record history is capped at 100 entries.
  Quarantine is kept until Delete or an explicit Restore.

## Signature updates and controls

- Settings → Download Shield has:
  - Scan browser downloads and completed torrents before opening (default on).
  - Update malware signatures automatically (default on).
  - Download Shield manager… and Update malware signatures now.
- The Downloads window and Shield manager also have Shield manager… and Update
  signatures buttons, a scanner/signature status label, and readable results.
- When ClamAV is missing on Linux, Transfers, Shield manager and Settings show
  **Install ClamAV…**. The action shows the exact fixed package-manager command
  first and requires an explicit confirmation; after confirmation it runs
  asynchronously through `pkexec` (no shell, no password read or stored by
  Aevora). Supported package managers: pacman, apt-get, dnf, zypper and apk.
  If `pkexec` is unavailable, the dialog shows the exact command to run in a
  terminal instead. When ClamAV is already installed the install button is
  hidden. The Shield manager and Settings views (and the missing-scanner case) were
  visually checked with screenshots captured at 100/125/150/200% in
  `.rc16-live/phase4/shots/`; the Shield manager date column clipping found at
  100% was fixed, and a scanner status line was added to Transfers and
  Settings so signature age/outdated warnings are visible without opening the
  manager. The settings 200% capture used a forced scale on the already
  scaled host virtual screen; 100/125/150% fit without clipping.
- The Download Shield manager shows the signature database date and age. Age
  older than 7 days is marked `outdated — update signatures`; 1–7 days shows
  `N days old`; younger shows less than 1 day old. Scanner unavailable and
  missing-database states are shown explicitly.
- Automatic checks are scheduled 30 seconds after the Transfers panel starts,
  at most once per local day (`shieldLastUpdateCheck`). They never run during
  browser startup.
- Linux uses `freshclam --quiet` only when the ClamAV database folder is writable
  by the current user. Otherwise automatic checks record `needs_approval` and
  never elevate silently. A manual update first asks for confirmation in the
  UI, then runs the fixed command `pkexec freshclam --quiet`; cancellation is
  reported as not updated. The latest attempt, error or success time, method
  and database date/age are persisted in `<shield root>/signature_status.json`
  and shown in Downloads, Shield manager and Settings (for example
  `last successful update: 2026-12-31 18:42`). Signature age older than 7 days
  is shown as outdated.
- Linux prefers one shared ClamAV daemon: when `clamdscan --ping 1` succeeds,
  scans use `clamdscan --stream` (one database in memory); otherwise
  `clamscan` is used. A process-wide semaphore limits scans to one at a time
  (`AEVORA_MAX_CONCURRENT_SCANS`, default 1). Downloads and Shield manager
  show whether the shared service is in use; a manual **Shared ClamAV
  service…** action can enable/start `clamav-daemon` with explicit confirmation.
- Windows uses Microsoft Defender signature update (`MpCmdRun.exe
  -SignatureUpdate`).
- Manual updates run asynchronously; failures and timeouts are reported in the
  status label without blocking the UI.

## Licensing, packaging and platform investigation

Investigated 2026-12-31 on the build host:

- **Linux ClamAV:** installed package `clamav 1.5.5-1`, license `GPL-2.0-only`,
  installed size 172.56 MiB, database `/var/lib/clamav` 108 MiB. The installed
  database was dated 2026-09-17 (`daily-28126.cvd`, ClamAV 1.5.5/28126) and
  `clamav-freshclam` was inactive/disabled. No package was installed for this
  work. Download Shield does not bundle ClamAV or its database in the AppImage;
  it calls the system `clamscan` and `freshclam` binaries. This keeps the
  AppImage size and GPL distribution obligations unchanged. If ClamAV is absent,
  downloads remain held with `Scan Unavailable` and the UI explains how to
  install it. Freshclam normally needs the packaged `clamav-freshclam` service or
  administrator permission for `/var/lib/clamav`.
- **Windows Microsoft Defender:** built into supported Windows versions and
  managed by Windows Security; it is proprietary and cannot be redistributed
  with Aevora. Download Shield calls the local `MpCmdRun.exe` when present and
  never uploads files itself (Defender cloud protection is a Windows policy
  setting outside Aevora's control). ClamAV is available as an optional
  fallback with a separately installed ClamAV database (`AEVORA_CLAMAV_DIR`,
  Program Files/ProgramData ClamAV paths or user `.clamav`). The Windows
  installer was rebuilt on 2027-01-01 and includes the Download Shield files.
  Focused Defender checks with a fake `MpCmdRun.exe` passed (detection,
  clean/threat/timeout/error results, update command and UI label).
  Owner-reported Windows manual acceptance passed 14/14 on 2027-01-01 with
  automatic VPN protection disabled; per-check Defender runtime output is not
  separately logged in this report.
- **Android:** no supported built-in local file-scanning API is available to a
  browser app. Google Play Protect is a system/cloud service without a general
  local scan API; third-party AV SDKs are often proprietary, may upload files
  or require paid licenses; ClamAV has no official maintained Android build.
  Download Shield is not implemented on Android in RC16. Android RC16 is
  production-signed and owner-reported Android manual acceptance passed 11/11.
  Android protections remain app sandboxing, guarded browsing and system Play
  Protect; any future Android Download Shield needs a separate design and
  privacy review before adding an SDK or cloud check.
- No system package installation was performed. In the 2026-12-31 follow-up,
  approved `freshclam` updated the database and approved `systemctl enable --now
  clamav-daemon` enabled the shared service. Installing ClamAV on another Linux
  system or updating `/var/lib/clamav` still needs user approval.

## Verification

- `download_shield_test.py` covers URL/redirect/blocklist/credential checks,
  known hashes, EICAR with the bundled hash list and with real ClamAV,
  clean files and archives, ZIP traversal/symlink/bomb/encrypted entries,
  disguised files, scripts, executables, ransomware patterns, scanner failure
  and timeout, async statuses, quarantine persistence/rescan/restore/delete,
  torrent scanning/quarantine/restore, signature update controls, Download
  Shield settings, manager dialog and staged WebEngine download.
- `download_test.py` was updated to wait for the asynchronous scan and checks
  staging, release and the Shield record.
- Existing Desktop, RC15/RC16, VPN, password, printing, torrent, session,
  trusted, YouTube, mobile, video, player, startup and source sync tests were
  rerun; results are recorded in `RC16-TEST-REPORT.md`.
- `bash build-linux.sh` on 2026-12-31 passed packaged file verification and
  the packaged offscreen self-test. Final Linux AppImage SHA-256
  `37a586be95fff89173570d63ed14a3799a3173ac82283cd39b9792597b38c4d0`
  (the earlier 2026-12-31 builds `9381d30d…` and `32dbdc4b…` were superseded).
- The previous accepted RC16 AppImage is preserved as a rollback copy (SHA-256
  `170bde25c23c5f4820ea8e57c3311d7a4c839a20ddc8cb42d86c8d42e3e239c4`) in
  `.rc16-rollback-203644/Aevora-1.0.0-rc16-x86_64.AppImage`. The new Linux
  AppImage includes Download Shield; RC15 is not overwritten and RC16 is not
  published.
- Windows final build (2027-01-01): `download_shield.py`, `malware_hashes.txt`
  and `download_blocklist.txt` are in the 7-Zip listing of
  `../v130/Aevora-1.0.0-rc16-Windows-x64.exe`; `download_shield_test.py` and
  `rc16_windows_defender_test.py` passed against `win/` sources. These are
  fixture/simulated checks. Owner-reported Windows manual acceptance passed
  14/14 with automatic VPN protection disabled; per-check Defender runtime
  output is not separately logged here.

### Follow-up live verification (2026-12-31)

- With explicit administrator approval, `pkexec freshclam --quiet` returned 0
  and updated `/var/lib/clamav/daily.cvd` from 2026-09-17 (28126) to
  2026-12-31 (28227; reported by Download Shield as less than 1 day old).
  `pkexec systemctl enable --now clamav-daemon` enabled and started the shared
  service; `clamdscan --ping 1` returned `PONG`. The implementation was fixed
  to pass the required numeric argument to `--ping`.
- Live shared-service scans (`.rc16-live/acceptance/shared-live` check) delivered
  a clean file as `No Threats Detected` (`ClamAV shared service`) and detected
  EICAR as `Threat Detected` (`Eicar-Test-Signature`) with a quarantine path.
  Measured memory on this host: shared `clamd` ~984 MiB RSS once, standalone
  `clamscan` peak ~979 MiB per invocation, and `clamdscan` client ~18.5 MiB.
  Sharing removes the repeated ~1 GiB per-scan process; the daemon still holds
  one ~1 GiB database.
- The Download Shield admin-update path was exercised live
  (`.rc16-live/acceptance/shield-live-184202`): an automatic update without
  elevation recorded `needs_approval: true` and no success; a manual elevated
  update ran `freshclam (administrator)`, returned `ok: true`, recorded
  `last_success`, persisted `signature_status.json`, and displayed `last
  successful update: 2026-12-31 18:42` with `scan_limit: 1` and shared service
  active. A fresh profile that has never recorded an update still shows `none
  recorded` until Aevora records one.

## Known limits

- Download Shield is not a real-time kernel antivirus and does not scan files
  downloaded by other apps. If the scanner is missing or its signatures are
  stale, files are held rather than trusted.
- Heuristics are warnings, not proof of malware. Restore is explicit and can
  release a suspicious or detected file after the user accepts the risk.
- ClamAV scans archives internally with its own limits; Aevora's metadata
  inspection does not extract archives. Compressed TAR streams rely on ClamAV's
  scan limits. A standalone `clamscan` load on the build host took about
  5.5 seconds and roughly 1 GiB RSS; scans therefore run asynchronously and
  serialized in one worker. With the shared `clamd` service active, only the
  daemon holds the database (~984 MiB measured); the client uses ~18.5 MiB.
  Real Microsoft Defender scans are not separately logged in this report.
- Microsoft Defender integration is in the rebuilt Windows installer. Automated
  checks used a simulated `MpCmdRun.exe`; owner-reported Windows manual
  acceptance passed 14/14 with automatic VPN protection disabled. Android
  Download Shield is not implemented. The RC16 Android APK is production-signed
  and passed owner-reported manual acceptance 11/11.
