#!/usr/bin/env bash
# L2 updater tests (12.35, 12.73): Linux AppImage/.deb/.rpm bundles at 0.9.0 and 0.9.1, built in the spike 2.15
# image (`docker build -t kc-tauri-spike-linux tests/spikes/tauri/linux`). Output: <out>/{key,key.pub,0.9.0,0.9.1}.
# Usage: client/scripts/linux-update-bundles.sh [out-dir]   (default /tmp/kc-desktop-update/linux)
set -eu
root=$(cd "$(dirname "$0")/../.." && pwd)
out=${1:-/tmp/kc-desktop-update/linux}
mkdir -p "$out"
exec docker run --rm --name kc-desktop-linux-build -e CARGO_BUILD_JOBS=4 -e APPIMAGE_EXTRACT_AND_RUN=1 \
  -e KC_OPENAPI_JSON=/src/server/api/openapi.json -e CARGO_TARGET_DIR=/target \
  -v "$root":/src:ro -v kc-desktop-linux-target:/target -v kc-desktop-cargo-registry:/usr/local/cargo/registry \
  -v "$(cd "$out" && pwd)":/out kc-tauri-spike-linux bash -c \
  'mkdir -p /work && tar -C /src -c --exclude=node_modules --exclude=target --exclude=test-results client \
     | tar -C /work -x && /work/client/scripts/update-bundles.sh /out appimage,deb,rpm'
