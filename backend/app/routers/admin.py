"""Messages, webhooks, users, settings, audit log."""
import hashlib
import hmac
import json
from datetime import date, time
from decimal import Decimal
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, File, Request, UploadFile
from fastapi.responses import PlainTextResponse
from psycopg.errors import UniqueViolation
from pydantic import Field

from .. import gateways, messaging, storage
from ..config import cfg
from ..db import session
from ..errors import fail
from ..security import Ctx, hash_password, need
from ..util import Email, In, Num, Req, Text
from .auth import strong

r = APIRouter()


# ---------- messages ----------
class SendIn(In):
    client_id: int
    text: Req
    channel: Literal["whatsapp", "email", "sms"] | None = None


@r.get("/messages", tags=["messages"])
def messages(status: str = "", page: int = 1, c: Ctx = need("message.send")):
    return {"dry_run": cfg.messaging_dry_run, "rows": c.db.all("""SELECT m.*, c.name client_name FROM messages m LEFT JOIN clients c ON c.id=m.client_id
        WHERE (%s='' OR m.status=%s) ORDER BY m.id DESC LIMIT 50 OFFSET %s""", [status, status, (max(page, 1) - 1) * 50])}


@r.post("/messages", tags=["messages"])
def send(b: SendIn, c: Ctx = need("message.send")):
    cl = c.db.get("clients", b.client_id)
    if not cl["opt_in"]:
        fail(409, "This client has not agreed to receive messages", "এই ক্লায়েন্টের মেসেজ পাওয়ার সম্মতি নেই")
    return messaging.queue(c.db, cl, "custom", {"text": b.text}, channel=b.channel) or fail(422, "The client has no address for this channel", "এই চ্যানেলে ক্লায়েন্টের ঠিকানা নেই")


@r.get("/webhooks/whatsapp", tags=["webhooks"])
def wa_verify(req: Request):
    q = req.query_params
    if cfg.wa_verify_token and hmac.compare_digest(q.get("hub.verify_token", "").encode(), cfg.wa_verify_token.encode()):
        return PlainTextResponse(q.get("hub.challenge", ""))
    fail(403, "Forbidden")


@r.post("/webhooks/whatsapp", tags=["webhooks"])
async def wa_event(req: Request):
    """Delivery status (a failure triggers the fallback channel) and incoming STOP."""
    body = await req.body()
    sig = "sha256=" + hmac.new(cfg.wa_app_secret.encode(), body, hashlib.sha256).hexdigest()
    if not cfg.wa_app_secret or not hmac.compare_digest(sig.encode(), req.headers.get("x-hub-signature-256", "").encode()):
        fail(403, "Bad signature")
    from starlette.concurrency import run_in_threadpool
    await run_in_threadpool(handle_wa, json.loads(body))
    return {"ok": True}


def handle_wa(data):
    with session() as db:
        for ch in (ch for e in data.get("entry", []) for ch in e.get("changes", [])):
            v = ch.get("value", {})
            for m in v.get("messages", []):
                messaging.inbound(db, m.get("from", ""), (m.get("text") or m.get("button") or {}).get("body") or (m.get("button") or {}).get("text"))
            for s in v.get("statuses", []):
                m = db.one("SELECT id FROM messages WHERE provider_id=%s", [s.get("id")])
                if not m:
                    continue
                if s["status"] == "failed":
                    messaging.failed(db, m["id"], json.dumps(s.get("errors", ""))[:500])
                elif s["status"] in ("delivered", "read"):
                    db.run("UPDATE messages SET status=%s WHERE id=%s AND status IN ('sent','delivered')", [s["status"], m["id"]])


@r.post("/webhooks/sms", tags=["webhooks"])
async def sms_inbound(req: Request, token: str = ""):
    """Reply-SMS callback: form fields `from` and `text`."""
    if not cfg.sms_inbound_token or not hmac.compare_digest(token.encode(), cfg.sms_inbound_token.encode()):
        fail(403, "Forbidden")
    f = await req.form()
    from starlette.concurrency import run_in_threadpool

    def go():
        with session() as db:
            messaging.inbound(db, str(f.get("from", "")), str(f.get("text", "")))
    await run_in_threadpool(go)
    return {"ok": True}


# ---------- users ----------
class UserIn(In):
    name: Req
    email: Email
    role: Literal["doctor", "reception", "manager", "admin", "superadmin"]
    phone: Text = None
    registration_no: Text = None
    commission_rate: Num = Field(Decimal(0), le=100)
    branch_id: int | None = None
    is_active: bool = True
    password: Text = None
    reset_2fa: bool = False


USER_COLS = "id, name, email, role, phone, registration_no, commission_rate, branch_id, is_active, totp_enabled, created_at"


