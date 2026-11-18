#!/usr/bin/env bash
# Spike 2.15 (throwaway): run inside kc-tauri-spike-linux with the built binaries in /target.
# Starts Xvfb + a session bus, launches the spike app in tray mode for each tray backend and
# simulates the StatusNotifierHost clicks (Activate = left, SecondaryActivate = middle) over D-Bus.
set -u
export DISPLAY=:99
Xvfb :99 -screen 0 1280x800x24 >/dev/null 2>&1 &
sleep 1
eval "$(dbus-launch --sh-syntax)"
if [ -n "${KC_WATCHER:-}" ]; then python3 /probe/sni_watcher.py & sleep 1; fi

for bin in spike-appindicator spike-ksni; do
  echo "=== $bin"
  KC_SPIKE_MODE=tray /target/$bin >/tmp/$bin.log 2>&1 &
  pid=$!
  sleep 4
  names=$(dbus-send --session --print-reply --dest=org.freedesktop.DBus /org/freedesktop/DBus \
          org.freedesktop.DBus.ListNames | grep -o '"[^"]*"' | tr -d '"' | grep -v '^org.freedesktop.DBus$')
  echo "bus names: $(echo $names)"
  # every connection that exports a StatusNotifierItem
  for n in $(dbus-send --session --print-reply --dest=org.freedesktop.DBus /org/freedesktop/DBus \
             org.freedesktop.DBus.ListNames | grep -o '":[^"]*"' | tr -d '"'); do
    paths="/StatusNotifierItem $(gdbus introspect --session --dest "$n" --object-path / --recurse 2>/dev/null | grep -oE '/org/ayatana/NotificationItem/[A-Za-z0-9_]+' | sort -u)"
    for path in $paths; do
      if gdbus introspect --session --dest "$n" --object-path "$path" 2>/dev/null | grep -q org.kde.StatusNotifierItem; then
        echo "SNI at $n $path ItemIsMenu=$(gdbus call -t 3 --session --dest "$n" --object-path "$path" --method org.freedesktop.DBus.Properties.Get org.kde.StatusNotifierItem ItemIsMenu 2>&1)"
        gdbus call -t 3 --session --dest "$n" --object-path "$path" --method org.kde.StatusNotifierItem.Activate 10 10 2>&1 | head -1
        gdbus call -t 3 --session --dest "$n" --object-path "$path" --method org.kde.StatusNotifierItem.SecondaryActivate 10 10 2>&1 | head -1
        # the context menu (dbusmenu): click the first item ("Open KeyConnect")
        menu=$(gdbus call -t 3 --session --dest "$n" --object-path "$path" --method org.freedesktop.DBus.Properties.Get org.kde.StatusNotifierItem Menu | grep -oE "'/[^']*'" | tr -d "'")
        layout=$(gdbus call -t 3 --session --dest "$n" --object-path "$menu" --method com.canonical.dbusmenu.GetLayout -- 0 -1 '["label"]')
        echo "menu $menu layout: $(echo "$layout" | grep -oE "\(([0-9]+), \{'label': <'[^']*'>" | tr '\n' ' ')"
        id=$(echo "$layout" | grep -oE "\(([0-9]+), \{'label': <'Open KeyConnect'>" | grep -oE '^\([0-9]+' | tr -d '(')
        gdbus call -t 3 --session --dest "$n" --object-path "$menu" --method com.canonical.dbusmenu.Event "$id" clicked '<int32 0>' 0 2>&1 | head -1
      fi
    done
  done
  sleep 2
  kill $pid 2>/dev/null; wait $pid 2>/dev/null
  grep -E "SPIKE|warn|WARN|rror" /tmp/$bin.log | head -10
done
