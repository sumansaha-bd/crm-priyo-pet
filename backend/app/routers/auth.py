import time

import pyotp
import redis
from fastapi import APIRouter, Request, Response

from ..config import cfg
from ..db import session
from ..errors import fail
from ..security import (COOKIE, DUMMY_HASH, PERMS, Ctx, can, check_password, hash_password, make_token, need, needs_enroll)
from ..util import In, Req

r = APIRouter(prefix="/auth", tags=["auth"])
MAX_FAILS, LOCK_MIN, IP_LIMIT = 5, 15, 30
_redis = None if cfg.hosted else redis.Redis.from_url(cfg.redis_url, socket_connect_timeout=1, socket_timeout=1)


class Login(In):
    email: Req
    password: Req
    code: str = ""


class Code(In):
    code: Req


class ChangePw(In):
    current: Req
    new: Req


def ip_blocked(ip):
    """Per-address limit on top of the per-account lock. If Redis is down the account lock still applies."""
    if not _redis:
        return False
    try:
        k = f"login:{ip}:{int(time.time() // 900)}"
        n = _redis.incr(k)
        _redis.expire(k, 900)
        return n > IP_LIMIT
    except redis.RedisError:
        return False


def strong(p):
    if len(p) < 10:
        fail(422, "Use at least 10 characters", "পাসওয়ার্ড কমপক্ষে ১০ অক্ষরের দিন")


def use_code(db, u, code, secret=None):
    """Each 6-digit code works once."""
    t, step = pyotp.TOTP(secret or u["totp_secret"]), int(time.time()) // 30
    for s in (step, step - 1, step + 1):
        if s > u["totp_last_step"] and pyotp.utils.strings_equal(t.at(s * 30), code.replace(" ", "")):
            return db.run("UPDATE users SET totp_last_step=%s WHERE id=%s AND totp_last_step<%s", [s, u["id"], s]) == 1
    return False


def me_view(u):
    return {k: u[k] for k in ("id", "name", "email", "role", "totp_enabled")} | {
        "perms": [p for p in PERMS if can(u, p)], "must_enroll_2fa": needs_enroll(u)}


def set_cookie(res, u):
    res.set_cookie(COOKIE, make_token(u), httponly=True, samesite="strict", secure=not cfg.dev, max_age=cfg.session_hours * 3600, path="/")


@r.post("/login")
def login(b: Login, req: Request, res: Response):
    if ip_blocked(req.client.host if req.client else "?"):
        fail(429, "Too many attempts. Try again in 15 minutes", "অনেকবার চেষ্টা হয়েছে। ১৫ মিনিট পর আবার চেষ্টা করুন")
    err = None
    with session() as db:  # failures must be committed, so errors are raised after this block
        u = db.one("SELECT * FROM users WHERE lower(email)=lower(%s) AND is_active AND deleted_at IS NULL FOR UPDATE", [b.email])
        locked = u and u["locked_until"] and db.val("SELECT %s > now()", [u["locked_until"]])
        ok = check_password(u["password_hash"] if u else DUMMY_HASH, b.password)
        if locked:
            err = (429, "Account locked. Try again in 15 minutes", "অ্যাকাউন্ট সাময়িকভাবে বন্ধ। ১৫ মিনিট পর চেষ্টা করুন", {})
        elif u and ok and u["totp_enabled"] and not b.code:
            return {"need_code": True}
        elif not u or not ok or (u["totp_enabled"] and not use_code(db, u, b.code)):
            if u:
                n = u["failed_logins"] + 1
                db.run("UPDATE users SET failed_logins=%s, locked_until=CASE WHEN %s THEN now()+make_interval(mins=>%s) END WHERE id=%s",
                       [0 if n >= MAX_FAILS else n, n >= MAX_FAILS, LOCK_MIN, u["id"]])
            err = (401, "Wrong email, password or code", "ইমেইল, পাসওয়ার্ড বা কোড ভুল", {})
        else:
            db.run("UPDATE users SET failed_logins=0, locked_until=NULL WHERE id=%s", [u["id"]])
        if u and not locked:  # attempts on a locked account are not logged, so nobody can flood the history
            db.run("INSERT INTO sign_ins(user_id, ok, ip, device) VALUES (%s,%s,%s,%s)",
                   [u["id"], not err, req.client.host if req.client else None, req.headers.get("user-agent", "")[:300]])
    if err:
        fail(*err[:3])
    set_cookie(res, u)
    return me_view(u)


@r.post("/logout")
def logout(res: Response):
    res.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@r.get("/me")
def me(c: Ctx = need()):
    return me_view(c.user)


@r.post("/2fa/setup")
def setup_2fa(c: Ctx = need()):
    if c.user["totp_enabled"]:
        fail(409, "Already enabled", "আগেই চালু আছে")
    import segno
    s = pyotp.random_base32()
    c.db.update("users", c.user["id"], {"totp_secret": s})
    uri = pyotp.TOTP(s).provisioning_uri(c.user["email"], issuer_name="Priyo Pet CRM")
    return {"secret": s, "qr": segno.make(uri).svg_data_uri(scale=5)}


@r.post("/2fa/enable")
def enable_2fa(b: Code, c: Ctx = need()):
    if c.user["totp_enabled"] or not c.user["totp_secret"] or not use_code(c.db, c.user, b.code):
        fail(422, "Wrong code", "কোডটি সঠিক নয়")
    return me_view(c.db.update("users", c.user["id"], {"totp_enabled": True}))


@r.post("/password")
def change_password(b: ChangePw, res: Response, c: Ctx = need()):
    if not check_password(c.user["password_hash"], b.current):
        fail(422, "Current password is wrong", "বর্তমান পাসওয়ার্ড ভুল")
    strong(b.new)
    set_cookie(res, c.db.update("users", c.user["id"], {"password_hash": hash_password(b.new), "token_version": c.user["token_version"] + 1}))
    return {"ok": True}
