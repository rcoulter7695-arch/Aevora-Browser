# Build and test Aevora 1.0.0 RC16 on Windows x64

The RC16 Windows installer was built on Linux from the RC15 staged
embeddable Python 3.12.10 runtime plus the updated RC16 sources and Windows
wheels. The installer is unsigned. It was validated under Wine for silent
install from RC15, upgrade to RC16, and uninstall; it was **not** manually run
on a native Windows computer in this session.

## What changed from RC15 staging

- Copy the updated shared sources from `desktop/` with
  `python3 sync_sources.py` (keeps `win/` and `AppDir/usr/app/` matching).
- Windows runtime staging needs the two new wheels already added for RC16:
  - `pypdf==7.4.2` (pure Python; under `win/pypdf/`)
  - `pypdfium2==5.16.1` (includes `win/pypdfium2_raw/pdfium.dll`)
- `requirements-linux.txt` pins the same package versions; on Windows use
  `py -3.12 -m pip install --no-cache-dir --disable-pip-version-check --target win --only-binary=:all: -r requirements-linux.txt`
  or copy the wheels from a trusted PyPI download. Do not omit
  `pypdfium2_raw/pdfium.dll`.
- Windows protected torrents can optionally use the installed PrivadoVPN app
  through its official local MCP server (Settings > Application > MCP Server,
  version 4.1+, default port 5801). Aevora detects/launches the app, connects
  with `vpn_connect`, verifies status and a PrivadoVPN adapter, binds torrent
  traffic only to that adapter IPv4 (IPv6/discovery off), pauses on loss,
  reconnects, and disconnects only Aevora-owned sessions. Linux has no official
  PrivadoVPN app; the isolated WireGuard helper remains Linux-only. The
  Windows PrivadoVPN path is implemented and tested with a fake MCP server but
  **has not been live-tested with real PrivadoVPN/network/leak checks**.
  Explicit Unprotected mode remains available.
- RiseupVPN on Windows is **detection and official download link only, fail
  closed for torrents**. The official RiseupVPN Windows app has no kill switch
  and its token/web control API is Linux-only. `riseup_app.py` checks standard
  Windows install paths/uninstall registry keys and shows
  `https://riseup.net/en/vpn/windows` when missing; selecting the RiseupVPN
  method on Windows shows the limitation and does not start torrents. Use the
  PrivadoVPN Windows app method or explicit Unprotected mode; on Linux use the
  RiseupVPN app method. No RiseupVPN Windows control or UI automation was
  added.
- The source archive omits the staged runtime. Keep an RC15/RC16 staging tree
  with `win/python.exe`, `win/pythonw.exe`, `win/PyQt6/`, `win/libtorrent/`
  and the other runtime files.

## Build

In the staging folder containing the populated `win\` folder:

```powershell
py -3.12 sync_sources.py
py -3.12 source_sync_test.py
py -3.12 pack.py
New-Item -ItemType Directory -Force ..\v130 | Out-Null
makensis setup.nsi
```

`pack.py` regenerates `files.nsh` from the complete `win\` staging tree for
uninstall. `setup.nsi` outputs `../v130/Aevora-1.0.0-rc16-Windows-x64.exe`,
installs to `%LOCALAPPDATA%\Programs\AegisPreview` to preserve existing
profiles, registers `Aevora Browser` shortcuts and ARP
`DisplayVersion=1.0.0-rc16`.

On this build host, `files.nsh` in the repository was regenerated from the
populated `/tmp/win-staging` tree (5,686 entries) and the installer was built
with the same `setup.nsi`, `register.nsh` and `unregister.nsh`.

## Automated checks performed (2026-12-28)

- 7-Zip listing confirmed `aegis.py`, `printing.py`, `vpn.py`, `privado_app.py`,
  `pythonw.exe` and the runtime are packed. **The RiseupVPN source addition
  (`riseup_app.py`) landed after this installer was built; rebuild before
  publishing RC16 so the installer includes it (not rebuilt in this session).**
- Wine prefix test:
  1. Silent install of `Aevora-1.0.0-rc15-Windows-x64.exe` succeeded; installed
     `pythonw.exe` and `aegis.py`.
  2. Placed a profile marker at
     `AppData/Roaming/Aegis/Browser/profile.ini`.
  3. Silent upgrade with `Aevora-1.0.0-rc16-Windows-x64.exe` succeeded.
     `aegis.py`, `vpn.py`, `privado_app.py` and `printing.py` matched `desktop/`;
     `passwords.py`,
     `pypdf`, `pypdfium2` and `pypdfium2_raw/pdfium.dll` were present; profile
     marker remained; Start-menu shortcuts existed; ARP registry showed
     `DisplayVersion=1.0.0-rc16`.
  4. Silent `Uninstall.exe /S` succeeded: install folder and shortcuts were
     removed, ARP key removed, profile marker preserved.

## Manual Windows verification checklist

1. Install RC16 over an existing RC15 install and confirm bookmarks, passwords
   (including migration/unlock), settings and profile data remain.
2. Launch from the Start-menu shortcut, check Settings/About shows
   `1.0.0-rc16`, then print a page (Ctrl+P, menu, right-click, preview, Save
   as PDF, and a physical printer if available).
3. Test saved passwords, password change and auto-lock; note that PIN setup
   requires DPAPI on Windows.
4. Test normal browsing, ad blocking, Saved session and YouTube.
5. Optional PrivadoVPN app live test (required before relying on automatic
   Windows protection): install official PrivadoVPN 4.1+, enable Settings >
   Application > MCP Server (port 5801), choose protection method "PrivadoVPN
   app" in Downloads > VPN protection, and follow the 10-step live network/leak
   checklist in `VPN.md` (verify adapter binding, public IP, disconnect pause,
   reconnect/resume, user-session preservation and owned-session disconnect).
   Do not describe the Windows app path as verified until this passes. Also
   test explicit Unprotected mode if desired.
6. RiseupVPN Windows check: install the official app (or not) and select the
   RiseupVPN method; confirm Aevora detects it/shows the official link and
   refuses to start protected torrents (fail-closed; no Windows kill switch or
   control API). Do not describe RiseupVPN Windows protection as available.
7. Uninstall and confirm program removal keeps user profile data.

Manual Windows acceptance was not performed; do not describe native Windows
execution, printing or live PrivadoVPN network/leak protection as verified.
