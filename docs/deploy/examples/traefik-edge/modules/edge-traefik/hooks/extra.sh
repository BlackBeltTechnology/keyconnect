# publish only the binds that are set; certificate files relative to the setup
KC_COMPOSE_EXTRA=""
if [ -n "${KEYCONNECT_EDGE_BIND_HTTP:-}" ]; then KC_COMPOSE_EXTRA="compose.http.yaml"; fi
if [ -n "${KEYCONNECT_EDGE_BIND_HTTPS:-}" ]; then KC_COMPOSE_EXTRA="$KC_COMPOSE_EXTRA compose.https.yaml"; fi
if [ -n "${KEYCONNECT_TLS_CERT:-}" ]; then
  case "$KEYCONNECT_TLS_CERT" in /*) ;; *) KEYCONNECT_TLS_CERT=$KC_DEPLOY_SETUP_DIR/$KEYCONNECT_TLS_CERT ;; esac
  case "$KEYCONNECT_TLS_KEY" in /*) ;; *) KEYCONNECT_TLS_KEY=$KC_DEPLOY_SETUP_DIR/$KEYCONNECT_TLS_KEY ;; esac
  export KEYCONNECT_TLS_CERT KEYCONNECT_TLS_KEY
  KC_COMPOSE_EXTRA="$KC_COMPOSE_EXTRA compose.certs.yaml"
fi
# KEYCONNECT_TLS: auto (ACME via the acme resolver) or files (KEYCONNECT_TLS_CERT/KEY); internal is Caddy only
KC_TLS_MODE=${KEYCONNECT_TLS:-auto}
case "$KC_TLS_MODE" in auto | files) ;; *) echo "edge-traefik: KEYCONNECT_TLS must be auto or files" >&2; exit 1 ;; esac
[ "$KC_TLS_MODE" = auto ] && KC_COMPOSE_EXTRA="$KC_COMPOSE_EXTRA compose.acme.yaml"
KC_TRUSTED=$(printf '%s' "${KEYCONNECT_TRUSTED_PROXIES:-}" | tr -d ' ')
export KC_TLS_MODE KC_TRUSTED
