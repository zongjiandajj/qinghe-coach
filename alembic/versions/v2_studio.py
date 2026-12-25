"""Managed question drafts and immutable release metadata."""

from alembic import op

revision = "v2_studio"
down_revision = "v1"


def upgrade():
    op.execute("""CREATE TABLE authoring(
       scope text NOT NULL, code text NOT NULL, rev integer NOT NULL DEFAULT 1,
       published_rev integer NOT NULL DEFAULT 0, version integer NOT NULL DEFAULT 0,
       content jsonb NOT NULL, trial jsonb, editor text NOT NULL,
       changed timestamptz NOT NULL DEFAULT clock_timestamp(),
       PRIMARY KEY(scope,code),FOREIGN KEY(scope,editor) REFERENCES member(scope,id))""")
    op.execute("""CREATE TABLE card_release(
       scope text NOT NULL, code text NOT NULL, version integer NOT NULL,
       ref text NOT NULL, author text NOT NULL, checked jsonb NOT NULL,
       released timestamptz NOT NULL DEFAULT clock_timestamp(),
       withdrawn timestamptz, operator_id text, reason text,
       PRIMARY KEY(scope,code,version), UNIQUE(scope,ref),
       FOREIGN KEY(scope,code) REFERENCES authoring(scope,code),
       FOREIGN KEY(scope,ref) REFERENCES card(scope,ref),
       FOREIGN KEY(scope,author) REFERENCES member(scope,id))""")


def downgrade():
    raise RuntimeError("Do not drop authored training records.")
