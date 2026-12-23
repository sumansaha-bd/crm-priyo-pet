import secrets
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter
from pydantic import Field

from .. import pdf, rewards
from ..errors import fail
from ..security import Ctx, need
from ..util import In, Num, Pos, Text, like, money, num
from .inventory import factor, move

r = APIRouter(tags=["billing"])
Method = Literal["cash", "bkash", "nagad", "card"]


class LineIn(In):
    product_id: int
    quantity: Pos
    unit: Literal["base", "strip", "pack"] = "base"
    price: Num | None = None  # services only: surgery and similar fees vary


class PayIn(In):
    amount: Pos
    method: Literal["cash", "bkash", "nagad", "card", "points"]
    transaction_id: Text = None


class InvoiceIn(In):
    client_id: int | None = None  # empty = walk-in shop customer
    pet_id: int | None = None
    visit_id: int | None = None
    doctor_id: int | None = None
    items: Annotated[list[LineIn], Field(min_length=1, max_length=100)]
    discount: Num = Decimal(0)
    payments: list[PayIn] = []
    note: Text = None
    grooming_id: int | None = None  # the job or stay this invoice is for
    stay_id: int | None = None
    use_membership: bool = True


class ReturnLine(In):
    invoice_item_id: int
    quantity: Pos
    restock: bool = True


class ReturnIn(In):
    items: Annotated[list[ReturnLine], Field(min_length=1)]
    refund_method: Method = "cash"
    transaction_id: Text = None
    reason: Text = None


class CloseIn(In):
    opening_balance: Num
    counted_cash: Num
    note: Text = None


def public(c, inv):
    if not c.can("report.read"):
        inv.pop("commission_rate", None)
    return inv


def take_fefo(db, p, qty, item_id):
    """First-expiry-first-out. Expired batches are never sold. Rows are locked, so two tills cannot sell the same piece."""
    cost, left = Decimal(0), qty
    for b in db.all("""SELECT * FROM stock_batches WHERE product_id=%s AND quantity>0 AND branch_id=work_branch() AND deleted_at IS NULL AND (expiry IS NULL OR expiry>=current_date)
                       ORDER BY expiry NULLS LAST, id FOR UPDATE""", [p["id"]]):
        n = min(left, b["quantity"])
        move(db, p["id"], b["id"], "sale", -n, b["purchase_price"], "invoice_item", item_id)
        cost += n * b["purchase_price"]
        left -= n
        if not left:
            return cost
    fail(409, f"Not enough stock: {p['name']} (available {num(qty - left)} {p['base_unit']})", f"স্টক যথেষ্ট নেই: {p['name']} (আছে {num(qty - left)} {p['base_unit']})")


def settle(db, id):
    """Recompute paid and status from the payment rows."""
    i = db.one("SELECT i.*, (SELECT coalesce(sum(amount),0) FROM payments WHERE invoice_id=i.id) p FROM invoices i WHERE id=%s", [id])
    owed = i["total"] - i["returned"]
    st = "returned" if i["returned"] and not owed else "paid" if i["p"] >= owed else "partial" if i["p"] > 0 else "unpaid"
    inv = db.update("invoices", id, {"paid": i["p"], "status": st})
    rewards.earn(db, inv)
    return inv


def pay(db, inv, b):
    due = inv["total"] - inv["returned"] - inv["paid"]
    if money(b.amount) != b.amount:
        fail(422, "Use at most two decimals", "সর্বোচ্চ দুই দশমিক দিন")
    if b.amount > due:
        fail(422, f"Payment is more than the due amount ({due})", f"বকেয়ার ({due}) চেয়ে বেশি টাকা নেওয়া যাবে না")
    if b.method == "points":
        rewards.redeem(db, inv, b.amount)
        b.transaction_id = "POINTS"
    if b.method != "cash" and not b.transaction_id:
        fail(422, "Transaction ID is required", "ট্রানজ্যাকশন আইডি দিন")
    db.insert("payments", {"invoice_id": inv["id"], "amount": b.amount, "method": b.method, "transaction_id": b.transaction_id})
    return settle(db, inv["id"])


