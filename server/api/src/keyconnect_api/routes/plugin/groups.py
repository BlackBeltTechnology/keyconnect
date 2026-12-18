"""Plugin Groups page APIs (admin-plugin "Groups page"; membership service calls, source "LiteLLM plugin")."""

from fastapi import APIRouter
from pydantic import BaseModel

from ...identity import service as identity_service
from ...identity.membership import Actor
from ...plugin import auth as pauth
from ..common import StrictBody

router = APIRouter()
SOURCE = "LiteLLM plugin"


def actor(who: pauth.PluginAdmin) -> Actor:
    return Actor(who.user_id, SOURCE)


class NewGroup(StrictBody):
    name: str


class GroupRef(BaseModel):
    id: str
    name: str


@router.post("/groups", response_model=GroupRef)
async def create_group(body: NewGroup, who: pauth.Writer) -> GroupRef:
    gid = await identity_service.membership().create_group(actor(who), body.name)
    return GroupRef(id=gid, name=" ".join(body.name.split()))
