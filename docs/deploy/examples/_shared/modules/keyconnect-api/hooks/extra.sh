# KEYCONNECT_CONFIG_DIR set: mount it as /etc/keyconnect (seed.yaml, config.yaml); a relative path is relative to the setup
if [ -n "${KEYCONNECT_CONFIG_DIR:-}" ]; then
  case "$KEYCONNECT_CONFIG_DIR" in /*) ;; *) KEYCONNECT_CONFIG_DIR="$KC_DEPLOY_SETUP_DIR/$KEYCONNECT_CONFIG_DIR" ;; esac
  export KEYCONNECT_CONFIG_DIR
  KC_COMPOSE_EXTRA="compose.config.yaml"
fi