def resolve(db, b):
    """Fill in pet, client and doctor from the visit, grooming job or boarding stay being billed."""
    if b.visit_id:
        v = db.get("visits", b.visit_id)
        b.pet_id, b.doctor_id = v["pet_id"], v["doctor_id"]
    for table, id in (("grooming_jobs", b.grooming_id), ("boarding_stays", b.stay_id)):
        if id:
            x = db.get(table, id, lock=True)
            if x["status"] in ("cancelled", "no_show"):
                fail(409, "This booking was cancelled", "এই বুকিং বাতিল হয়েছে")
            if x["invoice_id"] and db.val("SELECT status<>'returned' FROM invoices WHERE id=%s", [x["invoice_id"]]):
                fail(409, "This already has an invoice", "এটির ইনভয়েস আগেই হয়েছে")
            if b.pet_id and b.pet_id != x["pet_id"]:
                fail(422, "This booking is for another pet", "বুকিংটি অন্য পেটের")
            b.pet_id = x["pet_id"]
    if b.pet_id:
        owner = db.get("pets", b.pet_id)["client_id"]
        if b.client_id and b.client_id != owner:
            fail(422, "Pet belongs to another client", "পেটটি অন্য ক্লায়েন্টের")
        b.client_id = owner
    elif b.client_id:
        db.get("clients", b.client_id)


def price_up(db, b, selling_plan=False, lock=False):
    """Prices, membership benefits and discount for an invoice. The preview and the real invoice both use this."""
    m = rewards.membership(db, b.client_id, b.pet_id, lock) if b.use_membership and not selling_plan else None
    free = dict(m["left"]) if m else {}
    lines = []
    for l in b.items:
        p = db.get("products", l.product_id)
        if not selling_plan and db.val("SELECT 1 FROM membership_plans WHERE product_id=%s", [p["id"]]):
            fail(422, "Sell memberships from the client's page", "মেম্বারশিপ ক্লায়েন্টের পেজ থেকে বিক্রি করুন")
        f = factor(p, l.unit) if p["type"] != "service" else Decimal(1)
        unit = {"base": p["base_unit"], "strip": p["strip_unit"], "pack": p["pack_unit"]}[l.unit] or p["base_unit"]
        if l.price is not None and p["type"] != "service" and l.price != money(p["sale_price"] * f):
            fail(422, "Only service prices can be changed at billing", "বিলিংয়ে শুধু সার্ভিসের দাম বদলানো যায়")
        price = money(l.price if l.price is not None else p["sale_price"] * f)
        total, used, off = money(price * l.quantity), Decimal(0), Decimal(0)
        if m:
            used = min(l.quantity * f, free.get(p["id"], Decimal(0)))
            free[p["id"]] = free.get(p["id"], Decimal(0)) - used
            gift = money(total * used / (l.quantity * f))
            off = gift + money((total - gift) * m["service_discount" if p["type"] == "service" else "product_discount"] / 100)
        lines.append({"p": p, "l": l, "f": f, "unit": unit, "price": price, "total": total, "used": used, "off": off})
    subtotal, member = sum(x["total"] for x in lines), sum(x["off"] for x in lines)
    discount = money(b.discount)
    if discount > subtotal - member:
        fail(422, "Discount is more than the total", "ডিসকাউন্ট মোটের চেয়ে বেশি")
    return {"lines": lines, "membership": m, "subtotal": subtotal, "member": member, "discount": discount, "total": subtotal - member - discount}


@r.post("/invoices/preview")
def preview(b: InvoiceIn, c: Ctx = need("invoice.write")):
    """What this invoice will come to, before it is saved."""
    resolve(c.db, b)
    q = price_up(c.db, b)
    _, value = rewards.rates(c.db)
    return {"subtotal": q["subtotal"], "membership": q["membership"] and q["membership"]["name"], "membership_discount": q["member"], "total": q["total"],
            "free": [{"name": x["p"]["name"], "quantity": x["used"]} for x in q["lines"] if x["used"]],
            "points": rewards.balance(c.db, b.client_id) if b.client_id else 0, "point_value": value}


@r.post("/invoices")
def create(b: InvoiceIn, c: Ctx = need("invoice.write")):
    return public(c, make(c.db, b))


