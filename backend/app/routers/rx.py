import re
import secrets
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter
from psycopg.types.json import Jsonb
from pydantic import Field

from .. import pdf
from ..errors import fail
from ..security import Ctx, need
from ..util import In, OptPos, Pos, Req, Text, soft_delete
from .clinic import own_visit

r = APIRouter(tags=["prescriptions"])


class Item(In):
    product_id: int | None = None
    medicine_name: Req
    dose: Req
    times_per_day: Req
    days: int | None = Field(None, gt=0, le=3650)
    quantity: OptPos = None
    instructions: Text = None


class RxIn(In):
    instructions: Text = None
    items: Annotated[list[Item], Field(max_length=50)] = []


class TemplateIn(RxIn):
    name: Req


def write_items(db, id, items):
    db.run("DELETE FROM prescription_items WHERE prescription_id=%s", [id])
    for i in items:
        db.insert("prescription_items", {**i, "prescription_id": id})


def draft(c, id):
    rx = c.db.get("prescriptions", id, lock=True)
    if rx["status"] == "final":
        fail(409, "Finalized prescriptions cannot be edited; create a new version", "চূড়ান্ত প্রেসক্রিপশন বদলানো যায় না; নতুন ভার্সন তৈরি করুন")
    if c.user["role"] == "doctor" and rx["doctor_id"] != c.user["id"]:
        fail(403, "This prescription belongs to another doctor", "প্রেসক্রিপশনটি অন্য ডাক্তারের")
    return rx


@r.post("/visits/{id}/prescriptions")
def create(id: int, b: RxIn, c: Ctx = need("clinical.write")):
    v = own_visit(c, id)
    rx = c.db.insert("prescriptions", {"visit_id": id, "doctor_id": v["doctor_id"], "instructions": b.instructions})
    write_items(c.db, rx["id"], [i.model_dump() for i in b.items])
    return rx


@r.put("/prescriptions/{id}")
def edit(id: int, b: RxIn, c: Ctx = need("clinical.write")):
    draft(c, id)
    write_items(c.db, id, [i.model_dump() for i in b.items])
    return c.db.update("prescriptions", id, {"instructions": b.instructions})


@r.delete("/prescriptions/{id}")
def discard(id: int, c: Ctx = need("clinical.write")):
    draft(c, id)
    return soft_delete(c.db, "prescriptions", id)


def allergy_hits(db, id):
    """Medicines whose brand or generic name matches the pet's allergy note. Free text, so an aid and not a guarantee."""
    note = (db.val("SELECT p.allergies FROM prescriptions r JOIN visits v ON v.id=r.visit_id JOIN pets p ON p.id=v.pet_id WHERE r.id=%s", [id]) or "").lower()
    words = {w for w in re.split(r"[\s,;/।()]+", note) if len(w) > 3}
    if any("cillin" in w for w in words):  # penicillins cross-react
        words |= {"cillin", "clav"}
    rows = db.all("SELECT i.medicine_name, p.generic_name FROM prescription_items i LEFT JOIN products p ON p.id=i.product_id WHERE prescription_id=%s", [id])
    return [x["medicine_name"] for x in rows if any(w in f"{x['medicine_name']} {x['generic_name'] or ''}".lower() for w in words)]


@r.post("/prescriptions/{id}/finalize")
def finalize(id: int, allergy_ok: bool = False, c: Ctx = need("clinical.write")):
    draft(c, id)
    hits = [] if allergy_ok else allergy_hits(c.db, id)
    if hits:
        fail(409, f"Allergy warning: {', '.join(hits)}", f"অ্যালার্জি সতর্কতা: {', '.join(hits)}", code="allergy")
    if not c.db.val("SELECT count(*) FROM prescription_items WHERE prescription_id=%s", [id]):
        fail(422, "Add at least one medicine", "কমপক্ষে একটি ওষুধ যোগ করুন")
    return c.db.one("UPDATE prescriptions SET status='final', finalized_at=now(), rx_date=current_date, qr_hash=%s WHERE id=%s RETURNING *",
                    [secrets.token_urlsafe(16), id])


@r.post("/prescriptions/{id}/revise")
def revise(id: int, c: Ctx = need("clinical.write")):
    """A correction is a new version; the finalized one stays as it was."""
    db = c.db
    old = db.get("prescriptions", id, lock=True)
    own_visit(c, old["visit_id"])
    if old["status"] != "final":
        fail(409, "Only finalized prescriptions need a new version", "শুধু চূড়ান্ত প্রেসক্রিপশনের নতুন ভার্সন হয়")
    if db.one("SELECT 1 FROM prescriptions WHERE parent_prescription_id=%s AND deleted_at IS NULL", [id]):
        fail(409, "A newer version already exists", "নতুন ভার্সন আগেই আছে")
    new = db.insert("prescriptions", {"visit_id": old["visit_id"], "doctor_id": old["doctor_id"], "parent_prescription_id": id,
                                      "version_number": old["version_number"] + 1, "instructions": old["instructions"]})
    write_items(db, new["id"], db.all("""SELECT product_id, medicine_name, dose, times_per_day, days, quantity, instructions
                                         FROM prescription_items WHERE prescription_id=%s ORDER BY id""", [id]))
    return new


@r.get("/prescriptions/{id}/pdf")
def rx_pdf(id: int, c: Ctx = need("clinical.read")):
    return pdf.prescription(c.db, id)


@r.get("/visits/{id}/consent.pdf")
def consent_pdf(id: int, procedure: str = "", c: Ctx = need("clinical.read")):
    return pdf.consent(c.db, id, procedure[:200])


@r.get("/dose")
def dose(product_id: int, weight: Pos, c: Ctx = need("clinical.read")):
    """Weight-based suggestion. The doctor always decides."""
    p = c.db.get("products", product_id)
    if not p["dose_mg_per_kg"]:
        fail(422, "No mg/kg dose is set for this product", "এই ওষুধের mg/kg ডোজ সেট করা নেই")
    mg = p["dose_mg_per_kg"] * weight
    units = mg / p["strength_mg"] if p["strength_mg"] else None
    if units is not None:
        step = Decimal("0.1") if p["base_unit"] == "ml" else Decimal("0.25")
        units = (units / step).to_integral_value() * step
    return {"mg": round(mg, 2), "mg_per_kg": p["dose_mg_per_kg"], "units": units, "unit": p["base_unit"], "strength_mg": p["strength_mg"]}


@r.get("/rx-templates")
def templates(c: Ctx = need("clinical.read")):
    return c.db.all("SELECT * FROM prescription_templates WHERE deleted_at IS NULL ORDER BY name")


@r.post("/rx-templates")
def add_template(b: TemplateIn, c: Ctx = need("clinical.write")):
    d = b.model_dump(mode="json")
    return c.db.insert("prescription_templates", {**d, "items": Jsonb(d["items"])})


@r.delete("/rx-templates/{id}")
def del_template(id: int, c: Ctx = need("clinical.write")):
    return soft_delete(c.db, "prescription_templates", id)
