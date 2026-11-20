#!/usr/bin/env bash
# Copies one Tauri build's installers and update files (+ Tauri `.sig`) into <out> under the release names
# (release-deployment "Installers per platform": product-prefixed, versioned and arch-tagged, never a bare Setup.exe):
#   KeyConnect-<v>-<arch>.dmg, KeyConnect-<v>-<arch>.app.tar.gz (macOS update file)
#   KeyConnect-Setup-<v>-<arch>.exe (NSIS; also the Windows update file), KeyConnect-<v>-<arch>-portable.zip
#   KeyConnect-<v>-<arch>.AppImage (also the Linux update file), keyconnect_<v>_<amd64|arm64>.deb
# Usage: collect-bundle.sh <bundle-dir> <darwin|win32|linux> <x64|arm64> <version> <out> [<release exe> (win32)]
set -euo pipefail
b=$1 platform=$2 arch=$3 v=$4 out=$5 exe=${6:-}
mkdir -p "$out"
n=0
put() {  # <source> <release name>
  cp "$1" "$out/$2"
  n=$((n + 1))
  [ ! -f "$1.sig" ] || cp "$1.sig" "$out/$2.sig"
}
one() {  # exactly one file matches the glob
  local m=("$@")
  [ "${#m[@]}" -eq 1 ] && [ -f "${m[0]}" ] || { echo "collect-bundle: expected one file, got: ${m[*]}" >&2; exit 1; }
  echo "${m[0]}"
}
shopt -s nullglob
case $platform in
  darwin)
    put "$(one "$b"/dmg/*.dmg)" "KeyConnect-$v-$arch.dmg"
    for f in "$b"/macos/*.app.tar.gz; do put "$f" "KeyConnect-$v-$arch.app.tar.gz"; done
    ;;
  win32)
    put "$(one "$b"/nsis/*-setup.exe)" "KeyConnect-Setup-$v-$arch.exe"
    [ -n "$exe" ] || { echo "collect-bundle: win32 needs the release exe for the portable zip" >&2; exit 1; }
    tmp=$(mktemp -d)
    cp "$exe" "$tmp/KeyConnect.exe"
    (cd "$tmp" && 7z a -tzip -bso0 portable.zip KeyConnect.exe)
    cp "$tmp/portable.zip" "$out/KeyConnect-$v-$arch-portable.zip"
    n=$((n + 1))
    ;;
  linux)
    put "$(one "$b"/appimage/*.AppImage)" "KeyConnect-$v-$arch.AppImage"
    deb=$([ "$arch" = x64 ] && echo amd64 || echo arm64)
    put "$(one "$b"/deb/*.deb)" "keyconnect_${v}_$deb.deb"
    ;;
  *) echo "collect-bundle: unknown platform $platform" >&2; exit 1 ;;
esac
[ "$n" -gt 0 ] || { echo "collect-bundle: nothing found under $b" >&2; exit 1; }
ls -l "$out"
