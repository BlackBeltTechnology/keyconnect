#!/bin/sh
# Frees Docker disk space that KeyConnect's test tooling leaves behind, plus Docker's own garbage. Safe to run while
# stacks run: it removes
#   - slot images (keyconnect/*:sN, keyconnect-local/*:sN) of test-stack slots that have no containers,
#   - exited example-leg containers (kcex-*),
#   - dangling images, build cache older than 3 days, and unused anonymous volumes (Docker's `volume prune`).
# Never named volumes (staging, your data), never images of running slots or of other projects.
# Usage: ops/docker-clean.sh [--dry-run]
#        ops/docker-clean.sh --schedule      run it daily at 03:30 (macOS launchd agent, or prints a cron line)
#        ops/docker-clean.sh --unschedule
set -eu
dry=0
label=com.keyconnect.docker-clean
plist="$HOME/Library/LaunchAgents/$label.plist"
self=$(cd "$(dirname "$0")" && pwd)/$(basename "$0")
case "${1:-}" in
  --dry-run) dry=1 ;;
  --schedule)
    if [ "$(uname)" = Darwin ]; then
      mkdir -p "$(dirname "$plist")"
      cat >"$plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$label</string>
  <key>ProgramArguments</key><array><string>/bin/sh</string><string>$self</string></array>
  <key>EnvironmentVariables</key><dict><key>PATH</key><string>/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin</string></dict>
  <key>StartCalendarInterval</key><dict><key>Hour</key><integer>3</integer><key>Minute</key><integer>30</integer></dict>
  <key>StandardOutPath</key><string>/tmp/$label.log</string>
  <key>StandardErrorPath</key><string>/tmp/$label.log</string>
</dict></plist>
EOF
      launchctl unload "$plist" 2>/dev/null || true
      launchctl load "$plist"
      echo "scheduled daily at 03:30 ($plist); log /tmp/$label.log"
    else
      echo "add to your crontab (crontab -e):"
      echo "30 3 * * * $self >/tmp/$label.log 2>&1"
    fi
    exit 0 ;;
  --unschedule)
    [ -f "$plist" ] && { launchctl unload "$plist" 2>/dev/null || true; rm -f "$plist"; echo "unscheduled"; }
    exit 0 ;;
  "") ;;
  *) echo "unknown argument: $1" >&2; exit 2 ;;
esac

run() { if [ "$dry" = 1 ]; then echo "would run: docker $*"; else docker "$@" || true; fi; }

projects=$(docker ps -a --format '{{.Label "com.docker.compose.project"}}' | sort -u)
for img in $(docker images --format '{{.Repository}}:{{.Tag}}' | grep -E '^keyconnect(-local)?/[a-z0-9-]+:s[0-9]+$' || true); do
  slot=${img##*:}
  echo "$projects" | grep -qx "keyconnect-$slot" || run rmi "$img"
done
for c in $(docker ps -aq --filter status=exited --filter 'name=^kcex-'); do run rm "$c"; done
run image prune -f
run builder prune -f --filter until=72h
run volume prune -f
