#!/usr/bin/env bash
# First start of one installed app (easy-first-sign-in D2): start it normally, read the line that says which server
# the installer's name carried, stop it. HOME must be a clean home holding the "download". Nothing is clicked, so the
# app contacts no server. Linux without a display runs under xvfb-run.
# Usage: client/scripts/installer-suggests.sh <binary> <host|none>
set -euo pipefail
bin="${1:?usage: installer-suggests.sh <binary> <host|none>}"
want="server address from the installer's name: ${2:?expected host or none}"
run=("$bin")
if [ "$(uname -s)" = Linux ] && [ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
  run=(xvfb-run -a "${run[@]}")
fi
out=$(mktemp)
set -m # own process group: the kill below also stops xvfb-run's children
"${run[@]}" >"$out" 2>&1 &
pid=$!
line=
for _ in $(seq "${SMOKE_TIMEOUT:-90}"); do
  line=$(grep -m1 "^server address from the installer's name: " "$out") && break
  kill -0 "$pid" 2>/dev/null || break
  sleep 1
done
kill -- "-$pid" 2>/dev/null || true
wait "$pid" 2>/dev/null || true
cat "$out"
if [ "$line" != "$want" ]; then
  echo "::error::first start of $bin: expected '$want', got '${line:-no such line}'"
  exit 1
fi
echo "installer name check: OK ($2)"
