import os
from pathlib import Path
from urllib.parse import quote

from psycopg_pool import ConnectionPool

_pool: ConnectionPool | None = None


def _database_url() -> str:
    env = os.environ.get
    return "postgresql://{u}:{p}@{h}:{port}/{n}".format(
        u=quote(env("DB_USER", "loom"), safe=""),
        p=quote(env("DB_PASSWORD", "loom"), safe=""),
        h=env("DB_HOST", "localhost"),
        port=env("DB_PORT", "5432"),
        n=env("DB_NAME", "loom"),
    )


def init_pool() -> ConnectionPool:
    global _pool
    if _pool is None:
        _pool = ConnectionPool(_database_url(), min_size=1, max_size=10, open=True, timeout=30)
        with _pool.connection() as conn:
            # advisory lock so concurrent starters don't race on DDL
            conn.execute("SELECT pg_advisory_xact_lock(4242)")
            conn.execute((Path(__file__).parent / "schema.sql").read_text())
    return _pool


def close_pool() -> None:
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None
