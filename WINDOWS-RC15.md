# Build and test Aevora 1.0.0 RC15 on Windows x64

The final RC15 Windows installer was built with NSIS 3 from the staged
embeddable Python 3.12.10 runtime and pinned Windows wheels on Linux. This
guide remains for rebuilding on a Windows computer. The installer is
unsigned, passed automated packaging checks, and was not manually tested on
Windows (owner waived manual Windows acceptance).

The shared desktop source is already synchronized:

- `desktop/` is the authoritative source.
- `win/` holds the shared source copies plus Windows-only startup files.
- `python sync_sources.py --check` and `python source_sync_test.py` pass on
  Linux before transfer.

The source archive omits the staged Windows runtime (Python, Qt, wheels and
`files.nsh` runtime entries). Keep the RC14 Windows staging tree as the
runtime base.

## 1. Transfer files to Windows

Copy these files to a local folder such as `C:\Aevora\rc15\`:

- `Aevora-1.0.0-rc15-Source.zip`
- `SHA256SUMS` from the same release folder

Check the archive digest on Windows in PowerShell:

~~~powershell
Get-FileHash .\Aevora-1.0.0-rc15-Source.zip -Algorithm SHA256
~~~

Compare the value with the line for `Aevora-1.0.0-rc15-Source.zip` in
`SHA256SUMS`.

Extract the archive:

~~~powershell
Expand-Archive .\Aevora-1.0.0-rc15-Source.zip -DestinationPath C:\Aevora\rc15
~~~

The extracted source is in `C:\Aevora\rc15\Aevora-Browser`. If Git Bash or
WSL is available, check the source files from that folder:

~~~sh
cd /c/Aevora/rc15/Aevora-Browser
sha256sum -c SHA256SUMS
~~~

## 2. Use the existing RC14 Windows runtime staging

Copy the RC14 staging folder first, so the working copy can be replaced if
needed. The folder must contain the embeddable Python 3.12.10 runtime and
installed wheels in its `win\` folder, including:

- `win\python.exe`, `win\pythonw.exe`, `win\python312.dll`
- `win\python312.zip` and `win\python312._pth`
- `win\PyQt6\` with the Qt6 DLLs, plugins and `QtWebEngineProcess.exe`
- `win\adblock\`, `win\libtorrent\` or `win\libtorrent*.so`/`.pyd`,
  `win\Cryptodome\`, `win\certifi\`, `win\segno\`, `win\yt_dlp\`
- any other runtime files from the RC14 staging tree

Update only the application sources from the extracted RC15 archive. From
the extracted RC15 source folder:

~~~powershell
cd C:\Aevora\rc15\Aevora-Browser
py -3.12 sync_sources.py
py -3.12 source_sync_test.py
Copy-Item -Recurse -Force .\* C:\Aevora\rc14\Aevora-Browser\
~~~

The copy replaces the shared source files in the existing staging tree and
keeps runtime files that are not in the source archive. Confirm
`C:\Aevora\rc14\Aevora-Browser\win\pythonw.exe` and
`C:\Aevora\rc14\Aevora-Browser\win\PyQt6\` still exist.

If the existing RC14 runtime is not available, stage it fresh in the
extracted RC15 `win\` folder:

1. Install Python 3.12.10 x64 on Windows (needed for `pip`).
2. Download `python-3.12.10-embed-amd64.zip` from
   `https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip`
   and extract it into `win\`. Keep the repository `win\python312._pth` and
   `win\start.py`.
3. From the extracted source root install the pinned Windows wheels:

~~~powershell
py -3.12 -m pip install --no-cache-dir --disable-pip-version-check `
  --target win --only-binary=:all: -r requirements-linux.txt
~~~

   `requirements-linux.txt` pins the same package versions; pip selects the
   `win_amd64` wheels, including `libtorrent` 2.1.3 and Qt WebEngine.
4. Do not delete the Qt DLL/plugin layout inside `win\PyQt6\`. The
   `win\start.py` file sets the Qt plugin, resources and
   `QtWebEngineProcess.exe` paths.

## 3. Build the installer

Install NSIS 3 (for example with `winget install NSIS.NSIS`, or from
`https://nsis.sourceforge.io/`). In the staging folder that contains the
`win\` runtime and `setup.nsi`:

~~~powershell
cd C:\Aevora\rc14\Aevora-Browser
py -3.12 sync_sources.py
py -3.12 source_sync_test.py
py -3.12 pack.py
New-Item -ItemType Directory -Force ..\v130 | Out-Null
makensis setup.nsi
~~~

`pack.py` regenerates `files.nsh` from the complete `win\` staging tree.
Review `files.nsh` and make sure it lists the runtime files. The output is:

`..\v130\Aevora-1.0.0-rc15-Windows-x64.exe`

`setup.nsi` installs to the existing `%LOCALAPPDATA%\Programs\AegisPreview`
folder so RC14 profiles are kept. It registers `Aevora Browser` shortcuts and
removes old Aegis Preview shortcuts.

## 4. Verify on Windows

Use a clean Windows VM or test account first. Record each result.

1. Install RC15 over an existing RC14 installation. Confirm bookmarks,
   passwords, settings and profile data remain.
2. Confirm the Start menu and desktop shortcuts start Aevora Browser.
3. Check install, default-browser registration (`register.nsh` and
   `unregister.nsh`), and uninstall. Uninstall must remove program files but
   keep profile data.
4. Open Settings and confirm the version is `1.0.0-rc15`.
5. Test a CAPTCHA or Cloudflare challenge with default protections, then try
   the per-site verification helper option if needed.
6. Test ChatGPT, Gmail, YouTube and Claude sign-in. For Claude, enable
   "ChatGPT and Claude compatibility" and use `Reset Claude sign-in` in the
   Sign-in check window if the callback stops or the sign-in cookie is
   missing.
7. Test saved passwords, a regular download and a torrent download.
8. Confirm ad blocking and Shield counts still work and certificate errors
   are still shown.

Manual acceptance testing was waived by the owner for RC15. These steps are
kept for optional verification and future rebuilds.
