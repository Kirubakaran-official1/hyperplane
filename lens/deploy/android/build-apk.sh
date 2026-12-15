#!/usr/bin/env bash
# The Lens Android app (owner 2026-12-15: "the exact separate app like Hyperplane's") — Lens's copy of Hyperplane's
# deploy/android/build-apk.sh. Builds on this computer with Docker, from the hyperplane folder:
#     bash lens/deploy/android/build-apk.sh
# The APK only opens https://lens.quantfriday.in/ full screen — every screen and all data come live from Lens, so it needs rebuilding only
# for a new name, icon, the notification receiver or version (raise appVersionCode and appVersion in twa-manifest.json first).
# Needs secrets/android/lens-google-services.json (Firebase → the existing project → the Android app in.quantfriday.lens). Makes Lens's own
# signing key on the first build (secrets/android/lens.keystore + lens-keystore.pass — BACK THEM UP).
# Output: lens/frontend/public/download/lens.apk + lens/frontend/public/.well-known/assetlinks.json → commit both, push, deploy.
set -euo pipefail
cd "$(dirname "$0")/../../.."
ROOT="$(pwd)"
KEYS="$ROOT/secrets/android"
WORK="$ROOT/lens/deploy/android/build"
SRC="$ROOT/lens/deploy/android"
PKG="$(python -c "import json; print(json.load(open('lens/deploy/android/twa-manifest.json'))['packageId'])" 2>/dev/null || echo in.quantfriday.lens)"
# Git Bash on Windows: hand Docker real Windows paths, not /d/... ones
if command -v cygpath >/dev/null 2>&1; then H() { cygpath -w "$1"; }; export MSYS_NO_PATHCONV=1; else H() { echo "$1"; }; fi

echo "▶ Preparing the build image (the first time downloads the Android tools, ~1 GB)..."
docker build -q -t lens-apk-builder "$(H "$SRC")" > /dev/null

mkdir -p "$KEYS" "$WORK"
if [ ! -f "$KEYS/lens.keystore" ]; then
  echo "▶ First build: making the app's signing key..."
  docker run --rm -v "$(H "$KEYS"):/keys" lens-apk-builder sh -c \
    'tr -dc A-Za-z0-9 < /dev/urandom | head -c 32 > /keys/lens-keystore.pass &&
     keytool -genkeypair -keystore /keys/lens.keystore -storetype PKCS12 -alias lens -keyalg RSA -keysize 2048 -validity 10000 \
       -storepass "$(cat /keys/lens-keystore.pass)" -keypass "$(cat /keys/lens-keystore.pass)" -dname "CN=Hyperplane LENS, O=QuantFriday, C=IN" 2>/dev/null'
  echo ""
  echo "  !! BACK UP these two files somewhere safe (a USB drive / your Google Drive):"
  echo "       secrets/android/lens.keystore"
  echo "       secrets/android/lens-keystore.pass"
  echo "     Without them this app can never be updated in place — customers would have to uninstall and install again."
  echo ""
fi

# the app's own notifications need the Firebase file of the Android app in.quantfriday.lens (Firebase → Project settings → Your apps)
[ -f "$KEYS/lens-google-services.json" ] || { echo "✗ secrets/android/lens-google-services.json is missing — download it from the Firebase console first"; exit 1; }

echo "▶ Building the app (a few minutes the first time)..."
cp lens/deploy/android/twa-manifest.json "$WORK/twa-manifest.json"
# The icons are read over the web. ICON_HOST=http://host.docker.internal takes them from this laptop's own stack (a new icon not deployed yet)
if [ -n "${ICON_HOST:-}" ]; then sed -i "s#https://lens.quantfriday.in/icons/#$ICON_HOST/icons/#g" "$WORK/twa-manifest.json"; fi
docker run --rm -v "$(H "$WORK"):/work" -v "$(H "$SRC"):/src:ro" -v "$(H "$KEYS"):/keys" -v hyperplane-apk-gradle:/root/.gradle lens-apk-builder sh -c '
  set -e
  export BUBBLEWRAP_KEYSTORE_PASSWORD="$(cat /keys/lens-keystore.pass)" BUBBLEWRAP_KEY_PASSWORD="$(cat /keys/lens-keystore.pass)"
  bubblewrap update --skipVersionUpgrade --manifest=/work/twa-manifest.json --directory=/work > /tmp/update.log 2>&1 || { cat /tmp/update.log; exit 1; }
  # Gradle downloads itself with Java, which gives up when one of GitHub'"'"'s download addresses is unreachable (seen on Indian ISPs);
  # curl tries the next address — so curl fetches it once (kept in the cache volume) and the build uses that copy
  P=/work/gradle/wrapper/gradle-wrapper.properties
  U="$(sed -n "s/^distributionUrl=//p" $P | tr -d "\\\\")"
  F="/root/.gradle/dl/$(basename "$U")"
  [ -s "$F" ] || { mkdir -p /root/.gradle/dl && curl -fsSL --retry 3 -o "$F.part" "$U" && mv "$F.part" "$F"; }
  sed -i "s|^distributionUrl=.*|distributionUrl=file\\\\://$F|" $P
  node /src/patch-app.js > /tmp/patch.log; cat /tmp/patch.log; ! grep -q MISSING /tmp/patch.log || { echo "a part of the app is missing"; exit 1; }
  bubblewrap build --skipPwaValidation --manifest=/work/twa-manifest.json --directory=/work > /tmp/build.log 2>&1 || { grep -E "error:|ERROR:|What went wrong" -A4 /tmp/build.log | head -40; tail -8 /tmp/build.log; exit 1; }
  keytool -list -v -keystore /keys/lens.keystore -storepass "$BUBBLEWRAP_KEYSTORE_PASSWORD" -alias lens 2>/dev/null \
    | sed -n "s/^[[:space:]]*SHA256: //p" > /work/fingerprint.txt'

FP="$(tr -d '\r\n ' < "$WORK/fingerprint.txt")"
[ -n "$FP" ] || { echo "✗ could not read the signing key's fingerprint"; exit 1; }
mkdir -p lens/frontend/public/download lens/frontend/public/.well-known
cp "$WORK/app-release-signed.apk" lens/frontend/public/download/lens.apk
cat > lens/frontend/public/.well-known/assetlinks.json <<EOF
[{
  "relation": ["delegate_permission/common.handle_all_urls"],
  "target": { "namespace": "android_app", "package_name": "$PKG", "sha256_cert_fingerprints": ["$FP"] }
}]
EOF
echo "✓ App built: lens/frontend/public/download/lens.apk ($(du -k lens/frontend/public/download/lens.apk | cut -f1) KB)"
echo "✓ Site link written: lens/frontend/public/.well-known/assetlinks.json"
echo "  Next: commit both files, push, then deploy on the server (bash deploy/deploy.sh)."
echo "  New version code? Raise APP_LATEST in lens/frontend/src/phone.jsx too, so older apps are asked to update."
