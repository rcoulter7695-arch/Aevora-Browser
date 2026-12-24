<p align="center"><img src="desktop/aegis.png" width="84" alt="Aevora logo"></p>
<h1 align="center">Aevora Browser</h1>
<p align="center"><strong>A New Era of Privacy</strong><br>Private sessions, a compact toolbar and protection you can adjust for each site.</p>

**RC14 is in development and not published.** RC13 is the current fallback for Windows, Linux and Android. [RC14 development guide](RC14.md) · [Progress log](RC14-PROGRESS.md) · [Test report](RC14-TEST-REPORT.md) · [RC13 trusted sites guide](RC13.md)

<p align="center"><strong>Public preview · 1.0.0 RC13</strong></p>
<p align="center">
<a href="https://github.com/rcoulter7695-arch/Aevora-Browser/releases/download/v1.0.0-rc13/Aevora-1.0.0-rc13-Windows-x64.exe"><img src="docs/windows.svg" alt="Download Windows x64"></a>
<a href="https://github.com/rcoulter7695-arch/Aevora-Browser/releases/download/v1.0.0-rc13/Aevora-1.0.0-rc13-x86_64.AppImage"><img src="docs/linux.svg" alt="Download Linux x86-64"></a>
<a href="https://github.com/rcoulter7695-arch/Aevora-Browser/releases/download/v1.0.0-rc13/Aevora-1.0.0-rc13-Android.apk"><img src="docs/android.svg" alt="Android RC13 separate test app"></a>
</p>
<p align="center"><a href="https://github.com/rcoulter7695-arch/Aevora-Browser/releases">All releases and checksums</a> · <a href="SECURITY.md">Security</a> · <a href="TESTING.md">Testing</a></p>

**Testing builds.** Windows Setup is unsigned. Check the SHA-256 digest against the file on the same release page. Google sign-in to Claude may still stall.

![Aevora desktop showing a local sample travel journal](docs/browser.png)

## What stays on your device?

Private sessions keep browsing data temporary. Bookmarks, settings, saved passwords and downloaded files can remain on your device. Private browsing does not hide your IP address.

## Make the toolbar yours

Pin everyday bookmarks, rearrange shortcuts and keep the rest in the bookmark manager. On desktop, Aevora handles magnet links and torrent files without a separate torrent client. Regular downloads show progress in the desktop toolbar. Torrent transfers open their own window.

<img src="docs/quick.png" width="540" alt="Aevora desktop Quick access editor with example bookmarks">

## RC14 development

RC14 adds an essential Google sign-in cookie exception on desktop, keeps Google Identity popups working after async sign-in steps, and enables UPnP, NAT-PMP, local peer discovery and IPv6 for torrents. Torrent rows now show upload speed, seeds, peers, share ratio and health. RC14 packages have not been built or tested yet.

## RC13 testing

Save selected sites in separate profiles. Use Android’s Google sign-in menu to continue in an external browser. YouTube filtering covers more player responses and skip controls. Some ads may still play.

## Upgrading from Aegis

Aegis is now Aevora. The new name appears on desktop and Android. Existing users keep their local profile and pairing identifiers.

## Browser features

- Filter additional YouTube ad placements and skip eligible video ads.
- Manage multiple tabs on Android.

- Get a notification when a stable version appears on GitHub. Turn off launch checks in desktop Settings or Android About → Updates.
- Filter additional third-party tracking requests while retaining site controls.
- Allow canvas reading on selected Google Docs, Sheets, Slides and Drive pages on desktop. Test results cover local examples.

[RC13 installation](INSTALL.md) · [Build from source](BUILD.md) · [Release signing](RELEASING.md) · [Contribute](CONTRIBUTING.md)

Created by Randall Coulter · © 2026 Randall Coulter
