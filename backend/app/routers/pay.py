"""Online payment of an invoice. The invoice's QR code hash is the customer's key to it."""
import logging
import secrets
from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse
from starlette.concurrency import run_in_threadpool

from .. import gateways
from ..config import cfg
from ..db import session
from ..errors import fail
from ..security import Ctx, need
from ..util import In, Text
from .billing import settle

r = APIRouter(tags=["online payment"])
log = logging.getLogger("payments")


class PayStart(In):
    gateway: Literal["sslcommerz", "bkash", "nagad"]


class Resolve(In):
    note: Text


@r.get("/pay/{h}")
def look(h: str):
    with session() as db:
        i = db.one("""SELECT i.invoice_no, i.invoice_date, i.total, i.returned, i.paid, i.total-i.returned-i.paid due, i.status, p.name pet FROM invoices i LEFT JOIN pets p ON p.id=i.pet_id
                      WHERE i.qr_hash=%s AND i.deleted_at IS NULL""", [h]) or fail(404, "Invoice not found", "ইনভয়েস পাওয়া যায়নি")
        s = db.settings()
        i["checking"] = bool(db.val("""SELECT count(*) FROM online_payments o JOIN invoices i ON i.id=o.invoice_id WHERE i.qr_hash=%s AND (o.status='review' OR (o.status='initiated' AND o.note IS NOT NULL))""", [h]))
    return {**i, "gateways": gateways.available(), "clinic_name": s["clinic_name"], "clinic_name_bn": s["clinic_name_bn"], "clinic_phone": s["clinic_phone"]}


@r.post("/pay/{h}")
def start(h: str, b: PayStart, req: Request):
    if b.gateway not in gateways.available():
        fail(409, "This payment method is not available", "এই পেমেন্ট পদ্ধতি এখন চালু নেই")
    with session() as db:
        i = db.one("SELECT * FROM invoices WHERE qr_hash=%s AND deleted_at IS NULL", [h]) or fail(404, "Invoice not found", "ইনভয়েস পাওয়া যায়নি")
        due = i["total"] - i["returned"] - i["paid"]
        if due <= 0:
            fail(409, "Nothing is due on this invoice", "এই ইনভয়েসে কোনো বকেয়া নেই")
        if db.val("SELECT count(*) FROM online_payments WHERE invoice_id=%s AND created_at>now()-interval '1 hour'", [i["id"]]) >= 10:
            fail(429, "Too many attempts. Try again later", "অনেকবার চেষ্টা হয়েছে। পরে আবার চেষ্টা করুন")
        i["client"] = db.one("SELECT name, phone FROM clients WHERE id=%s", [i["client_id"]])
        op = db.insert("online_payments", {"invoice_id": i["id"], "gateway": b.gateway, "amount": due, "token": secrets.token_urlsafe(24), "order_no": "PV" + secrets.token_hex(8).upper()})
    back = f"{cfg.base_url}/api/pay-return/{op['token']}"
    try:
        url, ref = gateways.START[b.gateway](op, i, back, back.replace("pay-return", "pay-notify"), req.client.host if req.client else "127.0.0.1")
    except (gateways.GatewayError, KeyError, ValueError) as e:
        log.warning("%s start failed: %s", b.gateway, e)
        with session() as db:
            db.update("online_payments", op["id"], {"status": "failed", "note": str(e)[:300]})
        fail(502, "The payment page could not be opened. Try again or use another method", "পেমেন্ট পেজ খোলা যায়নি। আবার চেষ্টা করুন বা অন্য পদ্ধতি নিন")
    with session() as db:
        db.update("online_payments", op["id"], {"gateway_ref": ref})
    return {"url": url}


