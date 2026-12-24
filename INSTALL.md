# RC15 development

RC15 files are not published yet. Use RC13 until Randall approves a release. See [RC15 guide](RC15.md), [RC15 test report](RC15-TEST-REPORT.md), [RC14 guide](RC14.md) and [Linux build guide](LINUX-BUILD.md). RC15 keeps existing profiles, bookmarks, passwords and site settings. The Android production APK needs the original release keystore; do not create a replacement production key without owner approval.

# RC13 testing

[RC13 setup and limitations](RC13.md). Android uses a new package and begins with an empty profile. Keep earlier installations.

<p align="center"><img src="desktop/aegis.png" width="94" alt="Aevora"></p>
<h1 align="center">Aevora Browser</h1>
<p align="center">Private browsing, local bookmarks and per-site protection<br>Created by Randall Coulter</p>

![Aevora desktop toolbar with an active download](toolbar.png)

Aevora replaces Aegis in place. Keep the existing installation and back up important data before upgrading. Linux retains the Aegis.AppImage path and aegis.desktop launcher ID. Windows retains the installation folder and Android retains org.aegis.preview. These names preserve access to existing data.

## Try Aevora 1.0.0 RC13

Use the RC13 testing files supplied by the maintainer.

| Platform | File |
| --- | --- |
| Windows x64 | Aevora-1.0.0-rc13-Windows-x64.exe |
| Linux x86-64 | Aevora-1.0.0-rc13-x86_64.AppImage |
| Android 9 or later | Aevora-1.0.0-rc13-Android.apk |

**Testing release.** Windows Setup is unsigned. Daily GitHub notifications are enabled. Installation is manual. See [test results](TESTING.md) and [security notes](SECURITY.md) before installing.

## What you can do

- Search with DuckDuckGo, filter ads and trackers, and adjust site rules.
- Save bookmarks and pin favorites to Quick access. On Android, hold the star to see your pins.
- Pair devices on your local network. [Read the pairing guide](LOCAL-SYNC.md).
- On desktop, track downloads from the toolbar and manage torrent transfers.

Windows and Linux use Qt WebEngine. [Android](ANDROID.md) uses System WebView and has a separate mobile interface.

## Install or update

Get your platform file and checksum list from the repository's Releases page once published. Compare the SHA-256 digest with the matching line. A matching checksum detects corruption. Verify the publisher separately.

### Linux x86-64

Close Aevora. From a terminal run

~~~sh
cd ~/Downloads
sha256sum Aevora-1.0.0-rc13-x86_64.AppImage
chmod +x Aevora-1.0.0-rc13-x86_64.AppImage
./Aevora-1.0.0-rc13-x86_64.AppImage --install
~/Applications/Aegis.AppImage
~~~

If FUSE is unavailable, put --appimage-extract-and-run before --install and use it again to launch. Installation replaces ~/Applications/Aegis.AppImage and writes the per-user aegis.desktop and icon. Run without --install for portable use. No root privileges required. Select the default browser separately under Settings. To remove, switch your OS default first and select Settings → Uninstall Aevora from the installed copy. This moves matching files to Trash and retains your profile.

### Windows x64

Close all Aevora windows. Check the file in PowerShell with Get-FileHash .\Aevora-1.0.0-rc13-Windows-x64.exe. Run Setup as your normal user. The old AevoraPreview installation path remains for upgrades. Start menu and desktop shortcuts now say Aevora Browser. Choose Default apps in Windows to assign web links. Remove via Installed apps or Uninstall Aevora Browser. Profile data is separate. Back up before downgrading.

### Android 9+

Verify the APK before opening it. Use the system installer to approve the update over an existing compatible Aevora installation. If Android rejects the signature, stop and keep your current app. Do not uninstall to troubleshoot without a backup. Removing Aevora from system Settings can erase its private data. Keep Android System WebView updated.

## Browser guide

- Desktop defaults to DuckDuckGo. Ctrl+D saves a bookmark, Ctrl+Shift+O opens bookmarks, Ctrl+F searches the page and Ctrl+J opens downloads.
- Select Downloads to manage desktop torrents and choose a destination. Torrent peers can see your network address. There is no built-in VPN.
- Video offers Aevora Player and external mpv. The latter needs mpv and yt-dlp. Android supports external NewPipe. Ad filtering can miss ads and can affect sign-in.
- Review Privacy and cookies before signing in. Private browsing cannot guarantee zero device traces. Bookmarks, saved passwords, downloaded files and preferences can persist. Android WebView has different storage behavior.
- Treat password CSV exports as sensitive plaintext. See [local pairing](LOCAL-SYNC.md) for device sync. Never attach profile files to issues.

## Project

[Build instructions](BUILD.md) · [Release signing](RELEASING.md) · [Security](SECURITY.md) · [Tests](TESTING.md) · [Contributing](CONTRIBUTING.md) · [Changes](CHANGELOG.md)

Older notes in HISTORY.md and LEGACY-BUILD.md describe previous versions. The original Aevora source is GPL-3.0. See LICENSE, COPYRIGHT.txt and platform notices for dependencies.

© 2026 Randall Coulter