TOP = ("admin", "superadmin")


def only_super(c, *roles):
    if set(roles) & set(TOP) and c.user["role"] != "superadmin":
        fail(403, "Only the super admin can manage admin accounts", "অ্যাডমিন অ্যাকাউন্ট শুধু সুপার অ্যাডমিন বদলাতে পারেন")


@r.get("/users", tags=["users"])
def users(c: Ctx = need("user.manage")):
    return c.db.all(f"SELECT {USER_COLS} FROM users WHERE deleted_at IS NULL ORDER BY is_active DESC, name")


@r.post("/users", tags=["users"])
def add_user(b: UserIn, c: Ctx = need("user.manage")):
    only_super(c, b.role)
    strong(b.password or "")
    if b.branch_id:
        c.db.get("branches", b.branch_id)
    try:
        u = c.db.insert("users", {**b.model_dump(exclude={"password", "reset_2fa"}), "password_hash": hash_password(b.password)})
    except UniqueViolation:
        fail(409, "This email is already used", "এই ইমেইল আগেই ব্যবহার হয়েছে")
    return {"id": u["id"]}


@r.put("/users/{id}", tags=["users"])
def edit_user(id: int, b: UserIn, c: Ctx = need("user.manage")):
    old = c.db.get("users", id, lock=True)
    if id != c.user["id"]:
        only_super(c, old["role"], b.role)
    elif b.role != old["role"] or not b.is_active:
        fail(409, "You cannot remove your own admin access", "নিজের অ্যাডমিন অ্যাক্সেস সরানো যাবে না")
    if b.branch_id:
        c.db.get("branches", b.branch_id)
    d = b.model_dump(exclude={"password", "reset_2fa"})
    if b.password:
        strong(b.password)
        d["password_hash"] = hash_password(b.password)
    if b.reset_2fa:
        d |= {"totp_enabled": False, "totp_secret": None}
    if b.password or b.reset_2fa or not b.is_active or b.role != old["role"]:
        d["token_version"] = old["token_version"] + 1  # signs the user out everywhere
    try:
        c.db.update("users", id, d)
    except UniqueViolation:
        fail(409, "This email is already used", "এই ইমেইল আগেই ব্যবহার হয়েছে")
    return {"id": id}


# ---------- branches ----------
class BranchIn(In):
    name: Req
    name_bn: Text = None
    address: Text = None
    phone: Text = None
    is_active: bool = True


@r.get("/branches", tags=["branches"])
def branches(c: Ctx = need("branch.manage")):
    return c.db.all("""SELECT b.*, (SELECT count(*) FROM users u WHERE coalesce(u.branch_id, (SELECT min(id) FROM branches WHERE is_active AND deleted_at IS NULL))=b.id AND u.is_active AND u.deleted_at IS NULL) staff
                       FROM branches b WHERE deleted_at IS NULL ORDER BY id""")


@r.post("/branches", tags=["branches"])
def add_branch(b: BranchIn, c: Ctx = need("branch.manage")):
    return c.db.insert("branches", b.model_dump())


@r.put("/branches/{id}", tags=["branches"])
def edit_branch(id: int, b: BranchIn, c: Ctx = need("branch.manage")):
    c.db.get("branches", id)
    if not b.is_active:
        c.db.run("SELECT id FROM branches FOR UPDATE")
        if not c.db.val("SELECT count(*) FROM branches WHERE is_active AND deleted_at IS NULL AND id<>%s", [id]):
            fail(409, "At least one branch must stay open", "অন্তত একটি শাখা চালু থাকতে হবে")
        if c.db.val("SELECT coalesce(sum(quantity),0) FROM stock_batches WHERE branch_id=%s AND deleted_at IS NULL", [id]):
            fail(409, "Move this branch's stock first", "আগে এই শাখার স্টক অন্য শাখায় সরান")
        if c.db.val("SELECT count(*) FROM payments WHERE branch_id=%s AND method='cash' AND closing_id IS NULL", [id]):
            fail(409, "Close this branch's cash first", "আগে এই শাখার ক্যাশ ক্লোজ করুন")
    return c.db.update("branches", id, b.model_dump())


# ---------- settings ----------
class Tpl(In):
    key: Req
    body: Text
    wa_template: Text = None
    wa_language: Req = "bn"


class SettingsIn(In):
    values: dict[str, str]
    templates: list[Tpl] = []


EDITABLE = {"clinic_name", "clinic_name_bn", "clinic_address", "clinic_phone", "clinic_email", "open_time", "close_time", "slot_minutes", "fallback_order", "manager_email", "expiry_alert_days",
            "loyalty_earn_taka", "loyalty_point_value", "portal_enabled"}


