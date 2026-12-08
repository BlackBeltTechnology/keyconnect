# KEYCONNECT_INSTALLERS=none (development): no installers image, only the empty version directory
if [ "${KEYCONNECT_INSTALLERS:-image}" = "none" ]; then KC_COMPOSE_EXTRA="compose.none.yaml"; fi
