"""Thin SQL helper. One request = one transaction = one audited user."""
from contextlib import contextmanager

from psycopg import sql
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .config import cfg

# A serverless instance may be paused between requests, so it keeps no idle connections and tests one before use.
# Prepared statements are off there because a transaction pooler moves each transaction to another connection.
pool = ConnectionPool(cfg.database_url, min_size=0 if cfg.hosted else 1, max_size=15, open=False, max_idle=60 if cfg.hosted else 600,
                      check=ConnectionPool.check_connection if cfg.hosted else None,
                      kwargs={"row_factory": dict_row, **({"prepare_threshold": None} if cfg.hosted else {})})


class DB:
    def __init__(self, conn):
        self.conn = conn
        self.after_commit = []

    def all(self, q, p=None):
        return self.conn.execute(q, p).fetchall()

    def one(self, q, p=None):
        return self.conn.execute(q, p).fetchone()

    def val(self, q, p=None):
        r = self.one(q, p)
        return next(iter(r.values())) if r else None

    def run(self, q, p=None):
        return self.conn.execute(q, p).rowcount

    def insert(self, table, data):
        q = sql.SQL("INSERT INTO {} ({}) VALUES ({}) RETURNING *").format(
            sql.Identifier(table), sql.SQL(",").join(map(sql.Identifier, data)),
            sql.SQL(",").join(sql.Placeholder() * len(data)))
        return self.one(q, list(data.values()))

    def update(self, table, id, data):
        q = sql.SQL("UPDATE {} SET {} WHERE id=%s AND deleted_at IS NULL RETURNING *").format(
            sql.Identifier(table),
            sql.SQL(",").join(sql.SQL("{}=%s").format(sql.Identifier(k)) for k in data))
        return self.one(q, [*data.values(), id])

    def get(self, table, id, lock=False):
        from .errors import fail
        q = sql.SQL("SELECT * FROM {} WHERE id=%s AND deleted_at IS NULL" + (" FOR UPDATE" if lock else "")).format(sql.Identifier(table))
        return self.one(q, [id]) or fail(404, f"{table} #{id} not found", "রেকর্ডটি পাওয়া যায়নি")

    def set_user(self, uid):
        self.run("SELECT set_config('app.user_id', %s, true)", [str(uid or "")])

    def set_branch(self, id):
        """None = every branch. Views and column defaults read this."""
        self.run("SELECT set_config('app.branch_id', %s, true)", [str(id or "")])

    def settings(self):
        return {r["key"]: r["value"] for r in self.all("SELECT key, value FROM settings")}


@contextmanager
def session(user_id=None):
    """Commit on success, roll back on error, then run after-commit hooks."""
    if pool.closed:
        pool.open()
    with pool.connection() as conn:
        db = DB(conn)
        db.set_user(user_id)
        yield db
    for fn in db.after_commit:
        fn()
