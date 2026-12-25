"""Server-only pre-turn state, separate practice branches and signed appeals."""

from alembic import op

revision = "v4_tutor"
down_revision = "v3_growth"


def upgrade():
    op.execute("""ALTER TABLE assignment
        ADD COLUMN retry_report text REFERENCES report(id),
        ADD COLUMN retry_turn integer,
        ADD COLUMN scheduled_by text REFERENCES report(id),
        ADD COLUMN cancelled boolean DEFAULT false NOT NULL,
        ADD CONSTRAINT retry_fields CHECK (
          (mode <> 'retry' AND retry_report IS NULL AND retry_turn IS NULL)
          OR (mode = 'retry' AND retry_report IS NOT NULL AND retry_turn IS NOT NULL AND retry_turn >= 1 AND source_report IS NULL)
        )""")
    op.execute("CREATE INDEX retry_source_ix ON assignment(retry_report,retry_turn)")
    op.execute("""CREATE TABLE turn_checkpoint(
       drill text NOT NULL,seq integer NOT NULL, state jsonb NOT NULL,
       PRIMARY KEY(drill,seq),FOREIGN KEY(drill,seq) REFERENCES turn(drill,seq))""")
    op.execute("""CREATE TABLE tutor_advice(
       review text PRIMARY KEY REFERENCES review(id), model text NOT NULL,
       notes jsonb NOT NULL, created timestamptz NOT NULL DEFAULT clock_timestamp())""")
    op.execute("""CREATE TABLE appeal(
       report text PRIMARY KEY REFERENCES report(id), learner text NOT NULL REFERENCES member(id),
       seq integer NOT NULL CHECK(seq>0), reason text NOT NULL, opened timestamptz NOT NULL DEFAULT clock_timestamp(),
       decided timestamptz, reviewer text REFERENCES member(id), decision jsonb,
       CHECK((decision IS NULL AND decided IS NULL AND reviewer IS NULL) OR
             (decision IS NOT NULL AND decided IS NOT NULL AND reviewer IS NOT NULL)))""")
    op.execute("""CREATE VIEW current_report AS
       SELECT p.id,p.review,p.held,p.created,coalesce(x.decision,p.body) AS body,
         coalesce(x.decision->>'verdict',p.verdict) AS verdict,
         coalesce(x.reviewer,p.reviewer) AS reviewer,
         (x.report IS NOT NULL AND x.decision IS NULL) AS contested
       FROM report p LEFT JOIN appeal x ON x.report=p.id""")


def downgrade():
    raise RuntimeError(
        "Keep reports and practice histories. Restore a verified backup instead."
    )
