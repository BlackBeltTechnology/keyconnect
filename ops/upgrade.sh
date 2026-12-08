#!/bin/sh
# KeyConnect deploys with deploy.sh now (modular-server-deployment). This upgrade.sh is kept for one release only
# to point you there; it changes nothing and exits 1. docs/deploy.md section 3 ("Upgrade") has the full steps.
here=$(cd "$(dirname "$0")" && pwd)
cat >&2 <<'MSG'
upgrade.sh is replaced by deploy.sh: your installation becomes a setup you own (setup.toml + .env).

Coming from a 0.x install (one time; the old .env stays untouched, the volumes are reused):
  ./deploy.sh migrate <old install>/.env ./setup        write ./setup/single-host/setup.toml from your .env
  ./deploy.sh plan    ./setup/single-host/setup.toml    review services, slots, published ports
  ./deploy.sh upgrade ./setup/single-host/setup.toml    verify signatures, back up, then deploy and verify

New installation: copy docs/deploy/examples/<type> (start with single-host; README.md there helps you choose),
fill .env from .env.example, then  ./deploy.sh up <dir>/setup.toml
MSG
echo "(run from $here)" >&2
exit 1
