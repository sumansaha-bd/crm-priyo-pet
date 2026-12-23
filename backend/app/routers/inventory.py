from decimal import Decimal
from typing import Literal

from fastapi import APIRouter
from pydantic import Field

from ..errors import fail
from ..security import Ctx, need
from ..tasks import stock_alerts
from ..util import In, Num, OptDate, OptEmail, OptPos, Pos, Req, Text, like, soft_delete

r = APIRouter(tags=["inventory"])


class ProductIn(In):
    name: Req
    generic_name: Text = None
    type: Literal["medicine", "food", "accessory", "service"]
    sku: Text = None
    barcode: Text = None
    purchase_price: Num = Decimal(0)
    sale_price: Num
    reorder_level: Num = Decimal(0)
    base_unit: Req = "pc"
    strip_unit: Text = None
    strip_factor: OptPos = None
    pack_unit: Text = None
    conversion_factor: Pos = Decimal(1)
    dose_mg_per_kg: OptPos = None
    strength_mg: OptPos = None


class StockIn(In):
    product_id: int
    batch_no: Req
    expiry: OptDate = None
    supplier_id: int | None = None
    quantity: Pos
    unit: Literal["base", "strip", "pack"] = "pack"
    unit_cost: Num  # price of one of the chosen unit


class Adjust(In):
    type: Literal["damage", "adjustment"]
    quantity: Decimal = Field(allow_inf_nan=False)  # damage: amount lost; adjustment: signed change
    note: Req


class SupplierIn(In):
    name: Req
    phone: Text = None
    email: OptEmail = None
    address: Text = None


def factor(p, unit):
    f = {"base": Decimal(1), "strip": p["strip_factor"], "pack": p["conversion_factor"]}[unit]
    if not f:
        fail(422, f"{p['name']} has no {unit} unit", f"{p['name']}-এর এই ইউনিট নেই")
    return f


def move(db, product_id, batch_id, type, qty, cost, ref_type=None, ref_id=None, note=None):
    """The only way stock changes: batch quantity and ledger row together."""
    db.run("UPDATE stock_batches SET quantity=quantity+%s WHERE id=%s", [qty, batch_id])
    db.insert("stock_transactions", {"product_id": product_id, "batch_id": batch_id, "type": type, "quantity": qty,
                                     "unit_cost": cost, "ref_type": ref_type, "ref_id": ref_id, "note": note})


def hide_cost(c, rows):
    if not c.can("cost.read"):
        for x in rows:
            x.pop("purchase_price", None)
            x.pop("unit_cost", None)
    return rows


@r.get("/products")
def products(q: str = "", type: str = "", in_stock: bool = False, c: Ctx = need("product.read")):
    """Search by brand, generic, SKU or barcode."""
    return hide_cost(c, c.db.all("""
      SELECT p.*, s.stock, s.expired_stock, s.nearest_expiry FROM products p JOIN product_stock s ON s.product_id=p.id
      WHERE p.deleted_at IS NULL AND NOT EXISTS (SELECT 1 FROM membership_plans m WHERE m.product_id=p.id) AND (%(t)s='' OR p.type=%(t)s) AND (NOT %(s)s OR p.type='service' OR s.stock>0)
        AND (%(q)s='' OR p.name ILIKE %(l)s OR p.generic_name ILIKE %(l)s OR p.sku ILIKE %(l)s OR p.barcode=%(q)s)
      ORDER BY (p.barcode=%(q)s OR p.sku=%(q)s) DESC NULLS LAST, p.name LIMIT 200""", {"q": q.strip(), "l": like(q), "t": type, "s": in_stock}))


@r.get("/products/{id}/alternatives")
def alternatives(id: int, c: Ctx = need("product.read")):
    return hide_cost(c, c.db.all("""SELECT p.*, s.stock FROM products me JOIN products p ON lower(p.generic_name)=lower(me.generic_name) AND p.id<>me.id
      JOIN product_stock s ON s.product_id=p.id WHERE me.id=%s AND p.deleted_at IS NULL AND s.stock>0 ORDER BY s.stock DESC""", [id]))


@r.get("/products/{id}")
def product(id: int, c: Ctx = need("product.read")):
    p = c.db.get("products", id)
    p |= c.db.one("SELECT stock, expired_stock, nearest_expiry FROM product_stock WHERE product_id=%s", [id])
    p["batches"] = hide_cost(c, c.db.all("""SELECT b.*, s.name supplier_name, b.expiry < current_date expired FROM stock_batches b LEFT JOIN suppliers s ON s.id=b.supplier_id
        WHERE product_id=%s AND b.branch_id=work_branch() AND b.deleted_at IS NULL ORDER BY (quantity=0), expiry NULLS LAST, b.id""", [id]))
    p["ledger"] = hide_cost(c, c.db.all("""SELECT t.*, b.batch_no, u.name user_name FROM stock_transactions t JOIN stock_batches b ON b.id=t.batch_id
        LEFT JOIN users u ON u.id=t.created_by WHERE t.product_id=%s AND b.branch_id=work_branch() ORDER BY t.id DESC LIMIT 100""", [id]))
    p["elsewhere"] = c.db.all("""SELECT br.name, br.name_bn, sum(b.quantity) stock FROM stock_batches b JOIN branches br ON br.id=b.branch_id
        WHERE b.product_id=%s AND b.branch_id<>work_branch() AND b.quantity>0 AND b.deleted_at IS NULL GROUP BY br.id ORDER BY br.id""", [id])
    return hide_cost(c, [p])[0]


