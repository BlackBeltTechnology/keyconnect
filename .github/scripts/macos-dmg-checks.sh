#!/usr/bin/env bash
# macOS release checks on the built DMG (release-deployment "Installers per platform"): the .app inside passes
# `codesign --verify --deep --strict` (Developer ID when signed, ad-hoc otherwise), declares MIN_MACOS as its minimum
# macOS (Info.plist LSMinimumSystemVersion) with the main binary's Mach-O minos no higher, and launches from the DMG
# (`--smoke`). With NOTARIZED=1 `spctl --assess` must accept it too.
# Usage: macos-dmg-checks.sh <dmg>
set -euo pipefail
dmg=${1:?usage: macos-dmg-checks.sh <dmg>}
min=${MIN_MACOS:-11.0}
le() { [ "$(printf '%s\n%s\n' "$1" "$2" | sort -V | head -n1)" = "$1" ]; }  # $1 <= $2
mnt=$(mktemp -d)
hdiutil attach -nobrowse -readonly -mountpoint "$mnt" "$dmg" >/dev/null
trap 'hdiutil detach "$mnt" -quiet || true' EXIT
app=$(find "$mnt" -maxdepth 1 -name '*.app' -type d | head -n1)
[ -n "$app" ] || { echo "::error::no .app inside $dmg"; exit 1; }
codesign --verify --deep --strict --verbose=2 "$app"
codesign -dv "$app" 2>&1 | grep -E '^(Identifier|Authority|Signature)=' || true
if [ "${NOTARIZED:-0}" = 1 ]; then spctl --assess --type execute --verbose "$app"; fi
plist_min=$(plutil -extract LSMinimumSystemVersion raw "$app/Contents/Info.plist")
bin="$app/Contents/MacOS/$(plutil -extract CFBundleExecutable raw "$app/Contents/Info.plist")"
# LC_BUILD_VERSION carries `minos`; older x86_64 links carry LC_VERSION_MIN_MACOSX with `version` instead.
minos=$(otool -l "$bin" | awk '/cmd LC_BUILD_VERSION/ { b = 1 } /cmd LC_VERSION_MIN_MACOSX/ { m = 1 }
  b && $1 == "minos" { print $2; b = 0 } m && $1 == "version" { print $2; m = 0 }' | sort -V | tail -n1)
echo "LSMinimumSystemVersion=$plist_min minos=$minos floor=$min"
[ "$plist_min" = "$min" ] || { echo "::error::LSMinimumSystemVersion $plist_min, expected $min"; exit 1; }
[ -n "$minos" ] && le "$minos" "$min" || { echo "::error::binary minos '$minos' is above the $min floor"; exit 1; }
"$(dirname "$0")/../../client/scripts/startup-smoke.sh" "$bin"
