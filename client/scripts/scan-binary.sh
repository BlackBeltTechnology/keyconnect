#!/bin/sh
# Generic installer (desktop-client "Generic installer, server from the user", task 12.6): a release binary
# holds no server address or group name. Fails when `strings` finds `example.com`, the CI stack domain
# ($KEYCONNECT_DOMAIN unless it is localhost) or a CI group name ($KC_CI_GROUPS, comma separated).
# Usage: client/scripts/scan-binary.sh <binary>...
set -eu
pattern='example\.com'
domain=${KEYCONNECT_DOMAIN:-localhost}
if [ "$domain" != localhost ] && [ "$domain" != 127.0.0.1 ]; then
  pattern="$pattern|$(printf '%s' "$domain" | sed 's/\./\\./g')"
fi
if [ -n "${KC_CI_GROUPS:-}" ]; then
  pattern="$pattern|$(printf '%s' "$KC_CI_GROUPS" | sed 's/,/|/g')"
fi
found=0
for bin in "$@"; do
  if strings -a "$bin" | grep -E "$pattern"; then
    echo "scan-binary: $bin contains a server address or group name" >&2
    found=1
  fi
done
exit $found
