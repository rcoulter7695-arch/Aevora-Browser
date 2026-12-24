set -e
mkdir -p classes130 dex130 ../v130
export PATH="$PWD/android-15:$PATH"
java com.sun.tools.javac.Main -source 8 -target 8 -bootclasspath android-35/android.jar:android-15/core-lambda-stubs.jar -d classes130 Trusted.java BrowserUI.java Tracker.java Quick.java Release.java Main.java AiSites.java PasswordData.java Passwords.java VideoLink.java Shelf.java Bookmarks.java Vault.java Local.java Scan.java -cp zxing.jar
d8 --min-api 28 --lib android-35/android.jar --output dex130 classes130/org/aegis/preview/*.class zxing.jar
aapt2 compile --dir res -o icons.zip
aapt2 link icons.zip -o raw.apk -I android-35/android.jar --manifest AndroidManifest.xml -A assets
zip -qj raw.apk dex130/classes.dex
zipalign -f 4 raw.apk aligned.apk
key="${AEVORA_KEY:-$HOME/.local/share/aevora-signing/android-release.p12}"
if [ -n "${AEVORA_KEY_PASS:-}" ]; then
  apksigner sign --ks "$key" --ks-pass env:AEVORA_KEY_PASS --out ../v130/Aevora-1.0.0-rc15-Android.apk aligned.apk
else
  apksigner sign --ks "$key" --out ../v130/Aevora-1.0.0-rc15-Android.apk aligned.apk
fi
apksigner verify --verbose ../v130/Aevora-1.0.0-rc15-Android.apk
aapt dump badging ../v130/Aevora-1.0.0-rc15-Android.apk | head -10
