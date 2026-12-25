"""Private PostgreSQL 16 cluster. No existing PG service or database URLs are used."""

import json, os, subprocess, importlib.util, hashlib, fcntl, secrets
from pathlib import Path
from sqlalchemy import create_engine, URL
from psycopg.types.json import Jsonb

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_HOME = ROOT / ".local-data"
HOME = Path(os.getenv("COACH_HOME", DEFAULT_HOME)).resolve()
HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
PG = (
    Path("/usr/lib/postgresql/16/bin")
    if os.getenv("COACH_CONTAINER") == "1"
    else Path(importlib.util.find_spec("pgserver").origin).parent / "pginstall/bin"
)
DATA = HOME / "pg16"
PORT = 54791
SOCK = Path("/tmp") / (
    "qh-" + str(os.getuid()) + "-" + hashlib.sha256(str(HOME).encode()).hexdigest()[:14]
)
engine = create_engine(
    URL.create(
        "postgresql+psycopg",
        username="coach",
        database="postgres",
        query={"host": str(SOCK), "port": str(PORT)},
    ),
    pool_pre_ping=True,
    pool_size=8,
    max_overflow=8,
)


def pg(tool, *args, check=True):
    return subprocess.run(
        [str(PG / tool), *map(str, args)],
        check=check,
        capture_output=True,
        env={
            "LC_ALL": "C",
            "LANG": "C",
            "PATH": os.environ["PATH"],
            "HOME": os.environ["HOME"],
        },
    )


def cluster(start=True):
    with (HOME / "cluster.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        SOCK.mkdir(mode=0o700, exist_ok=True)
        if (
            SOCK.is_symlink()
            or SOCK.stat().st_uid != os.getuid()
            or SOCK.stat().st_mode & 0o077
        ):
            raise RuntimeError("Private socket directory required")
        marker = HOME / "isolated.cluster"
        if DATA.exists() and (
            not marker.exists() or DATA.is_symlink() or marker.read_text() != str(DATA)
        ):
            raise RuntimeError("Refusing to operate on an unrelated data directory")
        if not DATA.exists():
            if not start:
                return
            pg(
                "initdb",
                "-D",
                DATA,
                "-U",
                "coach",
                "--auth-host=reject",
                "--auth-local=trust",
                "-E",
                "UTF8",
                "--locale=C",
            )
            with (DATA / "postgresql.conf").open("a") as f:
                f.write(
                    f"\nlisten_addresses=''\nunix_socket_directories='{SOCK}'\nunix_socket_permissions=0700\nport={PORT}\nshared_buffers='32MB'\n"
                )
            marker.write_text(str(DATA))
        running = pg("pg_ctl", "-D", DATA, "status", check=False).returncode == 0
        if start and not running:
            pg("pg_ctl", "-D", DATA, "-l", HOME / "pg.log", "-w", "start")
        if not start and running:
            engine.dispose()
            pg("pg_ctl", "-D", DATA, "-w", "stop", "-m", "fast")
        if start:
            with engine.connect() as c:
                if (
                    Path(c.exec_driver_sql("SHOW data_directory").scalar()).resolve()
                    != DATA
                    or c.exec_driver_sql("SHOW listen_addresses").scalar()
                ):
                    raise RuntimeError("Wrong database")


def uid():
    return secrets.token_hex(12)


def sql(c, q, *args):
    return c.exec_driver_sql(
        q, tuple(Jsonb(a) if isinstance(a, (dict, list)) else a for a in args)
    )


def one(c, q, *args):
    return sql(c, q, *args).mappings().first()


def many(c, q, *args):
    return [dict(r) for r in sql(c, q, *args).mappings()]


def migrate():
    from alembic.config import Config
    from alembic import command

    command.upgrade(Config(str(ROOT / "alembic.ini")), "head")


def seed():
    cards = json.loads((ROOT / "examples/pilot.json").read_text())["cards"]
    from app.domain.catalog import additional_cards
    from app.domain.casebook import supplemental_cards

    cards.extend(additional_cards())
    cards.extend(supplemental_cards())
    with engine.begin() as c:
        for user, name, role, scope in [
            ("U-01", "林小满", "learner", "DEMO/QH/01"),
            ("U-02", "陈默", "coach", "DEMO/QH/01"),
            ("U-03", "周然", "learner", "DEMO/QH/01"),
            ("U-09", "异店主管", "coach", "OTHER/SHOP/02"),
        ]:
            sql(
                c,
                "INSERT INTO member(id,name,role,scope) VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                user,
                name,
                role,
                scope,
            )
        from app.services.quality_store import seed_examples

        seed_examples(c, "DEMO/QH/01")
        for card in cards:
            sql(
                c,
                "INSERT INTO card(scope,ref,body) VALUES ('DEMO/QH/01',%s,%s) ON CONFLICT DO NOTHING",
                card["card_ref"],
                card,
            )
        sql(
            c,
            "INSERT INTO assignment(id,scope,learner,card_ref,mode) VALUES ('A-01','DEMO/QH/01','U-01','L-12@1','practice') ON CONFLICT DO NOTHING",
        )


if __name__ == "__main__":
    import sys

    if "stop" in sys.argv:
        cluster(False)
    else:
        cluster()
        migrate()
        seed()
        print("PostgreSQL ready")