@r.post("/products")
def add_product(b: ProductIn, c: Ctx = need("inventory.write")):
    return c.db.insert("products", b.model_dump())


@r.put("/products/{id}")
def edit_product(id: int, b: ProductIn, c: Ctx = need("inventory.write")):
    c.db.get("products", id)
    return c.db.update("products", id, b.model_dump())


@r.delete("/products/{id}")
def del_product(id: int, c: Ctx = need("inventory.write")):
    if c.db.val("SELECT sum(quantity) FROM stock_batches WHERE product_id=%s", [id]):
        fail(409, "This product still has stock", "এই পণ্যের স্টক এখনো আছে")
    return soft_delete(c.db, "products", id)


@r.post("/stock-in")
def stock_in(b: StockIn, c: Ctx = need("inventory.write")):
    db = c.db
    p = db.get("products", b.product_id, lock=True)
    if p["type"] == "service":
        fail(422, "Services have no stock", "সার্ভিসের স্টক হয় না")
    if b.supplier_id:
        db.get("suppliers", b.supplier_id)
    f = factor(p, b.unit)
    cost = b.unit_cost / f
    bt = db.one("""SELECT * FROM stock_batches WHERE product_id=%s AND batch_no=%s AND expiry IS NOT DISTINCT FROM %s
                   AND branch_id=work_branch() AND purchase_price=round(%s,4) AND supplier_id IS NOT DISTINCT FROM %s AND deleted_at IS NULL""",
                [p["id"], b.batch_no, b.expiry, cost, b.supplier_id]) or db.insert("stock_batches", {
                    "product_id": p["id"], "batch_no": b.batch_no, "expiry": b.expiry, "supplier_id": b.supplier_id, "purchase_price": cost})
    move(db, p["id"], bt["id"], "purchase", b.quantity * f, cost, note=f"{b.quantity} × {f}")
    db.update("products", p["id"], {"purchase_price": cost})
    return db.get("stock_batches", bt["id"])


@r.post("/batches/{id}/adjust")
def adjust(id: int, b: Adjust, c: Ctx = need("inventory.write")):
    bt = c.db.get("stock_batches", id, lock=True)
    q = -abs(b.quantity) if b.type == "damage" else b.quantity
    if not q or bt["quantity"] + q < 0:
        fail(422, "Quantity is not valid for this batch", "এই ব্যাচের জন্য পরিমাণটি সঠিক নয়")
    move(c.db, bt["product_id"], id, b.type, q, bt["purchase_price"], note=b.note)
    return c.db.get("stock_batches", id)


class TransferIn(In):
    to_branch_id: int
    quantity: Pos
    note: Text = None


@r.post("/batches/{id}/transfer")
def transfer(id: int, b: TransferIn, c: Ctx = need("inventory.write")):
    """Move stock to another branch. Batch number, expiry and cost travel with it."""
    db = c.db
    src = db.get("stock_batches", id, lock=True)
    to = db.get("branches", b.to_branch_id)
    if to["id"] == src["branch_id"] or not to["is_active"]:
        fail(422, "Choose another branch", "অন্য একটি শাখা বেছে নিন")
    if b.quantity > src["quantity"]:
        fail(422, "This batch does not have that much stock", "এই ব্যাচে এত স্টক নেই")
    dst = db.one("""SELECT * FROM stock_batches WHERE product_id=%s AND branch_id=%s AND batch_no=%s AND expiry IS NOT DISTINCT FROM %s AND purchase_price=%s
                    AND supplier_id IS NOT DISTINCT FROM %s AND deleted_at IS NULL""", [src["product_id"], to["id"], src["batch_no"], src["expiry"], src["purchase_price"], src["supplier_id"]]) \
        or db.insert("stock_batches", {k: src[k] for k in ("product_id", "batch_no", "expiry", "supplier_id", "purchase_price")} | {"branch_id": to["id"]})
    move(db, src["product_id"], src["id"], "transfer", -b.quantity, src["purchase_price"], "stock_batch", dst["id"], b.note)
    move(db, src["product_id"], dst["id"], "transfer", b.quantity, src["purchase_price"], "stock_batch", src["id"], b.note)
    return db.get("stock_batches", dst["id"])


@r.get("/stock-alerts")
def alerts(c: Ctx = need("product.read")):
    low, exp = stock_alerts(c.db)
    return {"low": low, "expiring": exp}


@r.get("/suppliers")
def suppliers(c: Ctx = need("inventory.write")):
    return c.db.all("SELECT * FROM suppliers WHERE deleted_at IS NULL ORDER BY name")


@r.post("/suppliers")
def add_supplier(b: SupplierIn, c: Ctx = need("inventory.write")):
    return c.db.insert("suppliers", b.model_dump())


@r.put("/suppliers/{id}")
def edit_supplier(id: int, b: SupplierIn, c: Ctx = need("inventory.write")):
    c.db.get("suppliers", id)
    return c.db.update("suppliers", id, b.model_dump())
