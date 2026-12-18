"""Outgoing mail through the install's one mail server (`KEYCLOAK_SMTP_*`, the settings keyconnect-owns-membership
already requires). Interface stub: the real sender comes with the group-admin email invites (design D5) and replaces
this module whole; callers use only `configured(settings)` and `send(settings, to, subject, body)`.
"""

from collections.abc import Sequence

from .settings import Settings


def configured(settings: Settings) -> bool:
    """True when a mail server is set; callers audit and log a warning instead of sending when it is not."""
    return False


async def send(settings: Settings, to: Sequence[str], subject: str, body: str) -> None:
    """Sends one plain-text message to `to`."""
    raise NotImplementedError("mail sender not built in this worktree (group-admin invites)")
