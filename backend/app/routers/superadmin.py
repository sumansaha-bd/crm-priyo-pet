"""Super admin panel: every account, sign-in history, all branches at a glance."""
from fastapi import APIRouter

from .. import gateways
from ..config import cfg
from ..errors import fail
from ..security import PERMS, ROLES, Ctx, can, need

r = APIRouter(prefix="/super", tags=["super admin"])


@r.get("/overview")
def overview(c: Ctx = need("super.manage")):
    db = c.db
    db.set_branch(None)  # all branches, whatever the branch picker says
    return {
        "users": db.all("""SELECT u.id, u.name, u.email, u.role, u.phone, u.registration_no, u.commission_rate, u.branch_id, u.is_active, u.totp_enabled, u.created_at,
              coalesce(u.locked_until>now(), false) locked, (SELECT max(created_at) FROM sign_ins s WHERE s.user_id=u.id AND ok) last_sign_in
            FROM users u WHERE deleted_at IS NULL ORDER BY is_active DESC, array_position(%s, role), name""", [ROLES[::-1]]),
        "branches": db.all("""SELECT b.id, b.name, b.name_bn, b.is_active,
              (SELECT coalesce(sum(amount),0) FROM sales_lines l WHERE l.branch_id=b.id AND day=current_date) today,
              (SELECT coalesce(sum(amount),0) FROM sales_lines l WHERE l.branch_id=b.id AND day>=date_trunc('month',current_date)) AS month,
              (SELECT coalesce(sum(total-returned-paid),0) FROM invoices i WHERE i.branch_id=b.id) due,
              (SELECT count(*) FROM appointments a WHERE a.branch_id=b.id AND a.deleted_at IS NULL AND starts_at>=current_date AND starts_at<current_date+1) appointments
            FROM branches b WHERE deleted_at IS NULL ORDER BY id"""),
        "totals": db.one("""SELECT (SELECT count(*) FROM clients WHERE deleted_at IS NULL) clients, (SELECT count(*) FROM pets WHERE deleted_at IS NULL) pets,
              (SELECT count(*) FROM invoices) invoices, (SELECT count(*) FROM sign_ins WHERE NOT ok AND created_at>now()-interval '1 day') failed_sign_ins,
              pg_database_size(current_database()) db_bytes"""),
        "services": {"whatsapp": bool(cfg.wa_token and cfg.wa_phone_number_id), "sms": bool(cfg.sms_url), "email": bool(cfg.smtp_host),
                     "payment": bool(gateways.available()), "backup": bool(cfg.backup_s3_bucket) or not cfg.hosted},
        "access": {p: [x for x in ROLES if can({"role": x}, p)] for p in PERMS},
    }


@r.get("/sign-ins")
def sign_ins(user_id: int | None = None, failed: bool = False, before: int | None = None, c: Ctx = need("super.manage")):
    return c.db.all("""SELECT s.*, u.name, u.email FROM sign_ins s JOIN users u ON u.id=s.user_id WHERE (%(u)s::bigint IS NULL OR s.user_id=%(u)s)
        AND (NOT %(f)s OR NOT ok) AND (%(b)s::bigint IS NULL OR s.id<%(b)s) ORDER BY s.id DESC LIMIT 50""", {"u": user_id, "f": failed, "b": before})


@r.post("/users/{id}/sign-out")
def sign_out(id: int, c: Ctx = need("super.manage")):
    if id == c.user["id"]:
        fail(409, "Use the sign out button for your own account", "নিজের জন্য লগআউট বাটন ব্যবহার করুন")
    u = c.db.get("users", id, lock=True)
    c.db.update("users", id, {"token_version": u["token_version"] + 1})
    return {"ok": True}


@r.post("/users/{id}/unlock")
def unlock(id: int, c: Ctx = need("super.manage")):
    c.db.get("users", id, lock=True)
    c.db.update("users", id, {"locked_until": None, "failed_logins": 0})
    return {"ok": True}


@r.post("/sign-out-all")
def sign_out_all(c: Ctx = need("super.manage")):
    return {"count": c.db.run("UPDATE users SET token_version=token_version+1 WHERE id<>%s AND deleted_at IS NULL", [c.user["id"]])}
