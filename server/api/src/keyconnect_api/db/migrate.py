"""Run Alembic programmatically (no alembic.ini): `upgrade_head(url)` is the `migrate` job."""

from alembic import command
from alembic.config import Config

from . import sync_url

SCRIPT_LOCATION = "keyconnect_api.db:migrations"


def config(url: str) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", SCRIPT_LOCATION)
    cfg.set_main_option("sqlalchemy.url", sync_url(url).replace("%", "%%"))
    return cfg


def upgrade_head(url: str) -> None:
    command.upgrade(config(url), "head")


def downgrade_base(url: str) -> None:
    command.downgrade(config(url), "base")
