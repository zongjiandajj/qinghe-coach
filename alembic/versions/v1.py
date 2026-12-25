from alembic import op

revision = "v1"
down_revision = None


def upgrade():
    for stmt in DDL.split(";"):
        if stmt.strip():
            op.execute(stmt)


def downgrade():
    raise RuntimeError(
        "Keep training history. Restore a separately verified backup instead."
    )


DDL = """
CREATE TABLE member(id text PRIMARY KEY,name text NOT NULL,role text NOT NULL,scope text NOT NULL,active boolean DEFAULT true, UNIQUE(scope,id));
CREATE TABLE login(token text PRIMARY KEY,actor text REFERENCES member,expires timestamptz DEFAULT now()+interval '1 day');
CREATE TABLE card(scope text,ref text,body jsonb NOT NULL,phase text DEFAULT 'published',PRIMARY KEY(scope,ref));
CREATE TABLE assignment(
 id text PRIMARY KEY,scope text NOT NULL,learner text NOT NULL,card_ref text NOT NULL,mode text NOT NULL,
 source_report text,skill text,created timestamptz DEFAULT clock_timestamp(),
 FOREIGN KEY(scope,learner) REFERENCES member(scope,id),FOREIGN KEY(scope,card_ref) REFERENCES card(scope,ref),
 UNIQUE(source_report,skill));
CREATE TABLE drill(id text PRIMARY KEY,assignment text UNIQUE REFERENCES assignment,state jsonb NOT NULL,rev int DEFAULT 0,
 status text DEFAULT 'ACTIVE',pending text,reason text,created timestamptz DEFAULT now());
CREATE TABLE operation(id text PRIMARY KEY, actor text REFERENCES member, resource text, kind text, key text, fingerprint text,
 status text,base_rev int,body jsonb,receipt jsonb,created timestamptz DEFAULT now(), UNIQUE(actor,resource,kind,key));
CREATE TABLE job(id text PRIMARY KEY,drill text REFERENCES drill,op text REFERENCES operation,kind text,phase text DEFAULT 'ready',
 attempt int DEFAULT 0,token text,expires timestamptz,created timestamptz DEFAULT clock_timestamp(),UNIQUE(op,kind));
CREATE INDEX claim_ix ON job(phase,kind,created);
CREATE TABLE turn(drill text REFERENCES drill,seq int,op text UNIQUE REFERENCES operation,body jsonb,PRIMARY KEY(drill,seq));
CREATE TABLE event(drill text,seq int,eid text,body jsonb,PRIMARY KEY(drill,eid),FOREIGN KEY(drill,seq) REFERENCES turn(drill,seq));
CREATE TABLE review(id text PRIMARY KEY,drill text UNIQUE REFERENCES drill,rev int DEFAULT 0,assessment jsonb,created timestamptz DEFAULT now());
CREATE TABLE report(id text PRIMARY KEY,review text UNIQUE REFERENCES review,verdict text,body jsonb,reviewer text REFERENCES member,held boolean DEFAULT false,created timestamptz DEFAULT clock_timestamp());
ALTER TABLE assignment ADD FOREIGN KEY(source_report) REFERENCES report(id);
CREATE TABLE needs_card(report text REFERENCES report,skill text,PRIMARY KEY(report,skill));
"""
