#!/bin/sh
# KeyConnect deployment script (modular-server-deployment, design D1): a launcher for the engine in ./deploy
# (kcdeploy, Python standard library only). It codes no architecture: everything it deploys comes from the
# operator's setup file and modules. Needs python3 >= 3.11; KEYCONNECT_PYTHON picks another interpreter.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
py=${KEYCONNECT_PYTHON:-python3}
if ! command -v "$py" >/dev/null 2>&1 || ! "$py" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
  echo "deploy: needs Python 3.11 or newer as python3 (Debian 12+, Ubuntu 23.04+, RHEL 9.2+ ship it;" \
    "else install it, e.g. 'dnf install python3.11') or set KEYCONNECT_PYTHON to one." >&2
  exit 2
fi
PYTHONPATH="$here/deploy${PYTHONPATH:+:$PYTHONPATH}" exec "$py" -m kcdeploy "$@"