@r.get("/settings/public", tags=["settings"])
def public_settings(c: Ctx = need("client.read")):
    s = c.db.settings()
    return {k: s[k] for k in ("clinic_name", "clinic_name_bn", "open_time", "close_time", "slot_minutes")} | {
        "today": c.db.val("SELECT current_date"), "branch_id": c.branch, "branches": c.db.all("SELECT id, name, name_bn, address, phone FROM branches WHERE is_active AND deleted_at IS NULL ORDER BY id"),
        "gateways": gateways.available()}


@r.get("/settings", tags=["settings"])
def get_settings(c: Ctx = need("settings.write")):
    s = c.db.settings()
    files = sorted(Path(cfg.backup_dir).glob("priyo-*.dump"), reverse=True)
    return {"values": {k: s.get(k, "") for k in sorted(EDITABLE)}, "logo_url": storage.url(s.get("logo")),
            "templates": c.db.all("SELECT key, body, wa_template, wa_language FROM message_templates ORDER BY id"),
            "integrations": {"dry_run": cfg.messaging_dry_run, "whatsapp": bool(cfg.wa_token and cfg.wa_phone_number_id), "email": bool(cfg.smtp_host), "sms": bool(cfg.sms_url),
                             "file_storage": "s3" if cfg.s3_bucket else "local", "backup_cloud": bool(cfg.backup_s3_bucket), "gateways": gateways.available()},
            "backups": [{"name": f.name, "size": f.stat().st_size} for f in files[:10]]}


@r.put("/settings", tags=["settings"])
def put_settings(b: SettingsIn, c: Ctx = need("settings.write")):
    v = b.values
    if set(v) - EDITABLE:
        fail(422, "Unknown setting", "অজানা সেটিং")
    for k in ("slot_minutes", "expiry_alert_days"):
        if k in v and not (v[k].isascii() and v[k].isdigit() and 5 <= int(v[k]) <= 365):
            fail(422, f"{k}: enter a number from 5 to 365", "৫ থেকে ৩৬৫ এর মধ্যে সংখ্যা দিন")
    for k in ("loyalty_earn_taka", "loyalty_point_value"):
        if k in v:
            try:
                ok = 0 <= Decimal(v[k]) <= 100000
            except ArithmeticError:
                ok = False
            if not ok or (k == "loyalty_point_value" and Decimal(v[k]) < Decimal("0.01")):
                fail(422, "Enter a valid amount for loyalty points", "লয়্যালটি পয়েন্টের সঠিক পরিমাণ দিন")
    if v.get("portal_enabled", "1") not in ("0", "1"):
        fail(422, "Unknown setting", "অজানা সেটিং")
    for k in ("open_time", "close_time"):
        try:
            k in v and time.fromisoformat(v[k])
        except ValueError:
            fail(422, "Time is not valid", "সময় সঠিক নয়")
    for k, x in v.items():
        c.db.run("UPDATE settings SET value=%s WHERE key=%s", [x.strip(), k])
    for t in b.templates:
        if not t.body:
            fail(422, "Message text is required", "মেসেজের লেখা দিন")
        c.db.run("UPDATE message_templates SET body=%s, wa_template=%s, wa_language=%s WHERE key=%s", [t.body, t.wa_template, t.wa_language, t.key])
    return {"ok": True}


@r.post("/settings/logo", tags=["settings"])
def logo(file: UploadFile = File(), c: Ctx = need("settings.write")):
    key = storage.save(file, "clinic")
    c.db.run("UPDATE settings SET value=%s WHERE key='logo'", [key])
    return {"url": storage.url(key)}


@r.post("/settings/backup", tags=["settings"])
def backup_now(c: Ctx = need("settings.write")):
    from ..backup import create
    return {"file": create().name}


# ---------- audit ----------
@r.get("/audit", tags=["audit"])
def audit(table: str = "", user_id: int | None = None, action: str = "", day: date | None = None, before: int | None = None, c: Ctx = need("audit.read")):
    return {"rows": c.db.all("""SELECT a.*, u.name user_name FROM audit_logs a LEFT JOIN users u ON u.id=a.user_id WHERE (%(t)s='' OR table_name=%(t)s) AND (%(u)s::bigint IS NULL OR user_id=%(u)s)
        AND (%(a)s='' OR action=%(a)s) AND (%(d)s::date IS NULL OR (a.created_at>=%(d)s::date AND a.created_at<%(d)s::date+1)) AND (%(b)s::bigint IS NULL OR a.id<%(b)s)
        ORDER BY a.id DESC LIMIT 50""", {"t": table, "u": user_id, "a": action, "d": day, "b": before}),
            "tables": [x["tablename"] for x in c.db.all("SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename NOT IN ('audit_logs','schema_migrations') ORDER BY 1")]}
