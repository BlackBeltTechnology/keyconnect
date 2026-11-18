#!/usr/bin/env bash
# Spike 2.15 (throwaway): updater on an app installed from .rpm (Fedora). Run in kc-tauri-spike-fedora.
set -u
export DISPLAY=:99
Xvfb :99 -screen 0 1280x800x24 >/dev/null 2>&1 &
sleep 1
useradd -m ana
python3 /probe/serve_release.py /target/rel/0.1.0 0.1.0 8777 >/tmp/server.log 2>&1 &
sleep 1
dnf -y -q install /target/rel/0.0.0/*.rpm >/dev/null 2>&1; echo "installed: $(rpm -q kc-spike)"
BIN=$(rpm -ql kc-spike | grep /usr/bin/)
echo "pkexec/zenity/kdialog present: $(command -v pkexec zenity kdialog | tr '\n' ' ')"
app() {
  su ana -c "export DISPLAY=:99; eval \$(dbus-launch --sh-syntax); KC_SPIKE_MODE=$1 KC_SPIKE_SERVER=http://127.0.0.1:8777 $BIN" </dev/null 2>&1 \
    | grep -E "SPIKE|sudo|password|terminal" | grep -v "endpoint template"
}
echo "=== A: rpm, user without sudo rights"; app update-install; echo "  now: $(rpm -q kc-spike)"
echo "ana ALL=(ALL) NOPASSWD: ALL" > /etc/sudoers.d/ana
echo "=== B: rpm, user with passwordless sudo"; app update-install; echo "  now: $(rpm -q kc-spike)"
echo "=== requests"; cat /tmp/server.log
