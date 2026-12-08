# publish only the binds that are set (an empty bind = not published)
KC_COMPOSE_EXTRA=""
if [ -n "${KEYCONNECT_EDGE_BIND_HTTP:-}" ]; then KC_COMPOSE_EXTRA="compose.http.yaml"; fi
if [ -n "${KEYCONNECT_EDGE_BIND_HTTPS:-}" ]; then KC_COMPOSE_EXTRA="$KC_COMPOSE_EXTRA compose.https.yaml"; fi
# KEYCONNECT_TLS=files: your certificate (all three hosts as names) and key, relative to the setup
if [ "${KEYCONNECT_TLS:-}" = files ]; then
  for v in KEYCONNECT_TLS_CERT KEYCONNECT_TLS_KEY; do
    eval "f=\${$v:-}"
    [ -n "$f" ] || { echo "KEYCONNECT_TLS=files needs $v" >&2; exit 1; }
    case "$f" in /*) ;; *) eval "export $v=\$KC_DEPLOY_SETUP_DIR/\$f" ;; esac
  done
  KC_COMPOSE_EXTRA="$KC_COMPOSE_EXTRA compose.certs.yaml"
fi
# KEYCONNECT_EDGE_NETWORK: also join this existing network (your front proxy's), as keyconnect-edge
if [ -n "${KEYCONNECT_EDGE_NETWORK:-}" ]; then KC_COMPOSE_EXTRA="$KC_COMPOSE_EXTRA compose.network.yaml"; fi
# KEYCONNECT_CADDYFILE: your own Caddyfile (relative to the setup) instead of this module's; it imports keyconnect.caddy
if [ -n "${KEYCONNECT_CADDYFILE:-}" ]; then
  case "$KEYCONNECT_CADDYFILE" in /*) ;; *) KEYCONNECT_CADDYFILE=$KC_DEPLOY_SETUP_DIR/$KEYCONNECT_CADDYFILE ;; esac
  export KEYCONNECT_CADDYFILE
  KC_COMPOSE_EXTRA="$KC_COMPOSE_EXTRA compose.caddyfile.yaml"
fi