def make(db, b, selling_plan=False):
    resolve(db, b)
    rate = db.get("users", b.doctor_id)["commission_rate"] if b.doctor_id else 0
    q = price_up(db, b, selling_plan, lock=True)
    lines, total = q["lines"], q["total"]
    inv = db.insert("invoices", {
        "invoice_no": db.val("SELECT 'INV-'||to_char(now(),'YYMM')||'-'||lpad(nextval('invoice_no_seq')::text,5,'0')"),
        "client_id": b.client_id, "pet_id": b.pet_id, "visit_id": b.visit_id, "doctor_id": b.doctor_id, "commission_rate": rate,
        "subtotal": q["subtotal"], "discount": q["discount"] + q["member"], "membership_discount": q["member"], "membership_id": q["membership"]["id"] if q["member"] else None,
        "loyalty_rate": rewards.rates(db)[0] if b.client_id else 0,
        "total": total, "status": "unpaid", "qr_hash": secrets.token_urlsafe(16), "note": b.note})
    # Membership benefits stay on their own line. The other discount is spread; the largest line absorbs rounding so lines always add up to the total.
    base = total + q["discount"]
    nets = [money((x["total"] - x["off"]) * total / base) if base else Decimal(0) for x in lines]
    k = max(range(len(nets)), key=lambda i: nets[i])
    nets[k] += total - sum(nets)
    # Fixed product order prevents deadlocks between simultaneous sales.
    for x, net in sorted(zip(lines, nets), key=lambda y: y[0]["p"]["id"]):
        p, l = x["p"], x["l"]
        item_id = db.val("SELECT nextval(pg_get_serial_sequence('invoice_items','id'))")
        cost = Decimal(0) if p["type"] == "service" else take_fefo(db, p, l.quantity * x["f"], item_id)
        db.insert("invoice_items", {"id": item_id, "invoice_id": inv["id"], "product_id": p["id"], "item_name": p["name"], "item_type": p["type"], "unit": x["unit"],
                                    "unit_factor": x["f"], "unit_price": x["price"], "quantity": l.quantity, "total": x["total"], "net_total": net, "cost_total": money(cost)})
        if x["used"]:
            db.insert("membership_uses", {"membership_id": q["membership"]["id"], "product_id": p["id"], "invoice_item_id": item_id, "quantity": x["used"]})
    for table, id in (("grooming_jobs", b.grooming_id), ("boarding_stays", b.stay_id)):
        if id:
            db.update(table, id, {"invoice_id": inv["id"]})
    inv = settle(db, inv["id"])
    for x in b.payments:
        inv = pay(db, inv, x)
    return inv


@r.get("/invoices")
def list_invoices(q: str = "", status: str = "", page: int = 1, c: Ctx = need("invoice.read")):
    return c.db.all("""SELECT i.id, i.invoice_no, i.invoice_date, i.total, i.returned, i.paid, i.status, i.total-i.returned-i.paid due,
        c.name client_name, c.phone, p.name pet_name FROM invoices i LEFT JOIN clients c ON c.id=i.client_id LEFT JOIN pets p ON p.id=i.pet_id
        WHERE i.branch_id=work_branch() AND (%(q)s='' OR i.invoice_no ILIKE %(l)s OR c.name ILIKE %(l)s OR c.phone LIKE %(l)s)
          AND (%(s)s='' OR i.status=%(s)s OR (%(s)s='due' AND i.total-i.returned-i.paid>0)) ORDER BY i.id DESC LIMIT 50 OFFSET %(o)s""",
                    {"q": q.strip(), "l": like(q), "s": status, "o": (max(page, 1) - 1) * 50})


@r.get("/invoices/{id}")
def get_invoice(id: int, c: Ctx = need("invoice.read")):
    i = pdf.invoice_data(c.db, id)
    if not c.can("cost.read"):
        for x in i["items"]:
            x.pop("cost_total")
    return public(c, i)


@r.get("/visits/{id}/billables")
def billables(id: int, c: Ctx = need("invoice.write")):
    """Prescribed medicines and vaccines given, ready to drop into a new invoice."""
    v = c.db.get("visits", id)
    rows = c.db.all("""SELECT i.product_id, coalesce(i.quantity,1) quantity FROM prescription_items i JOIN prescriptions r ON r.id=i.prescription_id
        WHERE r.visit_id=%(v)s AND r.status='final' AND i.product_id IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM prescriptions n WHERE n.parent_prescription_id=r.id AND n.status='final')
      UNION ALL SELECT pr.product_id, 1 FROM vaccinations_deworming d JOIN protocols pr ON pr.id=d.protocol_id
        WHERE d.visit_id=%(v)s AND d.deleted_at IS NULL AND pr.product_id IS NOT NULL""", {"v": id})
    for x in rows:
        x["product"] = billable(c.db, x["product_id"])
    return {**owner(c.db, v["pet_id"]), "doctor_id": v["doctor_id"], "items": rows,
            "already_invoiced": c.db.val("SELECT invoice_no FROM invoices WHERE visit_id=%s LIMIT 1", [id])}


