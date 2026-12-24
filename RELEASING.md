# Local release signing and GitHub publishing

RC10 ships with the repository name alone. It checks GitHub for stable releases on launch at most daily and offers a link. No package is fetched automatically. To turn on signed downloads, configure the key below and distribute a new trusted build. Keep the Android app signing key separate. For a notification-only stable build, change the desktop version comparison to strict greater-than and skip v1.0.0 on Android to avoid notifying users about their installed version.

RC10 ships with empty channel.txt files. It makes no release checks and needs one manual upgrade to a trusted channel-enabled build. Anyone with write access to the signing key can authorize an update. Keep it offline and separate from the Android keystore and Windows certificate.

## Create a key on your own machine

From the extracted source root, with Python 3.12 and OpenSSL installed, run the following once. Choose a unique passphrase at the prompt. Replace rcoulter7695-arch/Aevora-Browser with your repository. Stop if the key already exists.

~~~sh
umask 077
mkdir -p "$HOME/.aegis-signing"
KEY="$HOME/.aegis-signing/release.pem"
test ! -e "$KEY" && openssl genpkey -algorithm RSA -aes-256-cbc -pkeyopt rsa_keygen_bits:3072 -out "$KEY"
openssl pkey -in "$KEY" -pubout -outform DER | openssl dgst -sha256
python3 publish.py configure rcoulter7695-arch/Aevora-Browser "$KEY"
~~~

Back up the encrypted key and passphrase separately. Record the public fingerprint independently. Only public channel.txt files go into Git. Review all four copies. Never upload the key, password, .keypass or Android keystore. The owner should verify independent access to the existing Android signing key before committing to upgrades.

## Prepare stable 1.0.0 after testing

1. Set desktop BUILD and Android Release.BUILD to 34 and Android versionCode to 34. Update About screens, tests, manifest, installer metadata and output names to 1.0.0. Increase the integer on every release. Keep the same Android package ID and signing identity. Rebuild using BUILD.md.
2. Finish any Windows code signing and Android signing before hashing. Place the final Aevora-1.0.0-x86_64.AppImage, Aevora-1.0.0-Windows-x64.exe and Aevora-1.0.0-Android.apk in dist. Recheck all three binaries on devices. Run

~~~sh
python3 publish.py sign "$KEY" dist 1.0.0 34
(cd dist && sha256sum Aevora-* aegis.feed > SHA256SUMS.txt)
~~~

3. Create a draft GitHub release with tag v1.0.0. Attach the three binaries, aegis.feed, checksums, corresponding source archive and required notices. Use CHANGELOG.md for notes. Verify assets, then publish as latest stable only after all gates pass. Keep RC releases marked pre-release. Do not publish test keys.
4. Check retrieval from an older channel-enabled test build. Test redirect handling, failed downloads, low storage, stale metadata and installer cancellation. Refresh and replace aegis.feed before its 30-day expiration using the same unmodified binaries and key. Re-sign if any bytes change. Do not reuse a version for different binaries. Key loss or compromise requires a new trust anchor delivered manually.

## Signed client behavior

Configured clients check on launch at most daily, or manually under desktop Settings and Android About → Updates. This contacts GitHub even in a private session when enabled. Disable automatic downloads there. The feed uses an RSA PKCS#1 v1.5 SHA-256 signature over the exact second line including its newline. It contains a schema identifier, integer build, version, expiration in Unix seconds and three SHA-256 hashes in Linux, Windows, Android order.

Clients check signatures, date bounds, build floor and package digest. Desktop stages in Downloads/Aevora Updates. Android offers to save the verified APK. Installation always requires user action. A verified download does not protect against later local changes. This protocol has no automatic key rotation or independent timestamp service. Review the design before production use.
