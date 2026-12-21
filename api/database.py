import os
from contextlib import contextmanager, ExitStack
from pathlib import Path
import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, PoolTimeout

options = dict(connect_timeout=3, row_factory=dict_row)
dsn = os.environ["DATABASE_URL"]
pool = ConnectionPool(dsn, kwargs=options, min_size=2, max_size=12, timeout=5, open=False)


def get_conn():
    if os.getenv("DB_POOL", "true").lower() == "false":
        return psycopg.connect(dsn, **options)
    return pool.connection()


replica_host = os.getenv("REPLICA_HOST")
reader = ConnectionPool(dsn, kwargs={**options, "host": replica_host, "connect_timeout": 2,
                        "options": "-c statement_timeout=5000", "application_name": "rocket_analytics"},
                        min_size=0, max_size=8, timeout=1, open=False) if replica_host else None


@contextmanager
def analytics_conn():
    # Probe before yielding. Never retry a caller's transaction after it has started.
    if reader:
        with ExitStack() as stack:
            try:
                conn = stack.enter_context(reader.connection())
                ready = conn.execute("""SELECT pg_is_in_recovery() AND EXISTS (
                    SELECT FROM pg_stat_wal_receiver WHERE status='streaming'
                    AND last_msg_receipt_time > now() - interval '30 seconds'
                    AND NOT pg_is_wal_replay_paused()) AS ok""").fetchone()["ok"]
            except (psycopg.OperationalError, PoolTimeout):
                ready = False
            if ready:
                yield conn
                return
    with get_conn() as conn:
        yield conn


def startup():
    with psycopg.connect(dsn) as conn:
        conn.execute(Path(__file__).with_name("migrate.sql").read_text())
        if reader:
            password = os.environ["REPLICATION_PASSWORD"]
            if not password or password == "replace_with_stream_secret":
                raise ValueError("Set a unique replication password")
            if not conn.execute("SELECT FROM pg_roles WHERE rolname='rocket_stream'").fetchone():
                conn.execute("CREATE ROLE rocket_stream LOGIN REPLICATION")
            digest = conn.pgconn.encrypt_password(password.encode(), b"rocket_stream", b"scram-sha-256")
            conn.execute(psycopg.sql.SQL("ALTER ROLE rocket_stream PASSWORD {}").format(
                psycopg.sql.Literal(digest.decode())))
    pool.open()
    if reader:
        reader.open()
