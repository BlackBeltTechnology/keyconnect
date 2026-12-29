#!/usr/bin/env bash
# Runs in the `desktop` image of linux-first-run.sh: <deb|AppImage>. Env: ORIGIN, PORT, VERSION, KC_USER, KC_PASSWORD, LOOK
# (XDG_CURRENT_DESKTOP). Part 1 as root (certificate, port), part 2 as ana in her X session.
set -euo pipefail
format=$1
here=/scripts
if [ "$(id -u)" = 0 ]; then
  cp /ca.crt /usr/local/share/ca-certificates/kc-test.crt && update-ca-certificates > /dev/null 2>&1
  printf '#!/bin/sh\nexec %s --user-data-dir="$HOME/.chromium" --no-sandbox --no-first-run --password-store=basic --window-position=0,0 --window-size=760,780 --remote-debugging-port=9222 "$@"\n' \
    "$(find /opt/browsers -type f -name chrome | head -1)" > /usr/local/bin/kc-browser
  chmod +x /usr/local/bin/kc-browser
  printf '[Desktop Entry]\nType=Application\nName=Browser\nExec=/usr/local/bin/kc-browser %%U\nMimeType=x-scheme-handler/http;x-scheme-handler/https;text/html;\n' \
    > /usr/share/applications/kc-browser.desktop
  printf '[Default Applications]\nx-scheme-handler/http=kc-browser.desktop\nx-scheme-handler/https=kc-browser.desktop\n' > /etc/xdg/mimeapps.list
  update-desktop-database
  # kc.localhost is this container; the stack listens on the host.
  socat "TCP-LISTEN:$PORT,bind=127.0.0.1,fork,reuseaddr" "TCP:host.docker.internal:$PORT" &
  printf 'ana ALL=(root) NOPASSWD: /usr/bin/apt-get\n' > /etc/sudoers.d/ana
  mkdir -p /shots && chmod 777 /shots /dev/fuse 2> /dev/null || true
  exec sudo -u ana -H --preserve-env=ORIGIN,PORT,VERSION,KC_USER,KC_PASSWORD,LOOK dbus-launch --exit-with-session "$0" "$format"
fi

cd ~
export DISPLAY=:99 SHOTS=/shots XDG_CURRENT_DESKTOP=$LOOK XDG_SESSION_TYPE=x11 LIBGL_ALWAYS_SOFTWARE=1 LANG=C.UTF-8
ok() { echo "ok: $*"; }
fail() { echo "FAIL: $*"; shot failed; tail -20 app.log 2> /dev/null; exit 1; }
n=0
shot() { n=$((n + 1)); import -window root "$SHOTS/$format-$(printf %02d $n)-$1.png" 2> /dev/null || true; }
ui() { python3 $here/ui.py "$@"; }

Xvfb :99 -screen 0 1280x800x24 -nolisten tcp > /dev/null 2>&1 &
for _ in $(seq 50); do xdpyinfo > /dev/null 2>&1 && break; sleep 0.1; done
xsetroot -solid '#3a4a5a' 2> /dev/null || true
openbox > /dev/null 2>&1 &
printf 'kc-test' | gnome-keyring-daemon --unlock --components=secrets --daemonize > /dev/null
printf x | secret-tool store --label=probe kc-probe 1 && secret-tool clear kc-probe 1
gsettings set org.gnome.desktop.interface toolkit-accessibility true 2> /dev/null || true
mkdir -p ~/Downloads ~/.pki/nssdb
certutil -d sql:"$HOME/.pki/nssdb" -N --empty-password
certutil -d sql:"$HOME/.pki/nssdb" -A -t C,, -n kc-test -i /ca.crt

# 1. The website: sign in, Desktop app page, download.
kc-browser about:blank > browser.log 2>&1 &
for _ in $(seq 100); do curl -fs http://127.0.0.1:9222/json/version > /dev/null && break; sleep 0.2; done
file=$(node $here/browser.mjs download "$ORIGIN" "$format") || fail "download"
shot downloaded
host=${ORIGIN#https://}
case $file in *"@${host/:/,}.$format") ok "saved as $file" ;; *) fail "saved as $file" ;; esac

# 2. The check in docs/members/desktop-app.md, then install and start like a person.
cd ~/Downloads
curl -fsSO "$ORIGIN/updates/$VERSION/SHA256SUMS"
sha256sum KeyConnect-* keyconnect_* 2> /dev/null | cut -d' ' -f1 | grep -Ff - SHA256SUMS || fail "checksum"
ok "checksum listed"
rm SHA256SUMS
cd ~
if [ "$format" = deb ]; then
  sudo DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "./Downloads/$file" > apt.log 2>&1 || { tail apt.log; fail "apt install"; }
  app=keyconnect-desktop
  ok "installed $(dpkg-query -W -f '${Package} ${Version}' key-connect 2> /dev/null || dpkg-query -W -f '${Package} ${Version}' keyconnect)"
else
  chmod +x "Downloads/$file"
  app="$HOME/Downloads/$file"
fi
start() { "$app" "$@" >> app.log 2>&1 & }
start

# 3. First screen: the server's name, no browser tab opened, nothing contacted.
ui wait 40 "Sign in to KeyConnect" || fail "first screen"
ui wait 5 "$host" || fail "server name"
sleep 1; shot first-screen
tabs() { curl -fs http://127.0.0.1:9222/json/list | grep -c '"type": "page"'; }
[ "$(tabs)" = 1 ] || fail "a browser tab opened by itself"
win=$(xdotool search --onlyvisible --name KeyConnect | tail -1)
xwininfo -id "$win" | grep -E "Absolute|Width|Height" | tr -s ' ' | tr '\n' ' '; echo

# 4. One click, the browser signs in, the app is connected.
ui click "Sign in"
node $here/browser.mjs signin || fail "browser sign-in"
ui wait 30 "Connected · ${host%:*}" || fail "not connected"
ok "connected with one click in the app"
shot connected

# 5. Issue 3: the token is in gnome-keyring, nothing panicked; a second start needs no sign-in.
sleep 2
secret-tool search --all service com.keyconnect.desktop 2>&1 | grep -E "^attribute.username = refresh@" || fail "no token in the keyring"
settings=$(find ~/.config -name settings.json -path '*keyconnect*')
grep -E '"(setup_done|onboarded|server)"' "$settings"
grep -q '"pending_revokes": *{}' "$settings" || fail "pending revokes left"
if grep -niE "panick|Cannot start a runtime" app.log; then fail "panic in the log"; fi
ok "token stored, no panic"
pkill -f keyconnect-desktop || pkill -f KeyConnect; sleep 2
start
ui wait 40 "Connected · ${host%:*}" || fail "second start"
sleep 1; shot second-start
win=$(xdotool search --onlyvisible --name KeyConnect | tail -1 || true)
[ -z "$win" ] || { echo "second start, window:"; xwininfo -id "$win" | grep -E "Absolute|Width|Height" | tr -s ' ' | tr '\n' ' '; echo; }
ok "second start is connected without a sign-in"
