"""Batch enrollment and append-only attempts."""

from alembic import op

revision = "v6_cohorts"
down_revision = "v5_quality"


def upgrade():
    op.execute("""CREATE TABLE cohort (
        id text PRIMARY KEY, scope text NOT NULL, name text NOT NULL, owner text NOT NULL,
        created timestamptz DEFAULT clock_timestamp(), UNIQUE(scope,name), UNIQUE(scope,id),
        FOREIGN KEY(scope,owner) REFERENCES member(scope,id))""")
    op.execute("""CREATE TABLE cohort_slot(
        scope text, group_id text, pos int CHECK(pos>=1), card_ref text, exam boolean NOT NULL,
        PRIMARY KEY(scope,group_id,pos), UNIQUE(scope,group_id,card_ref),
        UNIQUE(scope,group_id,pos,card_ref),
        FOREIGN KEY(scope,group_id) REFERENCES cohort(scope,id),
        FOREIGN KEY(scope,card_ref) REFERENCES card(scope,ref))""")
    op.execute("""ALTER TABLE assignment ADD COLUMN group_id text, ADD COLUMN slot int, ADD COLUMN attempt int,
        ADD CONSTRAINT cohort_link FOREIGN KEY(scope,group_id,slot,card_ref) REFERENCES cohort_slot(scope,group_id,pos,card_ref),
        ADD CONSTRAINT attempt_key UNIQUE(group_id,learner,slot,attempt),
        ADD CONSTRAINT attempt_fields CHECK (
          (mode IN ('cohort','final_exam') AND group_id IS NOT NULL AND slot IS NOT NULL AND attempt IS NOT NULL AND attempt>0)
          OR (mode NOT IN ('cohort','final_exam') AND group_id IS NULL AND slot IS NULL AND attempt IS NULL))""")


def downgrade():
    raise RuntimeError(
        "Restore a verified PostgreSQL backup to keep the training record."
    )
