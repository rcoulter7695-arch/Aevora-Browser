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
- Protected torrents with a VPN are Linux-only in RC16. The Windows build
  contains `vpn.py` for the UI and guard, but protected mode reports that it
  is Linux-only; normal torrents require explicit Unprotected mode.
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

- 7-Zip listing confirmed `aegis.py`, `printing.py`, `vpn.py`,
  `pythonw.exe` and the runtime are packed.
- Wine prefix test:
  1. Silent install of `Aevora-1.0.0-rc15-Windows-x64.exe` succeeded; installed
     `pythonw.exe` and `aegis.py`.
  2. Placed a profile marker at
     `AppData/Roaming/Aegis/Browser/profile.ini`.
  3. Silent upgrade with `Aevora-1.0.0-rc16-Windows-x64.exe` succeeded.
     `aegis.py`, `vpn.py` and `printing.py` matched `desktop/`; `passwords.py`,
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
5. Confirm protected torrents show the Linux-only message; test explicit
   Unprotected mode only if desired.
6. Uninstall and confirm program removal keeps user profile data.

Manual Windows acceptance was not performed; do not describe native Windows
execution or printing as verified.
