"""L2 E484 (13.6), with-jar half: the started Keycloak of the stack lists the `keyconnect-events` event listener
provider and realm `keyconnect` has it enabled. The without-jar half (build check fails, nothing pushed) is
`tests/release/test_release_keycloak_image.py`."""

from kcstack import KEYCLOAK_ADMIN
from test_sync_events import admin_client


def test_started_keycloak_lists_and_enables_keyconnect_events(stack):
    kc = admin_client(stack)
    info = kc.get(f"{KEYCLOAK_ADMIN}/admin/serverinfo")
    info.raise_for_status()
    assert "keyconnect-events" in info.json()["providers"]["eventsListener"]["providers"]
    cfg = kc.get("/events/config")
    cfg.raise_for_status()
    assert "keyconnect-events" in cfg.json()["eventsListeners"]