def finish(token, params):
    """Ask the gateway what happened and record it once, however many times this runs. Returns (status, invoice hash)."""
    with session() as db:
        op = db.one("SELECT o.*, i.qr_hash FROM online_payments o JOIN invoices i ON i.id=o.invoice_id WHERE token=%s", [token]) or fail(404, "Payment not found", "পেমেন্ট পাওয়া যায়নি")
    if op["status"] in ("paid", "review", "resolved") or not op["gateway_ref"] and op["gateway"] != "sslcommerz":
        return op["status"], op["qr_hash"]
    try:
        res = gateways.CHECK[op["gateway"]](op, params)
    except (gateways.GatewayError, KeyError, ArithmeticError) as e:
        log.warning("%s check failed: %s", op["gateway"], e)
        res = gateways.Result("pending", note=str(e))
    with session() as db:
        # Always invoice first, then payment: the same order the till uses.
        inv = db.get("invoices", op["invoice_id"], lock=True)
        now = db.one("SELECT * FROM online_payments WHERE id=%s FOR UPDATE", [op["id"]])
        if now["status"] in ("paid", "review", "resolved"):
            return now["status"], op["qr_hash"]
        d = {"trx_id": res.trx_id, "note": res.note and res.note[:300]}
        if res.trx_id and db.one("SELECT 1 FROM online_payments WHERE gateway=%s AND trx_id=%s AND id<>%s", [op["gateway"], res.trx_id, op["id"]]):
            log.error("transaction %s was already used by another payment", res.trx_id)
            db.update("online_payments", op["id"], {"status": "failed", "note": "transaction already used"})
            return "failed", op["qr_hash"]
        if res.status == "paid":
            due = inv["total"] - inv["returned"] - inv["paid"]
            if res.amount != op["amount"]:
                d |= {"status": "review", "note": f"gateway reports {res.amount}, expected {op['amount']}"}
            elif res.amount > due:
                d |= {"status": "review", "note": f"received {res.amount} but only {due} was due"}
            else:
                db.set_branch(inv["branch_id"])
                db.insert("payments", {"invoice_id": inv["id"], "amount": res.amount, "method": op["gateway"] if op["gateway"] != "sslcommerz" else "online", "transaction_id": res.trx_id or op["order_no"], "branch_id": inv["branch_id"]})
                settle(db, inv["id"])
                d["status"] = "paid"
        elif res.status in ("review", "failed"):
            d["status"] = "cancelled" if res.status == "failed" and res.note in ("cancel", "cancelled", "Cancelled", "Aborted") else res.status
        db.update("online_payments", op["id"], d)
        return d.get("status", now["status"]), op["qr_hash"]


async def _params(req):
    p = dict(req.query_params)
    if req.method == "POST":
        p |= {k: v for k, v in (await req.form()).items() if isinstance(v, str)}
    return p


@r.api_route("/pay-return/{token}", methods=["GET", "POST"], include_in_schema=False)
async def back(token: str, req: Request):
    """The customer's browser comes back here. Nothing it says is believed; finish() asks the gateway."""
    p = await _params(req)
    status, h = await run_in_threadpool(finish, token, p)
    return RedirectResponse(f"/portal/pay/{h}?result={'cancelled' if p.get('cancel') and status != 'paid' else status}", 303)


@r.post("/pay-notify/{token}", include_in_schema=False)
async def notify(token: str, req: Request):
    status, _ = await run_in_threadpool(finish, token, await _params(req))
    return {"status": status}


# ---------- staff ----------
@r.get("/online-payments")
def listing(status: str = "", c: Ctx = need("invoice.read")):
    return c.db.all("""SELECT o.id, o.gateway, o.amount, o.status, o.trx_id, o.order_no, o.note, o.created_at, i.id invoice_id, i.invoice_no, c.name client_name, c.phone FROM online_payments o
        JOIN invoices i ON i.id=o.invoice_id LEFT JOIN clients c ON c.id=i.client_id WHERE (%s='' OR o.status=%s) ORDER BY (o.status='review') DESC, o.id DESC LIMIT 200""", [status, status])


@r.post("/online-payments/{id}/check")
def recheck(id: int, c: Ctx = need("invoice.write")):
    token = c.db.get("online_payments", id)["token"]
    return {"status": finish(token, {})[0]}


@r.post("/online-payments/{id}/resolve")
def resolve(id: int, b: Resolve, c: Ctx = need("plan.write")):
    """A manager has dealt with it by hand: refunded through the gateway, or entered on another invoice."""
    o = c.db.get("online_payments", id, lock=True)
    if o["status"] != "review" or not b.note:
        fail(422, "Write what was done", "কী করা হয়েছে তা লিখুন")
    return c.db.update("online_payments", id, {"status": "resolved", "note": f"{o['note'] or ''} | resolved: {b.note}"[:1000]})