def billable(db, product_id):
    return db.one("""SELECT p.id, p.name, p.type, p.sale_price, p.base_unit, p.strip_unit, p.strip_factor, p.pack_unit, p.conversion_factor, s.stock
                     FROM products p JOIN product_stock s ON s.product_id=p.id WHERE p.id=%s""", [product_id])


def owner(db, pet_id):
    cl = db.one("SELECT c.id, c.name, c.phone FROM clients c JOIN pets p ON p.client_id=c.id WHERE p.id=%s", [pet_id])
    cl["pets"] = db.all("SELECT id, name, species FROM pets WHERE client_id=%s AND deleted_at IS NULL", [cl["id"]])
    return {"client": cl, "pet_id": pet_id}


@r.get("/grooming/{id}/billables")
def grooming_billables(id: int, c: Ctx = need("invoice.write")):
    g = c.db.get("grooming_jobs", id)
    return {**owner(c.db, g["pet_id"]), "doctor_id": None, "already_invoiced": c.db.val("SELECT invoice_no FROM invoices WHERE id=%s AND status<>'returned'", [g["invoice_id"]]),
            "items": [{"product_id": g["product_id"], "quantity": 1, "product": billable(c.db, g["product_id"]) | {"sale_price": g["price"]}}]}


@r.get("/boarding/{id}/billables")
def boarding_billables(id: int, c: Ctx = need("invoice.write")):
    s = c.db.get("boarding_stays", id)
    pid = c.db.val("SELECT product_id FROM kennels WHERE id=%s", [s["kennel_id"]])
    return {**owner(c.db, s["pet_id"]), "doctor_id": None, "already_invoiced": c.db.val("SELECT invoice_no FROM invoices WHERE id=%s AND status<>'returned'", [s["invoice_id"]]),
            "items": [{"product_id": pid, "quantity": (s["check_out"] - s["check_in"]).days, "product": billable(c.db, pid) | {"sale_price": s["daily_rate"]}}]}


@r.post("/invoices/{id}/payments")
def add_payment(id: int, b: PayIn, c: Ctx = need("invoice.write")):
    return public(c, pay(c.db, c.db.get("invoices", id, lock=True), b))


@r.post("/invoices/{id}/returns")
def add_return(id: int, b: ReturnIn, c: Ctx = need("invoice.write")):
    """Returned value first clears what is still due; only the rest is refunded."""
    db = c.db
    inv = db.get("invoices", id, lock=True)
    ret = db.insert("invoice_returns", {"invoice_id": id, "amount": 0, "reason": b.reason})
    amount = Decimal(0)
    for l in sorted(b.items, key=lambda x: x.invoice_item_id):
        it = db.one("SELECT * FROM invoice_items WHERE id=%s AND invoice_id=%s", [l.invoice_item_id, id]) or fail(404, "Item not found", "আইটেম পাওয়া যায়নি")
        done = db.one("SELECT coalesce(sum(quantity),0) q, coalesce(sum(amount),0) a FROM invoice_return_items WHERE invoice_item_id=%s", [it["id"]])
        left = it["quantity"] - done["q"]
        if l.quantity > left:
            fail(422, f"Only {num(left)} of {it['item_name']} can be returned", f"{it['item_name']} সর্বোচ্চ {num(left)} ফেরত নেওয়া যাবে")
        amt = it["net_total"] - done["a"] if l.quantity == left else money(it["net_total"] * l.quantity / it["quantity"])
        cost, need_back = Decimal(0), l.quantity * it["unit_factor"]
        need_all = need_back
        if it["item_type"] != "service":
            # Goods go back to the batches they came from; damaged goods are written off again, so the ledger shows both.
            for s in db.all("""SELECT t.batch_id, max(t.unit_cost) cost, -sum(t.quantity) out FROM stock_transactions t JOIN stock_batches b ON b.id=t.batch_id
                               WHERE t.ref_type='invoice_item' AND t.ref_id=%s AND t.type IN ('sale','return') GROUP BY t.batch_id, b.expiry
                               HAVING -sum(t.quantity)>0 ORDER BY b.expiry DESC NULLS FIRST, t.batch_id DESC""", [it["id"]]):
                n = min(need_back, s["out"])
                move(db, it["product_id"], s["batch_id"], "return", n, s["cost"], "invoice_item", it["id"], b.reason)
                if l.restock:
                    cost += n * s["cost"]
                else:
                    move(db, it["product_id"], s["batch_id"], "damage", -n, s["cost"], "invoice_item", it["id"], "returned damaged")
                need_back -= n
                if not need_back:
                    break
        db.insert("invoice_return_items", {"return_id": ret["id"], "invoice_item_id": it["id"], "quantity": l.quantity, "amount": amt,
                                           "cost_total": money(cost), "restocked": l.restock})
        rewards.give_back(db, it["id"], need_all)
        amount += amt
    returned = inv["returned"] + amount
    refund = max(Decimal(0), inv["paid"] - (inv["total"] - returned))
    # What was paid with points goes back as points, never as cash.
    points = rewards.refund(db, inv, refund)
    if refund > points:
        db.insert("payments", {"invoice_id": id, "kind": "refund", "amount": points - refund, "method": b.refund_method, "transaction_id": b.transaction_id})
    db.update("invoice_returns", ret["id"], {"amount": amount, "refunded": refund})
    db.update("invoices", id, {"returned": returned, "paid": inv["paid"] - refund})
    if settle(db, id)["status"] == "returned":
        db.run("UPDATE memberships SET deleted_at=now() WHERE invoice_id=%s AND deleted_at IS NULL", [id])
    return {"amount": amount, "refunded": refund - points, "adjusted": amount - refund} | ({"refunded_points": points} if points else {})


