# KEYCONNECT_BACKUP_PATH set: dumps go to that host directory instead of the volume
if [ -n "${KEYCONNECT_BACKUP_PATH:-}" ]; then KC_COMPOSE_EXTRA="compose.hostpath.yaml"; fi
