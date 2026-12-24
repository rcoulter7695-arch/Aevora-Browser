# Building Aevora

Use a clean checkout. The source archive omits interpreters, Qt binaries, platform SDKs, signing credentials and generated release packages. Use separate build directories. Never commit a populated runtime. Check SHA256SUMS from the extracted source root with sha256sum -c SHA256SUMS before edits.

## Desktop development

Use CPython 3.12 x64. On Linux run

~~~sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-linux.txt
cd desktop
python aegis.py
~~~

Use a regular user with sandboxing enabled. Keep the packaged filters.txt file. If missing, run python update.py with curl installed. Check availability of the pinned platform wheels. System Qt dependencies and graphics drivers must be supplied by the OS.

## Package staging

`desktop/` is the authoritative source for shared desktop code. Edit it, then run `python sync_sources.py` to copy shared files to `win/` and `AppDir/usr/app/`. `python source_sync_test.py` checks the copies. Keep platform-specific files (for example `win/start.py`, `win/aegis.ico` and `win/python312._pth`) untouched. Configure the release channel before packaging if applicable. Create ../v130 for desktop RC14 and ../v130 for Android RC14. After source edits and final artifact builds, regenerate SHA256SUMS before distribution.

* **Linux x86-64 (EndeavourOS and other Linux hosts):** use `bash build-linux.sh`. The script checks dependencies, verifies the pinned CPython 3.12.10 standalone archive and AppImage type 2 runtime 20251108 by SHA-256, installs `requirements-linux.txt` into a work copy of `AppDir`, builds `../v130/Aevora-1.0.0-rc14-x86_64.AppImage`, extracts it to verify packaged files and runs the packaged offscreen self-test with a temporary HOME. See `LINUX-BUILD.md` for dependency install, build, launch and test commands. The older manual recipe still works: AppDir/usr/bin/python3.12 and its standard library, dependencies in AppDir/usr/app, executable AppDir/AppRun, x86-64 AppImage type 2 runtime named runtime, squashfs-tools with zstd, then `bash image.sh`. Test on a real display.
* Windows requires the embeddable x64 Python 3.12 distribution unpacked in win, keeping python312._pth and start.py. Install matching Windows wheels into win with Python 3.12 pip --target win using the requirements versions. Preserve the bundled Qt DLL layout. Run python pack.py to generate files.nsh from this clean staging tree, then makensis setup.nsi with NSIS 3. Inspect the file list before distribution. Use a fresh VM to test upgrades and removal.
* Android uses JDK 21, API 35 in `android-35/` (from `platform-35_r02.zip`) and Build Tools 35.0.0 in `android-15/` (from `build-tools_r35_windows.zip`). `zxing.jar` is in the repository. Set `AEVORA_KEY` to the absolute path of the original release keystore outside the project and run `bash make.sh` for the signed release APK (`org.aevora.browser`, `AndroidManifest.xml`). Keep the key for all future releases. For a non-release test build, use `AndroidManifest-testing.xml` (package `org.aevora.rc14test`, label `Aevora RC14 Testing`) with a separate test keystore; that APK cannot update existing installs. On Windows, pass the javac bootclasspath with `;` and call `d8`/`apksigner` through `java -cp ...` or their `.bat` files if the shell cannot resolve them.

These are staging recipes. Reproducing byte-identical binaries from a fresh checkout has not been demonstrated. Before a stable tag, pin runtime downloads by digest and verify builds on clean systems.
