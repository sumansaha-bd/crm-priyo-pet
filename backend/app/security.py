"""Login sessions, RBAC, signed links."""
import hashlib
import hmac
import time
from dataclasses import dataclass

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error, InvalidHashError
from fastapi import Depends, Request

from .config import cfg
from .db import DB, session
from .errors import fail

COOKIE = "priyo_session"
BRANCH_COOKIE = "priyo_branch"  # a preference, not a permission: checked against the role on every request
_ph = PasswordHasher()
DUMMY_HASH = _ph.hash("not-a-real-password")

ALL = {"doctor", "reception", "manager", "admin"}
ROLES = ["reception", "doctor", "manager", "admin", "superadmin"]
# The whole access policy lives here. The server checks it on every request. A super admin may do everything.
PERMS = {
    "client.read": ALL,
    "client.write": {"reception", "manager", "admin"},
    "pet.write": {"reception", "doctor", "manager", "admin"},
    "appointment.write": {"reception", "manager", "admin"},
    "appointment.status": {"reception", "doctor", "manager", "admin"},
    "clinical.read": ALL,
    "clinical.write": {"doctor", "admin"},
    "protocol.write": {"manager", "admin"},
    "product.read": ALL,
    "cost.read": {"manager", "admin"},
    "inventory.write": {"manager", "admin"},
    "care.read": ALL,
    "care.write": {"reception", "manager", "admin"},
    "plan.write": {"manager", "admin"},
    "branch.manage": {"admin"},
    "invoice.read": {"reception", "manager", "admin"},
    "invoice.write": {"reception", "admin"},
    "cash.close": {"reception", "admin"},
    "cash.read": {"reception", "manager", "admin"},
    "message.send": {"reception", "manager", "admin"},
    "report.read": {"manager", "admin"},
    "user.manage": {"admin"},
    "settings.write": {"admin"},
    "audit.read": {"admin"},
    "super.manage": set(),
}


def can(user, perm):
    return user["role"] == "superadmin" or user["role"] in PERMS[perm]


def hash_password(p):
    return _ph.hash(p)


def check_password(h, p):
    try:
        return _ph.verify(h, p)
    except (Argon2Error, InvalidHashError):
        return False


def make_token(user):
    return jwt.encode({"sub": str(user["id"]), "v": user["token_version"],
                       "exp": int(time.time()) + cfg.session_hours * 3600}, cfg.secret_key, "HS256")


def sign(*parts):
    return hmac.new(cfg.secret_key.encode(), "|".join(map(str, parts)).encode(), hashlib.sha256).hexdigest()


def choose_branch(db, u, request):
    """Staff work in their own branch. Managers and admins may switch; "all" is only for the dashboard and reports."""
    rows = db.all("SELECT id FROM branches WHERE is_active AND deleted_at IS NULL ORDER BY id")
    ids = [r["id"] for r in rows]
    b = u["branch_id"] if u["branch_id"] in ids else ids[0]
    pick = request.cookies.get(BRANCH_COOKIE, "")
    if u["role"] in ("manager", "admin", "superadmin"):
        if pick == "all" and request.url.path.startswith(("/api/dashboard", "/api/reports/")):
            return None
        if pick.isascii() and pick.isdigit() and int(pick) in ids:
            return int(pick)
    return b


def needs_enroll(user):
    return user["role"] in ("admin", "superadmin") and cfg.require_admin_2fa and not user["totp_enabled"]


def authenticate(db, request: Request):
    try:
        claims = jwt.decode(request.cookies.get(COOKIE, ""), cfg.secret_key, ["HS256"])
    except jwt.PyJWTError:
        fail(401, "Please sign in", "অনুগ্রহ করে লগইন করুন")
    u = db.one("SELECT * FROM users WHERE id=%s AND is_active AND deleted_at IS NULL", [int(claims["sub"])])
    if not u or u["token_version"] != claims["v"]:
        fail(401, "Please sign in", "অনুগ্রহ করে লগইন করুন")
    return u


@dataclass
class Ctx:
    db: DB
    user: dict
    branch: int | None = None

    def can(self, perm):
        return can(self.user, perm)


def need(perm=None):
    """FastAPI dependency: signed-in user holding `perm`, inside one transaction."""
    def dep(request: Request):
        with session() as db:
            u = authenticate(db, request)
            if perm:
                if needs_enroll(u):
                    fail(403, "Set up two-step verification first", "আগে ২-ধাপ যাচাই চালু করুন", code="enroll_2fa")
                if not can(u, perm):
                    fail(403, "You do not have access to this", "এই কাজের অনুমতি আপনার নেই")
            db.set_user(u["id"])
            branch = choose_branch(db, u, request)
            db.set_branch(branch)
            yield Ctx(db, u, branch)
    # scope="function": commit happens before the response is sent
    return Depends(dep, scope="function")