@r.get("/invoices/{id}/pdf")
def invoice_pdf(id: int, size: Literal["a4", "80mm"] = "a4", c: Ctx = need("invoice.read")):
    return pdf.invoice(c.db, id, size)


# ---------- cash drawer ----------
def open_cash(db):
    return db.one("""SELECT coalesce(sum(amount) FILTER (WHERE amount>0),0) received, coalesce(-sum(amount) FILTER (WHERE amount<0),0) refunded,
                     coalesce(sum(amount),0) movement, count(*) n FROM payments WHERE method='cash' AND closing_id IS NULL AND branch_id=work_branch()""")


@r.get("/cash")
def cash(c: Ctx = need("cash.read")):
    last = c.db.one("SELECT counted_cash, created_at FROM cash_closings WHERE branch_id=work_branch() ORDER BY id DESC LIMIT 1")
    return {**open_cash(c.db), "since": last and last["created_at"], "suggested_opening": last["counted_cash"] if last else 0,
            "other": c.db.all("SELECT method, sum(amount) amount, count(*) n FROM payments WHERE method<>'cash' AND branch_id=work_branch() AND paid_at>=current_date GROUP BY 1 ORDER BY 1"),
            "history": c.db.all("SELECT k.*, u.name closed_by_name FROM cash_closings k JOIN users u ON u.id=k.closed_by WHERE k.branch_id=work_branch() ORDER BY k.id DESC LIMIT 30")}


@r.post("/cash/close")
def close(b: CloseIn, c: Ctx = need("cash.close")):
    """Every cash payment belongs to exactly one closing, so nothing is counted twice or missed."""
    db = c.db
    db.run("SELECT pg_advisory_xact_lock(715002)")
    ids = [x["id"] for x in db.all("SELECT id FROM payments WHERE method='cash' AND closing_id IS NULL AND branch_id=work_branch() ORDER BY id FOR UPDATE")]
    moved = db.val("SELECT coalesce(sum(amount),0) FROM payments WHERE id=ANY(%s)", [ids])
    system = money(b.opening_balance) + moved
    diff = money(b.counted_cash) - system
    if diff and not b.note:
        fail(422, "Cash does not match; write a note", "ক্যাশ মিলছে না; কারণ নোটে লিখুন", difference=float(diff))
    k = db.insert("cash_closings", {"opening_balance": money(b.opening_balance), "cash_movement": moved, "system_cash": system,
                                    "counted_cash": money(b.counted_cash), "difference": diff, "note": b.note, "closed_by": c.user["id"]})
    db.run("UPDATE payments SET closing_id=%s WHERE id=ANY(%s)", [k["id"], ids])
    return k
