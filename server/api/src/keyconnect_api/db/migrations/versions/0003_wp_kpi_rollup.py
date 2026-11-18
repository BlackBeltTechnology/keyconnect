"""WP-kpi: hourly and daily rollups of `request_events` for 7d/30d KPI reads (P311). Expand only.

`request_rollup` holds sums per bucket (3600 s and 86400 s, epoch aligned), group, person, model, family, source
and status class; `request_rollup_hist` holds log-binned TTFT, latency and output speed of successful requests
per bucket, group and model (bin = floor(ln(v + 1) / ln(1.2)): 20% wide, with the value total so a bin's mean is exact
for identical values). Statement triggers with transition tables keep both in the inserting or deleting
transaction (the consumer's ON CONFLICT DO NOTHING passes only the rows really inserted). Existing rows are
backfilled.

Revision ID: 0003
Revises: 0002
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

KEY = ["bucket_s", "t", "group_id", "user_id", "model", "provider_family", "source", "status_class"]
SUMS = [
    "requests",
    "input_tokens",
    "output_tokens",
    "cache_read_tokens",
    "cost_list_usd",
    "cache_hit_n",
    "cost_estimate_n",
    "failover_n",
    "sticky_n",
    "pinned_n",
]
HIST_KEY = ["bucket_s", "t", "group_id", "model", "metric", "bin"]
BIN_SQL = "SELECT floor(ln(greatest(v, 0) + 1) / ln(1.2))::int"
SPEED = (
    "CASE WHEN c.streamed AND c.ttft_ms IS NOT NULL AND c.latency_ms > c.ttft_ms"
    " THEN c.output_tokens * 1000.0 / (c.latency_ms - c.ttft_ms)"
    " WHEN NOT c.streamed AND c.latency_ms > 0 THEN c.output_tokens * 1000.0 / c.latency_ms END"
)


def apply_sql(source: str, sign: str) -> str:
    """Add (sign 1) or subtract (sign -1) the rows of `source` to both rollups."""
    t = "date_bin(make_interval(secs => b.s), c.ts, timestamptz '1970-01-01 00:00:00+00')"
    sums = (
        f"{sign} * count(*), {sign} * sum(c.input_tokens), {sign} * sum(c.output_tokens),"
        f" {sign} * sum(c.cache_read_tokens), {sign} * sum(c.cost_list_usd),"
        f" {sign} * count(*) FILTER (WHERE c.cache_read_tokens > 0), {sign} * count(*) FILTER (WHERE c.cost_estimate),"
        f" {sign} * count(*) FILTER (WHERE c.failover), {sign} * count(*) FILTER (WHERE c.sticky),"
        f" {sign} * count(*) FILTER (WHERE coalesce(c.pinned, false) OR c.sticky)"
    )
    upd = ", ".join(f"{c} = r.{c} + excluded.{c}" for c in SUMS)
    return f"""
    INSERT INTO request_rollup AS r ({", ".join(KEY + SUMS)})
    SELECT b.s, {t}, c.group_id, c.user_id, c.model, coalesce(c.provider_family, ''), c.source, c.status_class, {sums}
    FROM {source} c CROSS JOIN (VALUES (3600), (86400)) b(s)
    GROUP BY 1, 2, 3, 4, 5, 6, 7, 8 ORDER BY 1, 2, 3, 4, 5, 6, 7, 8
    ON CONFLICT ({", ".join(KEY)}) DO UPDATE SET {upd};
    INSERT INTO request_rollup_hist AS r ({", ".join(HIST_KEY)}, n, total)
    SELECT b.s, {t}, c.group_id, c.model, m.metric, kc_rollup_bin(m.v), {sign} * count(*), {sign} * sum(m.v)
    FROM {source} c CROSS JOIN (VALUES (3600), (86400)) b(s)
    CROSS JOIN LATERAL (VALUES (1, c.ttft_ms::float8), (2, c.latency_ms::float8), (3, ({SPEED})::float8)) m(metric, v)
    WHERE c.status_class = 'success' AND m.v IS NOT NULL
    GROUP BY 1, 2, 3, 4, 5, 6 ORDER BY 1, 2, 3, 4, 5, 6
    ON CONFLICT ({", ".join(HIST_KEY)}) DO UPDATE SET n = r.n + excluded.n, total = r.total + excluded.total;
    """


def upgrade() -> None:
    big = sa.BigInteger()
    op.create_table(
        "request_rollup",
        sa.Column("bucket_s", sa.Integer(), nullable=False),
        sa.Column("t", sa.DateTime(timezone=True), nullable=False),
        sa.Column("group_id", sa.String(64), nullable=False),
        sa.Column("user_id", sa.String(64), nullable=False),
        sa.Column("model", sa.String(255), nullable=False),
        sa.Column("provider_family", sa.String(32), nullable=False),
        sa.Column("source", sa.String(8), nullable=False),
        sa.Column("status_class", sa.String(24), nullable=False),
        *[sa.Column(c, big, nullable=False) for c in SUMS[:4]],
        sa.Column("cost_list_usd", sa.Numeric(), nullable=False),
        *[sa.Column(c, big, nullable=False) for c in SUMS[5:]],
        sa.PrimaryKeyConstraint(*KEY),
    )
    op.create_table(
        "request_rollup_hist",
        sa.Column("bucket_s", sa.Integer(), nullable=False),
        sa.Column("t", sa.DateTime(timezone=True), nullable=False),
        sa.Column("group_id", sa.String(64), nullable=False),
        sa.Column("model", sa.String(255), nullable=False),
        sa.Column("metric", sa.SmallInteger(), nullable=False),
        sa.Column("bin", sa.Integer(), nullable=False),
        sa.Column("n", big, nullable=False),
        sa.Column("total", sa.Float(), nullable=False),
        sa.PrimaryKeyConstraint(*HIST_KEY),
    )
    op.execute(
        f"CREATE FUNCTION kc_rollup_bin(v double precision) RETURNS integer LANGUAGE sql IMMUTABLE AS $$ {BIN_SQL} $$"
    )
    op.execute(
        "CREATE FUNCTION kc_request_rollup() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN"
        f" IF TG_OP = 'INSERT' THEN {apply_sql('changed', '1')} ELSE {apply_sql('changed', '-1')} END IF;"
        " RETURN NULL; END $$"
    )
    op.execute(
        "CREATE TRIGGER request_rollup_ins AFTER INSERT ON request_events REFERENCING NEW TABLE AS changed"
        " FOR EACH STATEMENT EXECUTE FUNCTION kc_request_rollup()"
    )
    op.execute(
        "CREATE TRIGGER request_rollup_del AFTER DELETE ON request_events REFERENCING OLD TABLE AS changed"
        " FOR EACH STATEMENT EXECUTE FUNCTION kc_request_rollup()"
    )
    op.execute(apply_sql("request_events", "1"))


def downgrade() -> None:
    op.execute("DROP TRIGGER request_rollup_del ON request_events")
    op.execute("DROP TRIGGER request_rollup_ins ON request_events")
    op.execute("DROP FUNCTION kc_request_rollup()")
    op.execute("DROP FUNCTION kc_rollup_bin(double precision)")
    op.drop_table("request_rollup_hist")
    op.drop_table("request_rollup")
