#!/usr/bin/env bash
# L2 updater tests (12.35, 12.73): real bundles of this app at 0.9.0 and 0.9.1, signed with a throwaway updater
# key, plain-http updates allowed (test stack only; release builds keep https).
# Usage: update-bundles.sh <out-dir> <tauri --bundles list>   e.g. `app` (macOS), `appimage,deb` (Linux), `nsis` (Windows)
# Output: <out>/key, <out>/key.pub, <out>/<version>/<bundle files> (.app, .app.tar.gz(.sig), .AppImage(.sig), .deb, -setup.exe(.sig)).
# CARGO_TARGET_DIR defaults to <out>/target so the local `npm run tauri -- build` output stays untouched.
set -eu
mkdir -p "$1"
out=$(cd "$1" && pwd)
bundles=$2
client=$(cd "$(dirname "$0")/.." && pwd)
export CARGO_TARGET_DIR=${CARGO_TARGET_DIR:-$out/target}
if command -v tauri >/dev/null; then tauri=(tauri); else tauri=(npx --prefix "$client" tauri); fi
[ -f "$out/key" ] || "${tauri[@]}" signer generate --ci -p "" -w "$out/key" -f >/dev/null
export TAURI_SIGNING_PRIVATE_KEY="$(cat "$out/key")" TAURI_SIGNING_PRIVATE_KEY_PASSWORD=""
pub=$(cat "$out/key.pub")
for v in 0.9.0 0.9.1; do
  cfg="{\"version\":\"$v\",\"bundle\":{\"createUpdaterArtifacts\":true},\"plugins\":{\"updater\":{\"pubkey\":\"$pub\",\"dangerousInsecureTransportProtocol\":true}}}"
  rm -rf "$CARGO_TARGET_DIR/release/bundle"
  (cd "$client" && "${tauri[@]}" build --bundles "$bundles" --config "$cfg")
  rm -rf "${out:?}/$v" && mkdir -p "$out/$v"
  find "$CARGO_TARGET_DIR/release/bundle" -mindepth 2 -maxdepth 2 \
    \( -name '*.app' -o -name '*.tar.gz' -o -name '*.sig' -o -name '*.AppImage' -o -name '*.deb' -o -name '*-setup.exe' \) \
    -exec cp -R {} "$out/$v/" \;
done
ls -la "$out"/0.9.*
