#!/usr/bin/env bash
# Runs in the `desktop` image of linux-first-run.sh: <deb|AppImage>. Env: ORIGIN, PORT, VERSION, KC_USER, KC_PASSWORD, LOOK
# (XDG_CURRENT_DESKTOP). Part 1 as root (certificate, port), part 2 as ana in her X session.
set -euo pipefail
format=$1
here=/scripts
if [ "$(id -u)" = 0 ]; then
  cp /ca.crt /usr/local/share/ca-certificates/kc-test.crt && update-ca-certificates > /dev/null 2>&1
  printf '#!/bin/sh\nexec %s --user-data-dir="$HOME/.chromium" --no-sandbox --no-first-run --password-store=basic --disable-infobars --window-position=0,0 --window-size=760,780 --remote-debugging-port=9222 "$@"\n' \
    "$(find /opt/browsers -type f -name chrome | head -1)" > /usr/local/bin/kc-browser
  chmod +x /usr/local/bin/kc-browser
  printf '[Desktop Entry]\nType=Application\nName=Browser\nExec=/usr/local/bin/kc-browser %%U\nMimeType=x-scheme-handler/http;x-scheme-handler/https;text/html;\n' \
    > /usr/share/applications/kc-browser.desktop
  printf '[Default Applications]\nx-scheme-handler/http=kc-browser.desktop\nx-scheme-handler/https=kc-browser.desktop\n' > /etc/xdg/mimeapps.list
  update-desktop-database
  # kc.localhost is this container (Ubuntu's systemd-resolved says so on a real machine); the stack listens on the host.
  echo '127.0.0.1 kc.localhost' >> /etc/hosts
  socat "TCP-LISTEN:$PORT,bind=127.0.0.1,fork,reuseaddr" "TCP:host.docker.internal:$PORT" &
  printf 'ana ALL=(root) NOPASSWD:SETENV: /usr/bin/apt-get\n' > /etc/sudoers.d/ana
  mkdir -p /etc/chromium/policies/managed /etc/opt/chrome_for_testing/policies/managed
  echo '{"PasswordManagerEnabled":false}' | tee /etc/chromium/policies/managed/kc.json > /etc/opt/chrome_for_testing/policies/managed/kc.json
  mkdir -p /shots && chmod 777 /shots /dev/fuse 2> /dev/null || true
  exec sudo -u ana -H --preserve-env=ORIGIN,PORT,VERSION,KC_USER,KC_PASSWORD,LOOK dbus-run-session -- "$0" "$format"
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
# Until the unlocked daemon owns the name, any call would make D-Bus start a second, locked one.
for _ in $(seq 50); do
  dbus-send --session --print-reply --dest=org.freedesktop.DBus / org.freedesktop.DBus.NameHasOwner string:org.freedesktop.secrets | grep -q "boolean true" && break
  sleep 0.1
done
printf x | secret-tool store --label=probe kc-probe 1 || { echo "FAIL: keyring not unlocked"; exit 1; }
secret-tool clear kc-probe 1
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
case $file in *"@${host/:/_}.$format") ok "saved as $file" ;; *) fail "saved as $file" ;; esac

# 2. The check in docs/members/desktop-app.md, then install and start like a person.
cd ~/Downloads
curl -fsSO "$ORIGIN/updates/$VERSION/SHA256SUMS"
sha256sum "$file" | cut -d' ' -f1 | grep -f - SHA256SUMS || fail "checksum"
ok "checksum listed"
rm SHA256SUMS
cd ~
if [ "$format" = deb ]; then
  sudo DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "./Downloads/$file" > apt.log 2>&1 || { tail apt.log; fail "apt install"; }
  app=keyconnect-desktop
  ok "installed $(dpkg-query -W -f '${Package} ${Version}' key-connect 2> /dev/null || dpkg-query -W -f '${Package} ${Version}' keyconnect)"
else
  # What every desktop has and the AppImage takes from it (as in .github/scripts/linux-package-smoke.sh).
  sudo DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends libgtk-3-0t64 libgbm1 libegl1 libgl1 libgles2 > apt.log 2>&1 || fail "desktop libraries"
  chmod +x "Downloads/$file"
  app="$HOME/Downloads/$file"
fi
start() { "$app" "$@" >> app.log 2>&1 & }
start

# 3. First screen: the server's name, no browser tab opened, nothing contacted.
ui wait 40 "Sign in to KeyConnect" || fail "first screen"
ui wait 5 "$host" || fail "server name"
for _ in $(seq 40); do [ -n "$(xdotool search --onlyvisible --name '^KeyConnect$')" ] && break; sleep 0.25; done
sleep 1; shot first-screen
tabs() { curl -fs http://127.0.0.1:9222/json/list | grep -c '"type": "page"'; }
[ "$(tabs)" = 1 ] || fail "a browser tab opened by itself"
# Issue 4: GNOME shows the panel at the top right; other desktops centre it.
place() {
  local win x y w h
  win=$(xdotool search --onlyvisible --name '^KeyConnect$' | tail -1)
  read -r x y w h < <(xwininfo -id "$win" | awk '/Absolute/{print $NF} /Width|Height/{print $2}' | tr '\n' ' '; echo)
  echo "window ${w}x$h at $x,$y ($1)"
  case $LOOK in *GNOME*) [ "$((x + w))" = 1280 ] && [ "$y" -lt 40 ] || fail "window is not top right ($1)" ;; esac
}
place "first screen"

# 4. One click, the browser signs in, the app is connected.
ui click "Sign in"
node $here/browser.mjs signin || fail "browser sign-in"
ui wait 30 "Connected · ${host%:*}" || { ui dump; fail "not connected"; }
ok "connected with one click in the app"
sleep 1; shot connected
place "after the sign-in"

# 5. Issue 3: the token is in gnome-keyring, nothing panicked; a second start needs no sign-in.
sleep 2
secret-tool search --all service com.keyconnect.desktop 2>&1 | grep -E "^attribute.username = refresh@" || fail "no token in the keyring"
settings=$(find ~/.config -name settings.json -path '*keyconnect*')
grep -E '"(setup_done|onboarded|server)"' "$settings"
grep -q '"pending_revokes": *{}' "$settings" || fail "pending revokes left"
if grep -niE "panick|Cannot start a runtime" app.log; then fail "panic in the log"; fi
ok "token stored, no panic"
pkill -f '[k]eyconnect-desktop'; sleep 2
start; sleep 4
start  # signed in, it waits in the tray; starting it again opens the window
ui wait 40 "Connected · ${host%:*}" || fail "second start"
sleep 1; shot second-start
place "second start"
ok "second start is connected without a sign-in"
