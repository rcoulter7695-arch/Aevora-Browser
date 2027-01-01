# Aevora 1.0.0 RC16 — Linux freeze and acceptance record

Date: 2027-01-01
Branch: `rc16`
Status: Linux frozen for RC16; not published. RC15 remains the last public
prerelease and RC16 was not released as stable.

## Approved Linux artifact

- Release file: `/home/randallc/Documents/v130/Aevora-1.0.0-rc16-x86_64.AppImage`
- Approved SHA-256:
  `d2043f01c64df3a6e30c6f0b8d5a5d99b69b8ff1e4be2d1a9c4400c068681087`
- Preserved copy:
  `.rc16-linux-approved-20270101/Aevora-1.0.0-rc16-x86_64.AppImage`
  (byte-identical copy verified with `cmp` and `sha256sum`)
- Preserved rollback AppImage:
  `.rc16-rollback-203644/Aevora-1.0.0-rc16-x86_64.AppImage`
  (`170bde25c23c5f4820ea8e57c3311d7a4c839a20ddc8cb42d86c8d42e3e239c4`)
- The AppImage was not rebuilt, replaced or modified during Windows, Android
  or release preparation work. Final release preparation changed documentation
  only; the approved AppImage SHA-256 remains
  `d2043f01c64df3a6e30c6f0b8d5a5d99b69b8ff1e4be2d1a9c4400c068681087`.

## Acceptance results

- Owner-reported latest Linux manual acceptance: **all 13 tests passed**
  (2027-01-01).
- Owner-reported Android-to-Linux Wi-Fi sync passed on 2027-01-01 after a
  manual firewalld adjustment on this Linux host (see `LOCAL-SYNC.md`).
- Automated live VPN and failure-mode acceptance:
  `.rc16-live/acceptance/failure-modes-live-100729/result.json` recorded
  `passed: true`, **117 checks passed, 0 failures** (`SUMMARY passed=True
  checks=117 failures=0`). It covered protected starting and downloading with
  two torrents, default pause/reconnect with the kill switch, explicit
  consented continue-without-VPN migration and restore to the isolated worker,
  real unprotected download, automatic restore to protected mode, leak probes,
  and host cleanup.
- Full Python regression suite: 53 test scripts plus
  `sync_sources.py --check` passed, 0 failures (`.rc16-live/logs/full-suite-final.out`).
- Final Linux build and packaged offscreen self-test passed
  (`.rc16-live/logs/build-linux-final.out`), ending with the approved SHA-256
  above.
- Source synchronization check passed: `desktop/`, `win/` and
  `AppDir/usr/app/` copies match.

## Source checkpoint

- Local Git commit/tag: `rc16-linux-approved-20270101` (no push, no publish).
- The approved Linux AppImage was not changed or rebuilt after this freeze.
  Later shared-source edits are platform-conditional Windows VPN wording and
  failure-mode guards, the Android tab-test extraction fix, and release
  metadata/docs; the Linux runtime path was not changed.

## Limits preserved from the Linux test report

- Native Windows runtime, Android device tests and physical printer/CUPS
  tests were not part of the Linux acceptance. Final owner-reported manual
  acceptance on Windows (14/14, automatic VPN protection disabled) and Android
  (11/11) was recorded later on 2027-01-01 in `WINDOWS-RC16.md` and
  `ANDROID.md`.
- Real signed-in remote YouTube ad inventory and an actual Linux reboot were
  not part of the Linux acceptance; fixture, packaged and restart checks are
  recorded in `RC16-TEST-REPORT.md`.
