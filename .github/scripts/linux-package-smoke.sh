#!/usr/bin/env bash
# Linux package smoke on the glibc floor (release-deployment "Installers per platform"): in a clean ubuntu:22.04
# container (glibc 2.35, runtime libraries only, no -dev packages) the AppImage, extracted because a container has
# no FUSE, resolves every shared object on a GTK 3 desktop baseline and passes the startup smoke under xvfb; then the .deb installs with apt
# and its binary passes the same smoke. Each, downloaded under the website's name (`…@kc.example.com.<ext>`), finds
# that server on first start, and none under the plain release name. keyconnect:// opens the .deb's binary; the AppImage
# registers itself (client/scripts/appimage-links.sh), not next to an installed .deb.
# Runs on the native runner of each arch.
# Usage: linux-package-smoke.sh <dir with KeyConnect-*.AppImage and keyconnect_*.deb>
set -euo pipefail
dir=$(cd "${1:?usage: linux-package-smoke.sh <dir>}" && pwd)
here=$(cd "$(dirname "$0")/../../client/scripts" && pwd)
docker run --rm -v "$dir:/art:ro" -v "$here:/scripts:ro" ubuntu:22.04 bash -euo pipefail -c '
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq
  # A desktop baseline the AppImage expects from the host (linuxdeploy excludelist): GTK 3 runtime (fontconfig,
  # harfbuzz, fribidi, wayland, ...), GBM, EGL, GL, GLES (WebKit dlopens libGLESv2); WebKitGTK comes from the AppImage.
  apt-get install -y -qq --no-install-recommends xvfb xauth ca-certificates file libgtk-3-0 libgbm1 libegl1 libgl1 libgles2 >/dev/null
  ldd --version > /tmp/ldd-version.txt 2>&1; head -n1 /tmp/ldd-version.txt
  cd /tmp
  cp /art/KeyConnect-*.AppImage app.AppImage && chmod +x app.AppImage
  ./app.AppImage --appimage-extract >/dev/null
  bin=$(find squashfs-root/usr/bin -maxdepth 1 -type f -perm -u+x | head -n1)
  test -n "$bin"
  if ldd "$bin" | grep "not found"; then echo "::error::AppImage needs libraries absent on Ubuntu 22.04"; exit 1; fi
  echo "AppImage: all shared objects resolve on glibc 2.35"
  /scripts/startup-smoke.sh squashfs-root/AppRun
  # download <artifact> <suffix>: a fresh HOME with the artifact in Downloads, as a browser leaves it.
  download() {
    home=$(mktemp -d)
    mkdir "$home/Downloads"
    file=$(basename "$1")
    file="$home/Downloads/${file%.*}$2.${file##*.}"
    cp "$1" "$file"
    chmod 755 "$home" "$home/Downloads" "$file"  # apt reads the .deb as its own user
  }
  for case in "@kc.example.com kc.example.com" " none"; do
    download /art/KeyConnect-*.AppImage "${case% *}"
    # Without FUSE the AppImage unpacks itself; its runtime still sets $APPIMAGE to the downloaded file.
    HOME=$home APPIMAGE_EXTRACT_AND_RUN=1 /scripts/installer-suggests.sh "$file" "${case##* }"
  done
  # keyconnect:// for the AppImage, first on a system without the xdg tools.
  apt-get install -y -qq --no-install-recommends dbus >/dev/null
  links() { APPIMAGE_EXTRACT_AND_RUN=1 NO_CLEANUP=1 dbus-run-session -- xvfb-run -a /scripts/appimage-links.sh /art/KeyConnect-*.AppImage "$@"; }
  links no-tools
  # What a desktop uses to resolve a link scheme; installed before the .deb so its triggers run.
  apt-get install -y -qq --no-install-recommends desktop-file-utils xdg-utils libglib2.0-bin >/dev/null
  links
  download /art/keyconnect_*.deb @kc.example.com
  apt-get install -y -qq --no-install-recommends "$file" >/dev/null
  HOME_NAMED=$home
  pkg=$(dpkg-deb -f /art/keyconnect_*.deb Package)  # Tauri names the package after productName, not the file
  deb_bin=$(dpkg -L "$pkg" | grep -E "^/usr/bin/" | head -n1)
  test -n "$deb_bin"
  /scripts/startup-smoke.sh "$deb_bin"
  echo "deb: installed as $deb_bin, startup smoke passed"
  HOME=$HOME_NAMED /scripts/installer-suggests.sh "$deb_bin" kc.example.com
  download /art/keyconnect_*.deb ""
  HOME=$home /scripts/installer-suggests.sh "$deb_bin" none
  handler=$(xdg-mime query default x-scheme-handler/keyconnect)
  desktop=$(dpkg -L "$pkg" | grep "\.desktop$")
  if [ "$handler" != "$(basename "$desktop")" ] || ! grep -qx "Exec=$(basename "$deb_bin") %u" "$desktop"; then
    cat "$desktop"; echo "::error::keyconnect:// is handled by \"$handler\", not by the installed app"; exit 1
  fi
  echo "keyconnect:// -> $handler -> $deb_bin"
  # With the .deb installed, a running AppImage leaves the scheme to it.
  download /art/KeyConnect-*.AppImage ""
  HOME=$home APPIMAGE_EXTRACT_AND_RUN=1 timeout 20 xvfb-run -a "$file" > /tmp/beside-deb.log 2>&1 || true  # long enough to register
  grep -q "^server address from" /tmp/beside-deb.log || { cat /tmp/beside-deb.log; echo "::error::the AppImage did not start"; exit 1; }
  if [ -e "$home/.local/share/applications/keyconnect-desktop-handler.desktop" ]; then
    echo "::error::the AppImage registered keyconnect:// next to the installed .deb"; exit 1
  fi
  echo "AppImage next to the .deb: registers nothing"
'
