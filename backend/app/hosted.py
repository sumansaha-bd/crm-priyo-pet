"""Entry point for hosts with no shell, such as Vercel.

Applies migrations and creates the first admin on start. If a setting is missing it shows
a page that names it, instead of crashing with an error nobody can read."""
import asyncio
import html
import logging
import os
import secrets

import psycopg

log = logging.getLogger("hosted")
DEMO = "PriyoDemo#2026"  # public in the repository
_app, _lock = None, asyncio.Lock()


def missing():
    e = lambda k: os.environ.get(k, "").strip()
    out = []
    if not e("DATABASE_URL"):
        out.append(("DATABASE_URL", "Vercel → Storage → Create Database → Neon, তারপর এই প্রজেক্টে Connect করুন"))
    if len(e("SECRET_KEY")) < 32:
        out.append(("SECRET_KEY", "কমপক্ষে ৩২ অক্ষরের গোপন লেখা / at least 32 characters"))
    if len(e("CRON_SECRET")) < 16:
        out.append(("CRON_SECRET", "কমপক্ষে ১৬ অক্ষরের গোপন লেখা (প্রতিদিনের রিমাইন্ডারের জন্য) / at least 16 characters"))
    return out


def first_admin():
    """Create the admin from ADMIN_EMAIL and ADMIN_PASSWORD, only while there are no users at all."""
    from .db import session
    from .security import hash_password
    email, pw = os.environ.get("ADMIN_EMAIL", "").strip(), os.environ.get("ADMIN_PASSWORD", "")
    with session() as db:
        db.run("SELECT pg_advisory_xact_lock(715002)")
        if db.val("SELECT count(*) FROM users"):
            first_super(db)
            return []
        out = [] if "@" in email else [("ADMIN_EMAIL", "আপনার লগইন ইমেইল / your sign-in email")]
        if len(pw) < 10 or pw == DEMO:
            out.append(("ADMIN_PASSWORD", "কমপক্ষে ১০ অক্ষর, ডেমো পাসওয়ার্ড নয় / at least 10 characters, not the demo one"))
        if not out:
            db.insert("users", {"name": "Admin", "email": email, "role": "admin", "password_hash": hash_password(pw)})
            first_super(db)
        return out


def first_super(db):
    """Create the super admin from SUPER_ADMIN_EMAIL and SUPER_ADMIN_PASSWORD, only while there is none.
    A mistake here is logged and skipped: it must not take a working clinic offline."""
    from .security import hash_password
    email, pw = os.environ.get("SUPER_ADMIN_EMAIL", "").strip(), os.environ.get("SUPER_ADMIN_PASSWORD", "")
    if not (email or pw) or db.val("SELECT count(*) FROM users WHERE role='superadmin'"):
        return
    if "@" not in email or len(pw) < 10 or pw == DEMO:
        log.warning("super admin not created: SUPER_ADMIN_EMAIL must be an email and SUPER_ADMIN_PASSWORD at least 10 characters")
    elif db.val("SELECT count(*) FROM users WHERE lower(email)=lower(%s) AND deleted_at IS NULL", [email]):
        log.warning("super admin not created: SUPER_ADMIN_EMAIL already belongs to another account")
    else:
        db.insert("users", {"name": "Super Admin", "email": email, "role": "superadmin", "password_hash": hash_password(pw)})


def boot():
    """Returns (app, []) or (None, what is wrong)."""
    todo = missing()
    if todo:
        return None, todo
    try:
        from .config import cfg
        from .migrate import migrate
        migrate(cfg.direct_url)
        todo = first_admin()
        if todo:
            return None, todo
        from .main import app as crm
        return crm, []
    except psycopg.OperationalError:
        log.exception("database connection failed")
        return None, [("DATABASE_URL", "ডেটাবেসে সংযোগ হচ্ছে না। একটু পর রিফ্রেশ করুন / cannot connect to the database")]
    except Exception:
        log.exception("start failed")
        return None, [("Logs", "চালু করা যায়নি; Vercel → Logs-এ কারণ আছে / could not start, see Vercel → Logs")]


def page(todo):
    rows = "".join(f"<li><code>{html.escape(k)}</code> {html.escape(v)}</li>" for k, v in todo)
    keys = [k for k, _ in todo if k in ("SECRET_KEY", "CRON_SECRET")]
    ready = "".join(f"{k}={secrets.token_hex(32)}\n" for k in keys)
    ready = f"<p>এগুলো এখনই তৈরি করা এলোমেলো মান, কপি করে ব্যবহার করতে পারেন (অন্য কাউকে দেবেন না):</p><pre>{ready}</pre>" if ready else ""
    return f"""<!doctype html><html lang="bn"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><meta name="robots" content="noindex"><title>CRM setup</title>
<style>body{{font:16px/1.7 system-ui,sans-serif;max-width:42rem;margin:3rem auto;padding:0 1rem;color:#17322b}}code,pre{{background:#e8f1ee;border-radius:6px;padding:.15rem .4rem}}pre{{padding:1rem;white-space:pre-wrap;word-break:break-all}}li{{margin:.6rem 0}}</style>
<h1>CRM চালু হতে আর একটু বাকি</h1><p>Vercel → Settings → Environment Variables-এ এগুলো ঠিক করুন, তারপর Deployments থেকে <b>Redeploy</b> করুন।</p><ul>{rows}</ul>{ready}</html>"""


async def app(scope, receive, send):
    global _app
    if scope["type"] == "lifespan":
        await receive()
        await send({"type": "lifespan.startup.complete"})
        await receive()
        if _app:
            from .db import pool
            pool.close()
        await send({"type": "lifespan.shutdown.complete"})
        return
    todo = []
    if _app is None:
        async with _lock:
            if _app is None:
                _app, todo = await asyncio.to_thread(boot)
    if _app is not None:
        return await _app(scope, receive, send)
    if scope["type"] != "http":
        return
    await send({"type": "http.response.start", "status": 503, "headers": [
        (b"content-type", b"text/html; charset=utf-8"), (b"cache-control", b"no-store"), (b"x-frame-options", b"DENY"), (b"x-content-type-options", b"nosniff")]})
    await send({"type": "http.response.body", "body": page(todo).encode()})
