# Building and testing Aevora 1.0.0 RC15 on EndeavourOS

These steps build the Linux x86-64 AppImage natively on EndeavourOS. Use a regular user account. Do not run Aevora or the build as root.

## 1. Install dependencies

~~~sh
sudo pacman -S --needed base-devel curl tar squashfs-tools fuse2 python
~~~

`base-devel` supplies the compiler tools needed by any package built locally. `squashfs-tools` supplies `mksquashfs` and `unsquashfs` with zstd support. `fuse2` lets the AppImage mount directly. `python` runs the source sync check and the archive check.

The build needs internet access to download three pinned items:

- CPython 3.12.10 standalone from `astral-sh/python-build-standalone` release `20250409`, SHA-256 `e9cf6f7da499a4400ba30ae1da8f7ef25ce97827bd8c1084717aa05438035186`.
- AppImage type 2 runtime from `AppImage/type2-runtime` release `20251108`, SHA-256 `2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d`.
- Python packages pinned in `requirements-linux.txt` from PyPI.

The script checks each download digest before use and caches accepted files in `.linux-build/`.

## 2. Extract the source and check files

~~~sh
unzip Aevora-1.0.0-rc15-Source.zip -d Aevora-Browser-rc15
cd Aevora-Browser-rc15
sha256sum -c SHA256SUMS
~~~

The source ZIP includes all application sources, the `AppDir` template, `requirements-linux.txt`, `build-linux.sh` and the desktop, Android and Windows source files.

## 3. Build and verify the AppImage

~~~sh
chmod +x build-linux.sh
./build-linux.sh
~~~

The script:

1. Checks Linux x86-64, a regular user, required tools and zstd support.
2. Checks that `desktop/`, `win/` and `AppDir/usr/app/` sources match.
3. Downloads and verifies CPython 3.12.10 and the AppImage runtime.
4. Stages `AppDir` in `.linux-build/AppDir` and installs the pinned requirements into the application folder.
5. Packs the AppImage to `../v130/Aevora-1.0.0-rc15-x86_64.AppImage`.
6. Extracts the image and checks required files, including the launcher, Python, Qt WebEngine, ad-block modules and the matching `aegis.py`.
7. Runs the packaged offscreen self-test with a temporary `HOME`.
8. Prints the AppImage path and SHA-256 digest.

You can change the output folder with `OUT_DIR=/path ./build-linux.sh`. You can change the work folder with `WORK=/path`.

## 4. Launch the AppImage

~~~sh
chmod +x ../v130/Aevora-1.0.0-rc15-x86_64.AppImage
../v130/Aevora-1.0.0-rc15-x86_64.AppImage
~~~

If FUSE is unavailable or the mount fails, run:

~~~sh
../v130/Aevora-1.0.0-rc15-x86_64.AppImage --appimage-extract-and-run
~~~

To install for the current user only:

~~~sh
../v130/Aevora-1.0.0-rc15-x86_64.AppImage --install
~/Applications/Aegis.AppImage
~~~

## 5. Test the AppImage

Run the packaged self-test:

~~~sh
HOME="$(mktemp -d)" QT_QPA_PLATFORM=offscreen \
  ../v130/Aevora-1.0.0-rc15-x86_64.AppImage --appimage-extract-and-run --self-test
~~~

Check the digest:

~~~sh
sha256sum ../v130/Aevora-1.0.0-rc15-x86_64.AppImage
~~~

Manual checks on a real desktop:

1. Launch with no saved homepage. DuckDuckGo must open in one tab. No blank tab must remain.
2. Open Settings, set a custom HTTPS homepage, save, close and reopen Aevora. The custom homepage must open at startup. Press Home and confirm it opens the same page.
3. Enable ads and tracker blocking, then confirm the homepage loads and the Shield count changes on a site with ads. The homepage must not skip normal ad filtering.
4. Try an HTTP address and a site with an invalid certificate. The address must upgrade to HTTPS or be refused. A certificate error must be shown, not bypassed.
5. Turn on "Remember logins and site data" and "Restore previous saved-session tabs at startup". Open two HTTPS tabs, close and reopen Aevora. Both tabs must return. Turn session restoration off and confirm the saved list is cleared.
6. In a private session (Remember logins off), open tabs, close Aevora and reopen it. The private tabs must not return. Confirm the settings file has no saved private URLs:

~~~sh
grep -i sessionTabs ~/.config/Aegis/Browser.conf || true
~~~

7. Check that no private tab appears in saved session data after any close or restart.

## 6. Report results

Record the AppImage SHA-256 digest, EndeavourOS version, desktop session (X11 or Wayland), and each manual check result. Do not publish or push until Linux, Windows and Android have been tested and the release is approved.
