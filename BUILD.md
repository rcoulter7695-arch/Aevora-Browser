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

`desktop/` is the authoritative source for shared desktop code. Edit it, then run `python sync_sources.py` to copy shared files to `win/` and `AppDir/usr/app/`. `python source_sync_test.py` checks the copies. Keep platform-specific files (for example `win/start.py`, `win/aegis.ico` and `win/python312._pth`) untouched. Configure the release channel before packaging if applicable. Create ../v130 for desktop RC15 and ../v130 for Android RC15. After source edits and final artifact builds, regenerate SHA256SUMS before distribution.

* **Linux x86-64 (EndeavourOS and other Linux hosts):** use `bash build-linux.sh`. The script checks dependencies, verifies the pinned CPython 3.12.10 standalone archive and AppImage type 2 runtime 20251108 by SHA-256, installs `requirements-linux.txt` into a work copy of `AppDir`, builds `../v130/Aevora-1.0.0-rc15-x86_64.AppImage`, extracts it to verify packaged files and runs the packaged offscreen self-test with a temporary HOME. See `LINUX-BUILD.md` for dependency install, build, launch and test commands. The older manual recipe still works: AppDir/usr/bin/python3.12 and its standard library, dependencies in AppDir/usr/app, executable AppDir/AppRun, x86-64 AppImage type 2 runtime named runtime, squashfs-tools with zstd, then `bash image.sh`. Test on a real display.
* Windows x64 (compile on the Windows computer): follow the exact transfer, build and test steps in [WINDOWS-RC15.md](WINDOWS-RC15.md). Keep the existing staged embeddable Python 3.12.10 runtime in `win/` (including `python312._pth` and `start.py`) and copy the updated shared files from `desktop/` with `python sync_sources.py`. Confirm `python source_sync_test.py` passes. If the runtime is not staged yet, unpack the embeddable x64 Python 3.12 distribution into `win/` and install the pinned wheels with Python 3.12 `pip install --no-cache-dir --disable-pip-version-check --target win --only-binary=:all: -r requirements-linux.txt` (the file pins the same package versions; the Windows `win_amd64` wheels include libtorrent 2.1.3). Preserve the bundled Qt DLL layout. Run `python pack.py` to regenerate `files.nsh` from that clean staging tree, then run `makensis setup.nsi` with NSIS 3. The output is `..\v130\Aevora-1.0.0-rc15-Windows-x64.exe`. Inspect the file list before distribution. Use a fresh VM to test install, upgrade from RC14 and removal.
* Android on Linux/EndeavourOS: install JDK 21, `zip` and `unzip`. Download Platform 35 and Build Tools 35.0.0 into the ignored folders:
  ~~~sh
  curl -LO https://dl.google.com/android/repository/platform-35_r02.zip
  curl -LO https://dl.google.com/android/repository/build-tools_r35_linux.zip
  unzip -q platform-35_r02.zip -d /tmp/aevora-sdk
  unzip -q build-tools_r35_linux.zip -d /tmp/aevora-sdk
  mv /tmp/aevora-sdk/android-35 ./android-35
  mv /tmp/aevora-sdk/android-15 ./android-15
  ~~~
  The recovered production keystore is `$HOME/.local/share/aevora-signing/android-release.p12`. Run `bash sign-android-release.sh` in a local terminal to enter the password securely, build, sign and verify the APK. The script reads the password without echoing it and never saves it. You can also set `AEVORA_KEY_PASS` at a hidden prompt and run `bash make.sh`, or set `AEVORA_KEY` to another path and let `apksigner` prompt. Do not commit the keystore or password.
* Android uses JDK 21, API 35 in `android-35/` (from `platform-35_r02.zip`) and Build Tools 35.0.0 in `android-15/` (from `build-tools_r35_windows.zip`). `zxing.jar` is in the repository. Set `AEVORA_KEY` to the absolute path of the original release keystore outside the project and run `bash make.sh` for the signed release APK (`org.aevora.browser`, `AndroidManifest.xml`). Keep the key for all future releases. For a non-release test build, use `AndroidManifest-testing.xml` (package `org.aevora.rc15test`, label `Aevora RC15 Testing`) with a separate test keystore; that APK cannot update existing installs. The production release still needs the original release keystore through `AEVORA_KEY`; do not create a replacement production key without owner approval. On Windows, pass the javac bootclasspath with `;` and call `d8`/`apksigner` through `java -cp ...` or their `.bat` files if the shell cannot resolve them.

These are staging recipes. Reproducing byte-identical binaries from a fresh checkout has not been demonstrated. Before a stable tag, pin runtime downloads by digest and verify builds on clean systems.
