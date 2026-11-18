#!/usr/bin/env bash
# Spike 2.15 (throwaway): what the updater does for an app installed from .deb (and the .rpm marker).
# Needs /target/rel from build_bundles.sh. Runs as root inside kc-tauri-spike-linux; the app runs as
# the unprivileged user `ana`, like a desktop user would.
set -u
export DISPLAY=:99
Xvfb :99 -screen 0 1280x800x24 >/dev/null 2>&1 &
sleep 1
useradd -m ana
python3 /probe/serve_release.py /target/rel/0.1.0 0.1.0 8777 >/tmp/server.log 2>&1 &
sleep 1
dpkg -i /target/rel/0.0.0/*.deb >/dev/null && echo "installed: $(dpkg-query -W -f='${Package} ${Version}' kc-spike) bin=$(dpkg -L kc-spike | grep /bin/)"
BIN=$(dpkg -L kc-spike | grep /usr/bin/)
echo "pkexec/zenity/kdialog present: $(command -v pkexec zenity kdialog | tr '\n' ' ')"

app() { # $1 = mode; runs the installed app as ana with a fresh session bus
  su ana -c "export DISPLAY=:99; eval \$(dbus-launch --sh-syntax); KC_SPIKE_MODE=$1 KC_SPIKE_SERVER=http://127.0.0.1:8777 $BIN" </dev/null 2>&1 \
    | grep -E "SPIKE|sudo|password|terminal" | grep -v "endpoint template"
}

echo "=== A: deb, user without sudo rights"
app update-install
echo "  version now: $(dpkg-query -W -f='${Version}' kc-spike)"

echo "=== B: deb, user with passwordless sudo"
echo "ana ALL=(ALL) NOPASSWD: ALL" > /etc/sudoers.d/ana
app update-install
echo "  version now: $(dpkg-query -W -f='${Version}' kc-spike)"
echo "  running process still the old binary? next check says:"; app update-check
rm /etc/sudoers.d/ana

echo "=== C: plain cargo binary (no bundle marker)"
cp /target/spike-appindicator /tmp/plain && chmod a+rx /tmp/plain && BIN=/tmp/plain app update-check
echo "=== requests seen by the server"; cat /tmp/server.log
