#!/usr/bin/env bash
# `keyconnect://` for the AppImage (desktop-client "Links reach the AppImage"), in a clean HOME: a start registers the
# file, `xdg-open` reaches the running app (still one process), again after the file moved, and starts a closed app.
# The link only asks "Switch to…?", so no server is contacted. Needs a D-Bus session, a display, xdg-utils,
# desktop-file-utils and gio; without FUSE set APPIMAGE_EXTRACT_AND_RUN=1 and NO_CLEANUP=1.
# Without xdg tools pass `no-tools`: the app says links are not registered and keeps running.
# Usage: dbus-run-session -- xvfb-run -a client/scripts/appimage-links.sh <AppImage> [no-tools]
set -euo pipefail
src="${1:?usage: appimage-links.sh <AppImage> [no-tools]}"
export HOME
HOME=$(mktemp -d)
export XDG_CURRENT_DESKTOP=GNOME # xdg-open hands over to `gio open`, as on Ubuntu
unset XDG_DATA_HOME XDG_CONFIG_HOME
link='keyconnect://open?server=https://kc.example.com'
got='keyconnect:// link for kc.example.com'
log=$HOME/app.log
entry=$HOME/.local/share/applications/keyconnect-desktop-handler.desktop

fail() {
  echo "::error::AppImage links: $1"
  cat "$log" "$entry" 2>/dev/null || true
  exit 1
}
wait_for() { # <what> <command...>
  local what=$1
  shift
  for _ in $(seq 90); do
    "$@" >/dev/null 2>&1 && return 0
    sleep 1
  done
  fail "$what"
}
running() { grep -lx keyconnect-desk /proc/[0-9]*/comm 2>/dev/null | wc -l; }
stop() {
  local p
  for p in $(grep -lx keyconnect-desk /proc/[0-9]*/comm 2>/dev/null); do
    p=${p#/proc/}
    kill "${p%/comm}" 2>/dev/null || true
  done
  for _ in $(seq 30); do
    [ "$(running)" = 0 ] && return 0
    sleep 1
  done
  fail "the app did not stop"
}
trap 'stop >/dev/null 2>&1 || true' EXIT
# The entry quotes the path only when it needs it (here: the space after the move).
registered() {
  local exec=$app
  case $app in *' '*) exec="\"$app\"" ;; esac
  [ "$(xdg-mime query default x-scheme-handler/keyconnect)" = "$(basename "$entry")" ] && grep -qxF "Exec=$exec %u" "$entry"
}

mkdir -p "$HOME/Apps" "$HOME/My Apps"
app="$HOME/Apps/KeyConnect.AppImage"
cp "$src" "$app" && chmod +x "$app"

"$app" >"$log" 2>&1 &
if [ "${2:-}" = no-tools ]; then
  wait_for "no message without xdg tools" grep -q "links are not registered" "$log"
  sleep 3
  [ "$(running)" = 1 ] || fail "the app did not survive missing xdg tools"
  echo "AppImage without xdg tools: the app runs, links not registered"
  exit 0
fi

wait_for "keyconnect:// is not registered to $app" registered
grep -qx 'Name=KeyConnect' "$entry" || fail "the entry has no name"
wait_for "the entry has no icon" grep -q '^Icon=/' "$entry"
[ -s "$(sed -n 's/^Icon=//p' "$entry")" ] || fail "the icon file is missing"

reaches_running() {
  xdg-open "$link" >"$HOME/open.log" 2>&1 &
  wait_for "xdg-open did not reach the running app" grep -qF "$got" "$log"
  sleep 5
  [ "$(running)" = 1 ] || fail "$(running) app processes, expected one"
}
reaches_running
echo "AppImage: xdg-open reaches the running app"


# Without a desktop environment xdg-open reads the entry itself (only for a path without a space).
stop
"$app" >"$log" 2>&1 &
wait_for "the app did not start again" grep -q . "$log"
sleep 5
XDG_CURRENT_DESKTOP=X-Generic reaches_running
echo "AppImage: generic xdg-open reaches the running app"

stop
moved="$HOME/My Apps/KeyConnect.AppImage"
mv "$app" "$moved"
app=$moved
"$app" >"$log" 2>&1 &
wait_for "not registered again after the file moved" registered
grep -q '^Icon=/' "$entry" || fail "the icon got lost"
reaches_running
echo "AppImage: registered again after the move"

stop
xdg-open "$link" >"$log" 2>&1 &
wait_for "xdg-open did not start the app with the link" grep -qF "$got" "$log"
echo "AppImage: xdg-open starts a closed app with the link"
