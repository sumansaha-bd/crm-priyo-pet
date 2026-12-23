"""Apply migrations/*.sql in order:  python -m app.migrate"""
import psycopg

from .config import BASE, cfg


def migrate(url=None):
    with psycopg.connect(url or cfg.database_url) as c:
        c.execute("SELECT pg_advisory_xact_lock(715001)")
        c.execute("CREATE TABLE IF NOT EXISTS schema_migrations(name text PRIMARY KEY, applied_at timestamptz DEFAULT now())")
        done = {r[0] for r in c.execute("SELECT name FROM schema_migrations")}
        for f in sorted((BASE / "migrations").glob("*.sql")):
            if f.name not in done:
                c.execute(f.read_text())
                c.execute("INSERT INTO schema_migrations(name) VALUES (%s)", [f.name])
                print("applied", f.name)


if __name__ == "__main__":
    migrate()
