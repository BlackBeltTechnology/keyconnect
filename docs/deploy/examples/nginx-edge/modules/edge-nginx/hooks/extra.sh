# publish only the binds that are set; certificate files relative to the setup
KC_COMPOSE_EXTRA=""
if [ -n "${KEYCONNECT_EDGE_BIND_HTTP:-}" ]; then KC_COMPOSE_EXTRA="compose.http.yaml"; fi
if [ -n "${KEYCONNECT_EDGE_BIND_HTTPS:-}" ]; then KC_COMPOSE_EXTRA="$KC_COMPOSE_EXTRA compose.https.yaml"; fi
if [ -n "${KEYCONNECT_TLS_CERT:-}" ]; then
  case "$KEYCONNECT_TLS_CERT" in /*) ;; *) KEYCONNECT_TLS_CERT=$KC_DEPLOY_SETUP_DIR/$KEYCONNECT_TLS_CERT ;; esac
  case "$KEYCONNECT_TLS_KEY" in /*) ;; *) KEYCONNECT_TLS_KEY=$KC_DEPLOY_SETUP_DIR/$KEYCONNECT_TLS_KEY ;; esac
  export KEYCONNECT_TLS_CERT KEYCONNECT_TLS_KEY  # compose.yaml mounts them (nginx has no ACME: always files)
fi
# nginx needs ready-made lines: one `server` per LiteLLM service, one `set_real_ip_from` per trusted proxy
KC_LITELLM_SERVERS=""
for u in ${KC_LITELLM_URLS:-}; do KC_LITELLM_SERVERS="$KC_LITELLM_SERVERS server ${u#http://};"; done
KC_REAL_IP_FROM=""
for c in $(printf '%s' "${KEYCONNECT_TRUSTED_PROXIES:-192.0.2.255/32}" | tr ',' ' '); do KC_REAL_IP_FROM="$KC_REAL_IP_FROM set_real_ip_from $c;"; done
[ -n "$KC_REAL_IP_FROM" ] || KC_REAL_IP_FROM="set_real_ip_from 192.0.2.255/32;"
export KC_LITELLM_SERVERS KC_REAL_IP_FROM
[ -n "${KEYCONNECT_TLS_CERT:-}" ] || { echo "edge-nginx: set KEYCONNECT_TLS_CERT and KEYCONNECT_TLS_KEY" >&2; exit 1; }
