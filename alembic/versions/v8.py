"""Reception blocks, server-side response timers and simulated dispatch."""

from alembic import op

revision = "v8_reception"
down_revision = "v7_observe"


def upgrade():
    op.execute("""CREATE TABLE reception(
        assignment text PRIMARY KEY REFERENCES assignment ON DELETE CASCADE,
        batch text NOT NULL, seat integer NOT NULL CHECK(seat between 1 and 3),
        level text NOT NULL, source text NOT NULL, rationale text NOT NULL,
        target integer NOT NULL CHECK(target>0), admitted timestamptz, ready timestamptz,
        first_ms integer, last_ms integer, replies integer NOT NULL DEFAULT 0,
        late integer NOT NULL DEFAULT 0, UNIQUE(batch,seat))""")
    op.execute(
        "CREATE INDEX by_learner_recent ON assignment(scope,learner,created DESC) WHERE mode='shift'"
    )
    op.execute("""CREATE TABLE dispatch_due(
        drill text PRIMARY KEY REFERENCES drill ON DELETE CASCADE, due timestamptz NOT NULL)""")
    op.execute("CREATE INDEX dispatch_time ON dispatch_due(due)")


def downgrade():
    op.drop_table("dispatch_due")
    op.drop_table("reception")
    op.drop_index("by_learner_recent", table_name="assignment")
