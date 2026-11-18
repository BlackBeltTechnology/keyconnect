#!/usr/bin/env bash
# Startup smoke of one built app (desktop-client "Desktop verification split", task 12.39): run it with `--smoke`;
# it starts the shell, shows the bundled view and exits 0 once the view has run its first command. Fails on a crash,
# a non-zero exit or no exit within SMOKE_TIMEOUT seconds (default 90). Linux without a display runs under xvfb-run.
# Usage: client/scripts/startup-smoke.sh <binary>
set -euo pipefail
bin="${1:?usage: startup-smoke.sh <binary>}"
limit="${SMOKE_TIMEOUT:-90}"
run=("$bin" --smoke)
if [ "$(uname -s)" = Linux ] && [ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
  run=(xvfb-run -a "${run[@]}")
fi
out=$(mktemp)
"${run[@]}" >"$out" 2>&1 &
pid=$!
for _ in $(seq "$limit"); do
  kill -0 "$pid" 2>/dev/null || break
  sleep 1
done
if kill -0 "$pid" 2>/dev/null; then
  kill "$pid" 2>/dev/null || true
  cat "$out"
  echo "startup smoke: FAIL (no exit within ${limit}s)"
  exit 1
fi
code=0
wait "$pid" || code=$?
cat "$out"
if [ "$code" -ne 0 ]; then
  echo "startup smoke: FAIL (exit $code)"
  exit 1
fi
echo "startup smoke: OK"
