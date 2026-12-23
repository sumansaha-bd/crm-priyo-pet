"""Database backup:  python -m app.backup create | verify [file]"""
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg

from .config import cfg


def _s3():
    import boto3
    return boto3.client("s3", endpoint_url=cfg.s3_endpoint or None,
                        aws_access_key_id=cfg.s3_access_key or None, aws_secret_access_key=cfg.s3_secret_key or None)


def create():
    d = Path(cfg.backup_dir)
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"priyo-{datetime.now():%Y%m%d-%H%M%S}.dump"
    tmp = f.with_suffix(".part")
    subprocess.run(["pg_dump", "--format=custom", "--no-owner", f"--file={tmp}", cfg.direct_url], check=True)
    os.chmod(tmp, 0o600)
    tmp.rename(f)
    cutoff = datetime.now(timezone.utc) - timedelta(days=cfg.backup_keep_days)
    for old in d.glob("priyo-*.dump"):
        if old.stat().st_mtime < cutoff.timestamp():
            old.unlink()
    if cfg.backup_s3_bucket:
        s3 = _s3()
        s3.upload_file(str(f), cfg.backup_s3_bucket, f"backups/{f.name}")
        for page in s3.get_paginator("list_objects_v2").paginate(Bucket=cfg.backup_s3_bucket, Prefix="backups/priyo-"):
            for o in page.get("Contents", []):
                if o["LastModified"] < cutoff:
                    s3.delete_object(Bucket=cfg.backup_s3_bucket, Key=o["Key"])
        copy_files(s3)
    return f


def copy_files(s3):
    """Photos and lab reports kept on this server's disk. Names are unique and never rewritten, so only new ones are sent."""
    if cfg.s3_bucket or cfg.files_in_db:
        return 0  # already in cloud storage, or part of the database backup
    have = {o["Key"] for page in s3.get_paginator("list_objects_v2").paginate(Bucket=cfg.backup_s3_bucket, Prefix="files/") for o in page.get("Contents", [])}
    root, n = Path(cfg.storage_dir), 0
    for p in root.rglob("*"):
        key = f"files/{p.relative_to(root).as_posix()}"
        if p.is_file() and key not in have:
            s3.upload_file(str(p), cfg.backup_s3_bucket, key)
            n += 1
    return n


def verify(path=None):
    """Restore the newest backup into a scratch database, count rows, drop it."""
    f = Path(path) if path else max(Path(cfg.backup_dir).glob("priyo-*.dump"), default=None)
    if not f:
        raise RuntimeError("no backup found")
    name = f"priyo_restore_test_{os.getpid()}"
    url = urlunsplit(urlsplit(cfg.direct_url)._replace(path="/" + name))
    with psycopg.connect(cfg.direct_url, autocommit=True) as c:
        c.execute(f"CREATE DATABASE {name}")
        try:
            subprocess.run(["pg_restore", "--no-owner", "--exit-on-error", f"--dbname={url}", str(f)], check=True)
            with psycopg.connect(url) as r:
                counts = {t: r.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
                          for t in ("users", "clients", "pets", "visits", "invoices", "payments", "audit_logs")}
        finally:
            c.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
    if not counts["users"]:
        raise RuntimeError("restored database has no users")
    return {"file": f.name, "rows": counts}


if __name__ == "__main__":
    print(verify(*sys.argv[2:3]) if sys.argv[1:2] == ["verify"] else create())
