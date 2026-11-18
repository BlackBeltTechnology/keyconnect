#!/usr/bin/env bash
# Spike 2.15 (throwaway): build signed .deb/.rpm bundles of the spike app at 0.0.0 and 0.1.0.
# Output: /target/rel/<version>/*.{deb,rpm,sig}, /target/rel/pubkey. Throwaway key, no secrets kept.
set -eu
rm -rf /work && cp -r /src /work && cd /work
export CARGO_TARGET_DIR=/target
mkdir -p /target/rel
if [ ! -f /target/rel/key ]; then
  tauri signer generate --ci -p "" -w /target/rel/key -f >/dev/null
fi
export TAURI_SIGNING_PRIVATE_KEY="$(cat /target/rel/key)" TAURI_SIGNING_PRIVATE_KEY_PASSWORD=""
PUB=$(cat /target/rel/key.pub)
echo "$PUB" > /target/rel/pubkey
for v in 0.0.0 0.1.0; do
  cfg="{\"version\":\"$v\",\"bundle\":{\"createUpdaterArtifacts\":true},\"plugins\":{\"updater\":{\"pubkey\":\"$PUB\",\"endpoints\":[],\"dangerousInsecureTransportProtocol\":true}}}"
  tauri build --bundles deb,rpm --config "$cfg" 2>&1 | grep -E "Finished|Signing|error|Error|\.deb|\.rpm" | sed 's/^ *//'
  rm -rf /target/rel/$v && mkdir -p /target/rel/$v
  cp /target/release/bundle/deb/*_${v}_*.deb* /target/release/bundle/rpm/*-${v}-*.rpm* /target/rel/$v/
done
ls -la /target/rel/*/
