# Aevora Browser • Local sync
Created by Randall Coulter • © 2026 Randall Coulter

## Pair your devices

1. Choose one primary computer and connect both devices to the same trusted home network. Back up important bookmarks before trying this preview. Use a single Aevora window on the host. Sign out of server sync first if connected.
2. On Linux or Windows choose Settings → Local sync → Pair devices (one button). Select the computer’s private network address and choose Create sync group. Pick Wi-Fi or Ethernet, avoiding VPN and virtual adapter addresses. Leave Aevora running.
3. On Android tap ☰ → Local sync → Scan QR. Allow camera access for this scan. Point at the QR code on the computer, confirm the address and choose Join and sync. The scanner processes frames locally. The manual option is to paste the full AEGIS1 code into the field and tap Use code. Another desktop can use Join sync group with this same code.
4. Save a test bookmark and check it on the other device. Keep the phone app in the foreground. Checks occur about every 30 seconds. Close other dialogs on the host during sync. On the joined device use Sync now to retry.
5. Stop group on the host ends the connection. Leave group on joined devices removes their stored pairing details. Neither deletes ordinary bookmarks. A new group has a different key.

## What happens to your information

No account, cloud service, HTTPS configuration or internet connection is required for this mode. The desktop runs a small local listener on the selected private IPv4 address, TCP 46318. It resumes when you restart Aevora. Only use this feature on a trusted network. Do not expose this port to the internet. The QR code and text contain the same secret. Anyone who has that code and network access can read and change the group’s data. Never share a screenshot of the code. Stop and recreate the group if the key leaks.

The code lets another device reconnect while the host is available. It cannot restore lost bookmarks by itself. Desktop pairing secrets are stored in the current user's local settings. Android wraps the code using Android Keystore. Browser bookmarks and settings remain readable in the local browser profile. Sync messages use AES-GCM with separate request and response keys derived from the group key and fresh random challenges. This preview has not had an independent security audit.

First sync combines bookmarks, keeping the host’s titles and common settings when both devices have the same entry. Subsequent edits and deletions propagate. If two devices change the same value, the last changed version submitted to the host wins. An old profile joining as new can restore previously deleted links. Sync covers bookmarks, homepage, startup, zoom/text size, blocking, JavaScript and image settings. New-tab preferences synchronize between desktops. Passwords, cookies, history, import locations, OS defaults and bookmark bar visibility stay local.

## Troubleshooting

Both devices need direct access to one another. Guest Wi-Fi isolation, a VPN, different subnets or firewall rules can interrupt sync. Supported host addresses start with 10., 192.168. or 172.16 through 172.31. If the desktop address changes restart Aevora, reopen Local sync, update the address if offered, and leave and rejoin on clients using the refreshed code. Avoid running two hosts with the same profile. Keep the desktop awake.

On a Linux host with firewalld, the host firewall must allow the desktop listener on TCP 46318 on the trusted network. Android-to-Linux Wi-Fi sync passed on 2027-01-01 after a manual firewalld adjustment. Automatic local sync firewall configuration is a future roadmap item.

## Source additions

Use the 0.5.0 build environment with Segno 1.6.6 added to the desktop runtime. The Android build adds ZXing Core 3.5.3 in zxing.jar (Apache 2.0) and the Scan and Local classes. The example signing key is excluded. For interop testing, compile Vault.java, Local.java and LocalInterop.java to javacheck with json.jar and zxing.jar on the classpath. Run local_test.py with desktop dependencies. The test uses a temporary pairing code and loopback only. The desktop pair_test.py test likewise allows loopback only in the test process when no private interface is exposed.
