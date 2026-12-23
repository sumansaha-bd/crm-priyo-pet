"""Loyalty points and membership benefits. The ledger of points is append-only; the balance is always its sum."""
from decimal import Decimal

from .errors import fail


def rates(db):
    """(taka spent per point, 0 = off; taka one point is worth)"""
    s = db.settings()
    return Decimal(s.get("loyalty_earn_taka") or 0), Decimal(s.get("loyalty_point_value") or 1)


def balance(db, client_id):
    return db.val("SELECT coalesce(sum(points),0) FROM loyalty_entries WHERE client_id=%s", [client_id])


def earn(db, inv):
    """Bring the points of this invoice in line with the money really received for it. A refund takes points back."""
    if not inv["client_id"] or not inv["loyalty_rate"]:
        return
    got = db.val("SELECT coalesce(sum(amount),0) FROM payments WHERE invoice_id=%s AND method<>'points'", [inv["id"]])
    have = db.val("SELECT coalesce(sum(points),0) FROM loyalty_entries WHERE invoice_id=%s AND kind='earn'", [inv["id"]])
    diff = int(max(got, 0) // inv["loyalty_rate"]) - have
    if diff:
        db.insert("loyalty_entries", {"client_id": inv["client_id"], "invoice_id": inv["id"], "kind": "earn", "points": diff})


def redeem(db, inv, amount):
    if not inv["client_id"]:
        fail(422, "Choose a client to use points", "পয়েন্ট ব্যবহার করতে ক্লায়েন্ট বেছে নিন")
    db.get("clients", inv["client_id"], lock=True)  # two tills cannot spend the same points
    _, value = rates(db)
    points = amount / value
    if points != int(points):
        fail(422, f"One point is worth ৳{value}; enter a multiple of it", f"এক পয়েন্ট ৳{value}; এর গুণিতক পরিমাণ দিন")
    have = balance(db, inv["client_id"])
    if points > have:
        fail(422, f"Only {have} points available", f"পয়েন্ট আছে {have}টি")
    db.insert("loyalty_entries", {"client_id": inv["client_id"], "invoice_id": inv["id"], "kind": "redeem", "points": -int(points), "amount": amount})


def refund(db, inv, amount):
    """Return up to `amount` as points, as far as the invoice was paid with points. Gives the taka value returned."""
    paid = db.val("SELECT coalesce(sum(amount),0) FROM payments WHERE invoice_id=%s AND method='points'", [inv["id"]])
    part = min(amount, paid)
    if part <= 0:
        return Decimal(0)
    spent = -db.val("SELECT coalesce(sum(points),0) FROM loyalty_entries WHERE invoice_id=%s AND kind IN ('redeem','refund')", [inv["id"]])
    points = spent if part == paid else int(spent * part / paid)
    db.insert("payments", {"invoice_id": inv["id"], "kind": "refund", "amount": -part, "method": "points", "transaction_id": "POINTS"})
    if points:
        db.insert("loyalty_entries", {"client_id": inv["client_id"], "invoice_id": inv["id"], "kind": "refund", "points": points, "amount": part})
    return part


def left(db, m):
    """Free items still available: {product_id: quantity in base units}"""
    used = {x["product_id"]: x["q"] for x in db.all("SELECT product_id, sum(quantity) q FROM membership_uses WHERE membership_id=%s GROUP BY 1", [m["id"]])}
    return {x["product_id"]: max(Decimal(0), Decimal(str(x["quantity"])) - used.get(x["product_id"], 0)) for x in m["benefits"]}


def membership(db, client_id, pet_id=None, lock=False):
    """The membership that applies today: paid in full, not expired, for this pet or for all of the client's pets."""
    if not client_id:
        return None
    m = db.one("""SELECT m.*, p.name FROM memberships m JOIN membership_plans p ON p.id=m.plan_id JOIN invoices i ON i.id=m.invoice_id
        WHERE m.client_id=%s AND (m.pet_id IS NULL OR m.pet_id=%s) AND m.deleted_at IS NULL AND i.status='paid' AND current_date>=m.starts_on AND current_date<m.ends_on
        ORDER BY (m.pet_id IS NULL), m.service_discount DESC, m.id LIMIT 1""" + (" FOR UPDATE OF m" if lock else ""), [client_id, pet_id])
    if m:
        m["left"] = left(db, m)
    return m


def give_back(db, item_id, quantity):
    """A returned item that was free through a membership becomes available again."""
    u = db.one("SELECT membership_id, product_id, sum(quantity) q FROM membership_uses WHERE invoice_item_id=%s GROUP BY 1,2", [item_id])
    if u and u["q"] > 0:
        db.insert("membership_uses", {"membership_id": u["membership_id"], "product_id": u["product_id"], "invoice_item_id": item_id, "quantity": -min(quantity, u["q"])})
