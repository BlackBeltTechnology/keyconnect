#!/usr/bin/env bash
# Spike 2.15 (throwaway): notification action buttons on Linux. Runs inside kc-tauri-spike-linux.
# dunst is the notification server; its context menu "dmenu" is a script that picks the action
# whose label contains $PICK, which makes dunst emit ActionInvoked like a real button click.
set -u
export DISPLAY=:99
Xvfb :99 -screen 0 1280x800x24 >/dev/null 2>&1 &
sleep 1
eval "$(dbus-launch --sh-syntax)"
mkdir -p ~/.config/dunst
cat > /tmp/pick.sh <<'EOF'
#!/bin/sh
tee /tmp/dmenu.in | grep -i -m1 "$(cat /tmp/pick)"
EOF
chmod +x /tmp/pick.sh
printf '[global]\n dmenu = /tmp/pick.sh\n' > ~/.config/dunst/dunstrc
dunst >/tmp/dunst.log 2>&1 &
sleep 1
dbus-monitor --session "interface='org.freedesktop.Notifications'" >/tmp/mon.log 2>&1 &
echo "server caps: $(gdbus call --session --dest org.freedesktop.Notifications --object-path /org/freedesktop/Notifications --method org.freedesktop.Notifications.GetCapabilities)"

run() { # $1 = label; rest = how to act
  local label=$1; shift
  echo "=== $label"
  KC_SPIKE_MODE=notify /target/spike-appindicator >/tmp/app.log 2>&1 &
  local pid=$!
  sleep 4
  "$@"
  sleep 2
  kill $pid 2>/dev/null; wait $pid 2>/dev/null
  grep SPIKE /tmp/app.log
}
run "click button 'Yes, give 10%'" sh -c 'echo give > /tmp/pick; dunstctl context'
run "click button 'No thanks'"     sh -c 'echo "no thanks" > /tmp/pick; dunstctl context'
run "click notification body"      dunstctl action 0
echo "=== dmenu saw:"; cat /tmp/dmenu.in
echo "=== Notify call actions:"; grep -A12 'member=Notify' /tmp/mon.log | grep -A8 'array \[' | head -12
