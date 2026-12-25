"""Optional learning path metadata. Existing assignments and reports are unchanged."""

from alembic import op

revision = "v3_growth"
down_revision = "v2_studio"


def upgrade():
    op.execute("""ALTER TABLE assignment
        ADD COLUMN growth_path text,
        ADD COLUMN growth_stage smallint,
        ADD COLUMN growth_origin text REFERENCES report(id),
        ADD CONSTRAINT growth_metadata CHECK (
          (mode <> 'growth' AND growth_stage IS NULL AND growth_path IS NULL AND growth_origin IS NULL)
          OR (mode = 'growth' AND growth_stage IS NOT NULL AND growth_stage BETWEEN 1 AND 3
              AND growth_path IS NOT NULL AND skill IS NOT NULL AND
              skill IN ('policy','process','resolution','communication','risk') AND source_report IS NULL)
        )""")
    op.execute(
        "CREATE INDEX assignment_learner_ix ON assignment (scope, learner, created DESC)"
    )


def downgrade():
    raise RuntimeError(
        "Keep learning history. Restore a separately verified backup instead."
    )
