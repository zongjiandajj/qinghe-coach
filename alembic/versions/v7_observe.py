"""Timing and usage only. No dialogue, credentials, model output or prompt text."""

from alembic import op

revision = "v7_observe"
down_revision = "v6_cohorts"


def upgrade():
    op.execute("""CREATE TABLE observation (
      id text PRIMARY KEY, scope text NOT NULL, trace text NOT NULL,
      stage text NOT NULL, source text NOT NULL CHECK(source IN ('local','cloud','simulation')),
      created timestamptz NOT NULL DEFAULT clock_timestamp(), data jsonb NOT NULL)""")
    op.execute("CREATE INDEX observation_recent ON observation(scope,created DESC)")
    op.execute("CREATE INDEX observation_trace ON observation(scope,trace,created)")


def downgrade():
    op.execute("DROP TABLE observation")
