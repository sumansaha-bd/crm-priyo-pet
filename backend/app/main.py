import hmac
import logging
import mimetypes
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from psycopg import errors as pgerr

from . import pdf, storage
from .config import cfg
from .db import pool, session
from .errors import fail
from .routers import admin, auth, billing, care, clients, clinic, inventory, loyalty, pay, portal, reports, rx, superadmin
from .security import sign

logging.basicConfig(level=logging.INFO)
if cfg.sentry_dsn:
    import sentry_sdk
    sentry_sdk.init(cfg.sentry_dsn, environment=cfg.env, send_default_pii=False)


@asynccontextmanager
async def life(_):
    if pool.closed:
        pool.open()
    yield
    pool.close()


app = FastAPI(title="Priyo Pet & Vet Care CRM API", version="2.0.0", docs_url="/api/docs", redoc_url=None, openapi_url="/api/openapi.json", lifespan=life)


@app.middleware("http")
async def headers(req: Request, call_next):
    res = await call_next(req)
    res.headers["X-Content-Type-Options"] = "nosniff"
    res.headers["X-Frame-Options"] = "SAMEORIGIN"
    res.headers["Referrer-Policy"] = "same-origin"
    if req.url.path.startswith("/api/") and "cache-control" not in res.headers:
        res.headers["Cache-Control"] = "no-store"
    return res


def problem(status, en, bn, **x):
    return JSONResponse({"detail": {"en": en, "bn": bn, **x}}, status)


@app.exception_handler(RequestValidationError)
async def invalid(_, e):
    # never echo the input back: it can hold a password
    fields = [{"field": ".".join(str(p) for p in x["loc"] if p != "body"), "msg": x["msg"]} for x in e.errors()]
    first = fields[0] if fields else {"field": "", "msg": ""}
    return problem(422, f"{first['field']}: {first['msg']}", f"তথ্য সঠিক নয়: {first['field']}", fields=fields)


@app.exception_handler(pgerr.IntegrityError)
async def integrity(_, e):
    logging.warning("integrity error: %s", e.diag.message_primary)
    if isinstance(e, pgerr.ExclusionViolation):
        return problem(409, "This slot is already booked", "এই স্লটটি আগেই বুক করা হয়েছে")
    if isinstance(e, pgerr.UniqueViolation):
        return problem(409, "This record already exists", "এই তথ্য আগেই আছে")
    if isinstance(e, pgerr.RestrictViolation):
        return problem(409, "This record is final and cannot be changed", "এই রেকর্ড চূড়ান্ত, বদলানো যাবে না")
    return problem(422, "The data is not valid", "তথ্য সঠিক নয়")


for m in (auth, clients, clinic, rx, inventory, billing, care, loyalty, portal, pay, reports, admin, superadmin):
    app.include_router(m.r, prefix="/api")


@app.get("/api/health", tags=["system"])
def health():
    with session() as db:
        db.val("SELECT 1")
    return {"ok": True}


@app.get("/api/files/{key:path}", tags=["system"])
def file(key: str, exp: int, sig: str):
    if exp < time.time() or not hmac.compare_digest(sig.encode(), sign("file", key, exp).encode()):
        fail(403, "This link has expired", "লিংকের মেয়াদ শেষ")
    p = Path(cfg.storage_dir) / key
    try:
        data = storage.read(key)
    except FileNotFoundError:
        fail(404, "File not found", "ফাইল পাওয়া যায়নি")
    return Response(data, media_type=storage.TYPES.get(p.suffix[1:], "application/octet-stream"),
                        headers={"Cache-Control": "private, max-age=300", "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox"} if p.suffix != ".pdf" else {"Cache-Control": "private, max-age=300"})


@app.get("/api/cron/daily", tags=["system"])
def cron_daily(req: Request):
    """Called once a day by the host's scheduler, in place of the Celery worker."""
    if not cfg.cron_secret or not hmac.compare_digest(req.headers.get("authorization", "").encode(), f"Bearer {cfg.cron_secret}".encode()):
        fail(401, "Not allowed", "অনুমতি নেই")
    from . import tasks
    jobs = {"unsent": tasks.sweep, "reminders": tasks.send_reminders, "stock": tasks.email_stock_alerts, "payments": tasks.check_payments}
    if cfg.backup_s3_bucket:
        jobs["backup"] = tasks.backup
    done = {}
    for name, job in jobs.items():  # one failure must not stop the others
        try:
            job()
            done[name] = True
        except Exception:
            logging.exception("daily job %s failed", name)
            done[name] = False
    return JSONResponse(done, 200 if all(done.values()) else 500)


@app.get("/verify/{kind}/{h}", response_class=HTMLResponse, tags=["system"])
def verify(kind: str, h: str):
    with session() as db:
        html, status = pdf.verify_page(db, kind, h)
    return HTMLResponse(html, status)


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str):
    """Serve the built frontend; unknown paths go to the single-page app."""
    if path.startswith("api/"):
        fail(404, "Not found", "পাওয়া যায়নি")
    root = Path(cfg.static_dir).resolve()
    f = (root / path).resolve()
    if path and f.is_file() and f.is_relative_to(root):
        cache = "public, max-age=31536000, immutable" if path.startswith("assets/") else "no-cache"
        return FileResponse(f, media_type="application/manifest+json" if f.suffix == ".webmanifest" else mimetypes.guess_type(f.name)[0], headers={"Cache-Control": cache})
    if not (root / "index.html").is_file():
        raise HTTPException(404, "Frontend is not built")
    return FileResponse(root / "index.html", headers={"Cache-Control": "no-cache"})
