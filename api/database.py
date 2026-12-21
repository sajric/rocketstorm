import os
from pathlib import Path
import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

options = dict(connect_timeout=3, row_factory=dict_row)
dsn = os.environ["DATABASE_URL"]
pool = ConnectionPool(dsn, kwargs=options, min_size=2, max_size=12, timeout=5, open=False)


def get_conn():
    if os.getenv("DB_POOL", "true").lower() == "false":
        return psycopg.connect(dsn, **options)
    return pool.connection()


def startup():
    with psycopg.connect(dsn) as conn:
        conn.execute(Path(__file__).with_name("migrate.sql").read_text())
    pool.open()
