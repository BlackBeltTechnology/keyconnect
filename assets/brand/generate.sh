#!/usr/bin/env bash
# Writes every KeyConnect icon target from the SVG masters in this directory. Reproducible; run from anywhere.
# Needs: node, the Tauri CLI (`npm ci --prefix client`; `tauri icon` rasterises the SVGs with resvg and writes the
# .ico/.icns), and for the preview only the Playwright Chromium of tests/e2e (`npm ci --prefix tests/e2e`).
# No ImageMagick or rsvg-convert. Usage: assets/brand/generate.sh [preview.png]   (default /tmp/kc-icon-preview.png)
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
preview=${1:-/tmp/kc-icon-preview.png}
tauri="$root/client/node_modules/.bin/tauri"
[ -x "$tauri" ] || { echo "Tauri CLI missing: npm ci --prefix client" >&2; exit 1; }
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# png <svg> <name prefix> <size>...: <prefix>-<size>.png in $tmp
png() {
  local svg=$1 prefix=$2; shift 2
  local args=() s
  for s in "$@"; do args+=(-p "$s"); done
  "$tauri" icon "$here/$svg" -o "$tmp/$prefix" "${args[@]}" >"$tmp/log" 2>&1 || { cat "$tmp/log" >&2; exit 1; }
  for s in "$@"; do mv "$tmp/$prefix/${s}x${s}.png" "$tmp/$prefix-$s.png"; done
}
png keyconnect-icon.svg icon 16 24 32 48 128 192 512
png keyconnect-icon-dark.svg dark 128
png keyconnect-icon-maskable.svg maskable 180 192 512
png keyconnect-icon-mono.svg mono 16 32
node "$here/ico.mjs" "$tmp/favicon.ico" "$tmp/icon-16.png" "$tmp/icon-32.png" "$tmp/icon-48.png"

# Web client (served at / by keyconnect-api; Keycloak pages and the download page share the origin)
web="$root/server/web/public"
mkdir -p "$web/icons"
cp "$here/keyconnect-icon.svg" "$web/favicon.svg"
cp "$tmp/favicon.ico" "$web/favicon.ico"
cp "$tmp/maskable-180.png" "$web/apple-touch-icon.png"  # iOS rounds the corners itself: full-bleed art
cp "$tmp/icon-192.png" "$web/icons/icon-192.png"
cp "$tmp/icon-512.png" "$web/icons/icon-512.png"
cp "$tmp/maskable-192.png" "$web/icons/maskable-192.png"
cp "$tmp/maskable-512.png" "$web/icons/maskable-512.png"

# Keycloak login theme
mkdir -p "$root/ops/keycloak/theme/keyconnect/login/resources/img"
cp "$tmp/favicon.ico" "$root/ops/keycloak/theme/keyconnect/login/resources/img/favicon.ico"

# LiteLLM admin site (UI_LOGO_PATH, UI_LOGO_PATH_DARK, LITELLM_FAVICON_URL)
cp "$tmp/favicon.ico" "$root/ops/brand/favicon.ico"
cp "$tmp/icon-128.png" "$root/ops/brand/logo-light.png"
cp "$tmp/dark-128.png" "$root/ops/brand/logo-dark.png"

# Desktop app: the full `tauri icon` set, keeping only the file names the app already uses
icons="$root/client/src-tauri/icons"
"$tauri" icon "$here/keyconnect-icon.svg" -o "$tmp/app" >"$tmp/log" 2>&1 || { cat "$tmp/log" >&2; exit 1; }
for f in "$tmp"/app/*.png "$tmp"/app/icon.ico "$tmp"/app/icon.icns; do
  [ -e "$icons/$(basename "$f")" ] && cp "$f" "$icons/"
done
cp "$tmp/icon-16.png" "$icons/tray-16.png"
cp "$tmp/icon-24.png" "$icons/tray-24.png"
cp "$tmp/icon-32.png" "$icons/tray-32.png"
cp "$tmp/mono-16.png" "$icons/tray-template.png"     # macOS template image: black + alpha, the menu bar tints it
cp "$tmp/mono-32.png" "$icons/tray-template@2x.png"

if [ -d "$root/tests/e2e/node_modules/@playwright/test" ]; then
  node "$here/preview.mjs" "$tmp" "$preview"
else
  echo "preview skipped: npm ci --prefix tests/e2e" >&2
fi
