"""Groups mirrored as LiteLLM teams (identity), one team per Keycloak group id, alias = group name.

`disable_auto_add_proxy_admin_to_teams` keeps `/team/new` from creating users (spike 2.11). A team is
found again by its `kc_group_id` metadata before creating one, so a lost commit never makes a second.
"""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Group
from .client import LiteLLM


def _owned(team: dict[str, Any], group_id: str) -> bool:
    return (team.get("metadata") or {}).get("kc_group_id") == group_id


async def ensure_team(
    session: AsyncSession, ll: LiteLLM, group: Group, teams: list[dict[str, Any]] | None = None
) -> str:
    """The group's team id; creates the team or fixes its alias as needed."""
    if group.litellm_team_id is None:
        found = [t for t in (teams if teams is not None else await ll.list_teams()) if _owned(t, group.id)]
        if found:
            group.litellm_team_id = found[0]["team_id"]
        else:
            r = await ll.new_team(session, group.id, {"team_alias": group.name, "metadata": {"kc_group_id": group.id}})
            group.litellm_team_id = r["team_id"]
            return group.litellm_team_id
    if teams is None:
        return group.litellm_team_id  # alias drift is fixed by the full sync, which passes `teams`
    current = next((t for t in teams if t.get("team_id") == group.litellm_team_id), None)
    if current is not None and current.get("team_alias") == group.name:
        return group.litellm_team_id
    await ll.update_team(
        session, group.litellm_team_id, {"team_alias": group.name, "metadata": {"kc_group_id": group.id}}
    )
    return group.litellm_team_id
