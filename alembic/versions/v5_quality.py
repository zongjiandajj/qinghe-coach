"""Isolated pools, sealed references and background evaluation pairs."""

from alembic import op

revision = "v5_quality"
down_revision = "v4_tutor"


def upgrade():
    op.execute("""CREATE TABLE qa_sample(
        id text PRIMARY KEY, scope text NOT NULL, source text NOT NULL,
        fingerprint text NOT NULL, frozen jsonb NOT NULL, original jsonb,
        report_id text REFERENCES report, reference jsonb, rater text REFERENCES member,
        labeled timestamptz, created timestamptz DEFAULT clock_timestamp(),
        UNIQUE(scope,fingerprint), UNIQUE(scope,report_id))""")
    op.execute("CREATE INDEX qa_pool ON qa_sample(scope,source,created)")
    op.execute("""CREATE TABLE qa_batch(
        id text PRIMARY KEY,scope text NOT NULL,source text NOT NULL,author text REFERENCES member,
        config jsonb NOT NULL, digest text NOT NULL, base text REFERENCES qa_batch,
        stopped boolean NOT NULL DEFAULT false, created timestamptz DEFAULT clock_timestamp())""")
    op.execute("""CREATE TABLE qa_pair(
        batch text REFERENCES qa_batch, sample text REFERENCES qa_sample, idx integer NOT NULL,
        a jsonb,b jsonb, token text, lease timestamptz,
        PRIMARY KEY(batch,sample), UNIQUE(batch,idx))""")
    op.execute(
        "CREATE INDEX qa_progress ON qa_pair(batch,idx) WHERE a IS NULL OR b IS NULL"
    )
    op.execute("""CREATE TABLE qa_receipt(
        actor text REFERENCES member, nonce text NOT NULL, fingerprint text NOT NULL, receipt jsonb NOT NULL,
        PRIMARY KEY(actor,nonce))""")


def downgrade():
    raise RuntimeError(
        "Restore the verified pre-upgrade backup to retain evaluation history."
    )
