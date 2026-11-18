#!/bin/sh
# Copies one Tauri build's installers and update files (+ .sig) into <out> under the release names
# KeyConnect_<version>_<arch>.<format> (release-deployment: "File names are set by the release step").
# Usage: collect-bundle.sh <bundle-dir> <arch: universal|x64|arm64> <version> <out>
set -eu
b=$1 arch=$2 v=$3 out=$4
mkdir -p "$out"
n=0
put() {  # <source> <format>
  cp "$1" "$out/KeyConnect_${v}_${arch}.$2"; n=$((n + 1))
  [ ! -f "$1.sig" ] || cp "$1.sig" "$out/KeyConnect_${v}_${arch}.$2.sig"
}
for f in "$b"/dmg/*.dmg; do [ -f "$f" ] && put "$f" dmg; done
for f in "$b"/macos/*.app.tar.gz; do [ -f "$f" ] && put "$f" app.tar.gz; done
for f in "$b"/msi/*.msi; do [ -f "$f" ] && put "$f" msi; done
for f in "$b"/appimage/*.AppImage; do [ -f "$f" ] && put "$f" AppImage; done
for f in "$b"/deb/*.deb; do [ -f "$f" ] && put "$f" deb; done
for f in "$b"/rpm/*.rpm; do [ -f "$f" ] && put "$f" rpm; done
[ "$n" -gt 0 ] || { echo "collect-bundle: nothing found under $b" >&2; exit 1; }
ls -l "$out"
