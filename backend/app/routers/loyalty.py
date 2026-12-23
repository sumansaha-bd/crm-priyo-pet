"""Points and yearly membership packages."""
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter
from psycopg.types.json import Jsonb
from pydantic import Field

from .. import rewards
from ..errors import fail
from ..security import Ctx, need
from ..util import In, Num, Pos, Req, Text
from . import billing

r = APIRouter(tags=["loyalty & membership"])


class Benefit(In):
    product_id: int
    quantity: Pos


class PlanIn(In):
    name: Req
    description: Text = None
    price: Num
    months: int = Field(12, ge=1, le=60)
    service_discount: Num = Field(Decimal(0), le=100)
    product_discount: Num = Field(Decimal(0), le=100)
    benefits: Annotated[list[Benefit], Field(max_length=30)] = []
    is_active: bool = True


class SellIn(In):
    plan_id: int
    pet_id: int | None = None
    payments: list[billing.PayIn] = []


class PointsIn(In):
    points: int = Field(ge=-1_000_000, le=1_000_000)
    note: Req


@r.get("/loyalty")
def overview(c: Ctx = need("invoice.read")):
    earn, value = rewards.rates(c.db)
    return {"earn_taka": earn, "point_value": value,
            "top": c.db.all("""SELECT c.id, c.name, c.phone, sum(e.points) points FROM loyalty_entries e JOIN clients c ON c.id=e.client_id
                               WHERE c.deleted_at IS NULL GROUP BY c.id HAVING sum(e.points)<>0 ORDER BY points DESC LIMIT 50"""),
            "members": c.db.all("""SELECT m.id, m.client_id, c.name, c.phone, t.name pet_name, p.name plan, m.starts_on, m.ends_on, i.status invoice_status, m.invoice_id
                FROM memberships m JOIN clients c ON c.id=m.client_id JOIN membership_plans p ON p.id=m.plan_id JOIN invoices i ON i.id=m.invoice_id LEFT JOIN pets t ON t.id=m.pet_id
                WHERE m.deleted_at IS NULL AND m.ends_on>current_date ORDER BY m.ends_on LIMIT 300""")}


@r.get("/membership-plans")
def plans(c: Ctx = need("client.read")):
    rows = c.db.all("SELECT * FROM membership_plans WHERE deleted_at IS NULL ORDER BY is_active DESC, price")
    names = {x["id"]: x["name"] for x in c.db.all("SELECT id, name FROM products WHERE id=ANY(%s)", [[b["product_id"] for p in rows for b in p["benefits"]]])}
    for p in rows:
        p["benefits"] = [{**b, "name": names.get(b["product_id"])} for b in p["benefits"]]
    return rows


def plan_row(db, b):
    ids = [x.product_id for x in b.benefits]
    if len(set(ids)) != len(ids):
        fail(422, "The same item is listed twice", "একই আইটেম দুবার আছে")
    for i in ids:
        db.get("products", i)
    return b.model_dump(exclude={"benefits"}) | {"benefits": Jsonb([{"product_id": x.product_id, "quantity": float(x.quantity)} for x in b.benefits])}


@r.post("/membership-plans")
def add_plan(b: PlanIn, c: Ctx = need("plan.write")):
    d = plan_row(c.db, b)
    p = c.db.insert("products", {"name": f"Membership: {b.name}", "type": "service", "sale_price": b.price, "base_unit": "package"})
    return c.db.insert("membership_plans", d | {"product_id": p["id"]})


@r.put("/membership-plans/{id}")
def edit_plan(id: int, b: PlanIn, c: Ctx = need("plan.write")):
    old = c.db.get("membership_plans", id, lock=True)
    c.db.update("products", old["product_id"], {"name": f"Membership: {b.name}", "sale_price": b.price})
    return c.db.update("membership_plans", id, plan_row(c.db, b))


@r.get("/clients/{id}/rewards")
def client_rewards(id: int, c: Ctx = need("client.read")):
    c.db.get("clients", id)
    return summary(c.db, id)


def summary(db, id):
    _, value = rewards.rates(db)
    ms = db.all("""SELECT m.*, p.name, t.name pet_name, i.status invoice_status, current_date<m.ends_on AS current FROM memberships m JOIN membership_plans p ON p.id=m.plan_id
                   JOIN invoices i ON i.id=m.invoice_id LEFT JOIN pets t ON t.id=m.pet_id WHERE m.client_id=%s AND m.deleted_at IS NULL ORDER BY m.ends_on DESC LIMIT 20""", [id])
    for m in ms:
        lf = rewards.left(db, m)
        names = {x["id"]: x["name"] for x in db.all("SELECT id, name FROM products WHERE id=ANY(%s)", [list(lf)])}
        m["benefits"] = [{**b, "name": names.get(b["product_id"]), "left": lf[b["product_id"]]} for b in m["benefits"]]
    return {"points": rewards.balance(db, id), "point_value": value, "memberships": ms,
            "entries": db.all("""SELECT e.id, e.kind, e.points, e.amount, e.note, e.created_at, i.invoice_no FROM loyalty_entries e LEFT JOIN invoices i ON i.id=e.invoice_id
                                 WHERE e.client_id=%s ORDER BY e.id DESC LIMIT 50""", [id])}


@r.post("/clients/{id}/memberships")
def sell(id: int, b: SellIn, c: Ctx = need("invoice.write")):
    """Sells the package as an ordinary invoice. It starts working when that invoice is fully paid."""
    db = c.db
    db.get("clients", id)
    p = db.get("membership_plans", b.plan_id)
    if not p["is_active"]:
        fail(409, "This package is no longer sold", "এই প্যাকেজ আর বিক্রি হয় না")
    if b.pet_id and db.get("pets", b.pet_id)["client_id"] != id:
        fail(422, "Pet belongs to another client", "পেটটি অন্য ক্লায়েন্টের")
    inv = billing.make(db, billing.InvoiceIn(client_id=id, pet_id=b.pet_id, items=[billing.LineIn(product_id=p["product_id"], quantity=1)], payments=b.payments), selling_plan=True)
    # A renewal bought early continues from the end of the current membership.
    start = db.val("""SELECT greatest(current_date, max(ends_on)) FROM memberships WHERE client_id=%s AND plan_id=%s AND pet_id IS NOT DISTINCT FROM %s AND deleted_at IS NULL""",
                   [id, p["id"], b.pet_id]) or db.val("SELECT current_date")
    m = db.insert("memberships", {"client_id": id, "pet_id": b.pet_id, "plan_id": p["id"], "invoice_id": inv["id"], "starts_on": start,
                                  "ends_on": db.val("SELECT (%s::date + make_interval(months=>%s))::date", [start, p["months"]]),
                                  "service_discount": p["service_discount"], "product_discount": p["product_discount"], "benefits": Jsonb(p["benefits"])})
    return {"id": m["id"], "invoice_id": inv["id"], "starts_on": m["starts_on"], "ends_on": m["ends_on"]}


@r.post("/clients/{id}/points")
def adjust(id: int, b: PointsIn, c: Ctx = need("plan.write")):
    c.db.get("clients", id, lock=True)
    if not b.points or rewards.balance(c.db, id) + b.points < 0:
        fail(422, "The balance cannot go below zero", "পয়েন্ট শূন্যের নিচে নামানো যাবে না")
    c.db.insert("loyalty_entries", {"client_id": id, "kind": "adjust", "points": b.points, "note": b.note})
    return {"points": rewards.balance(c.db, id)}
