#!/usr/bin/env bash
# fix-linux-desktop-issues 1.2: the real Linux `Keychain` against gnome-keyring (issue #3). Run from client/src-tauri on
# Linux with dbus-x11, gnome-keyring and libsecret-tools installed (e.g. an Ubuntu 24.04 container). Starts a private
# D-Bus session and keyring, then runs `linux_keychain_live` three times, each from a tokio worker: keyring unlocked
# (store, read, delete), locked (refused at once), and stalled (daemon frozen: ends after KEYCHAIN_TIMEOUT, 60 s).
# Extra arguments go to cargo (e.g. -j 3).
set -euo pipefail
eval "$(dbus-launch --sh-syntax)"
keyring=""
cleanup() {
  [ -n "$keyring" ] && kill -CONT "$keyring" 2> /dev/null && kill "$keyring" 2> /dev/null
  kill "$DBUS_SESSION_BUS_PID" 2> /dev/null || true
}
trap cleanup EXIT
printf 'kc-test' | gnome-keyring-daemon --unlock --components=secrets --daemonize > /dev/null
keyring=$(pgrep -nx gnome-keyring-d)
# The login collection exists and is unlocked once an item can be written.
printf 'x' | secret-tool store --label=kc-probe kc-probe 1
secret-tool clear kc-probe 1
live() { KC_KEYRING_LIVE=$1 cargo test "${@:2}" --test token_store linux_keychain -- --nocapture; }

live unlocked "$@"
# The unlocked run deleted what it wrote.
test -z "$(secret-tool search --all service com.keyconnect.desktop 2> /dev/null)"

dbus-send --session --print-reply --dest=org.freedesktop.secrets /org/freedesktop/secrets \
  org.freedesktop.Secret.Service.Lock array:objpath:/org/freedesktop/secrets/collection/login > /dev/null
live locked "$@"

kill -STOP "$keyring"
live locked "$@"
echo "linux-keyring-check: ok"
