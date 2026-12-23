"""Grooming and boarding (pet hostel)."""
from datetime import date, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, File, Form, UploadFile
from pydantic import Field

from .. import messaging, storage
from ..errors import fail
from ..security import Ctx, need
from ..util import In, OptNum, Req, Text, soft_delete
from .clinic import DHAKA, FLOW

r = APIRouter(tags=["grooming & boarding"])
PET = """p.name pet_name, p.species, p.allergies, p.is_aggressive, p.behavior_alert, c.id client_id, c.name client_name, c.phone,
  (SELECT string_agg(d.name, ', ') FROM dues d WHERE d.pet_id=p.id AND d.kind='vaccine' AND d.due_on<current_date) overdue_vaccines"""


class GroomerIn(In):
    name: Req
    phone: Text = None
    is_active: bool = True


class GroomIn(In):
    pet_id: int
    product_id: int
    groomer_id: int | None = None
    starts_at: datetime
    minutes: int = Field(60, ge=10, le=480)
    price: OptNum = None  # empty = the service's price
    instructions: Text = None


class GroomStatus(In):
    status: Literal["arrived", "in_progress", "completed", "cancelled", "no_show"]
    result_note: Text = None
    notify: bool = False


class KennelIn(In):
    name: Req
    size: Literal["small", "medium", "large"] = "medium"
    species: Literal["all", "dog", "cat", "other"] = "all"
    product_id: int
    is_active: bool = True


class StayIn(In):
    pet_id: int
    kennel_id: int
    check_in: date
    check_out: date
    daily_rate: OptNum = None
    feeding: Text = None
    medication: Text = None
    belongings: Text = None
    emergency_contact: Text = None
    note: Text = None


def a_service(db, id):
    p = db.get("products", id)
    if p["type"] != "service" or db.val("SELECT 1 FROM membership_plans WHERE product_id=%s", [id]):
        fail(422, "Choose a service", "একটি সার্ভিস বেছে নিন")
    return p


# ---------- grooming ----------
@r.get("/groomers")
def groomers(c: Ctx = need("care.read")):
    return c.db.all("SELECT * FROM groomers WHERE branch_id=work_branch() AND deleted_at IS NULL ORDER BY is_active DESC, name")


@r.post("/groomers")
def add_groomer(b: GroomerIn, c: Ctx = need("plan.write")):
    return c.db.insert("groomers", b.model_dump())


@r.put("/groomers/{id}")
def edit_groomer(id: int, b: GroomerIn, c: Ctx = need("plan.write")):
    c.db.get("groomers", id)
    return c.db.update("groomers", id, b.model_dump())


@r.get("/grooming")
def grooming(start: date, end: date | None = None, c: Ctx = need("care.read")):
    rows = c.db.all(f"""SELECT g.*, {PET}, s.name service, w.name groomer_name, i.invoice_no FROM grooming_jobs g JOIN pets p ON p.id=g.pet_id JOIN clients c ON c.id=p.client_id
        JOIN products s ON s.id=g.product_id LEFT JOIN groomers w ON w.id=g.groomer_id LEFT JOIN invoices i ON i.id=g.invoice_id AND i.status<>'returned'
        WHERE g.branch_id=work_branch() AND g.deleted_at IS NULL AND g.starts_at>=%s::date AND g.starts_at<%s::date+1 ORDER BY g.starts_at, g.id""", [start, end or start])
    for x in rows:
        x["before_url"], x["after_url"] = storage.url(x["before_photo"]), storage.url(x["after_photo"])
    return rows


def book_grooming(db, b: GroomIn, id=None):
    if b.starts_at.tzinfo is None:
        b.starts_at = b.starts_at.replace(tzinfo=DHAKA)
    end = b.starts_at + timedelta(minutes=b.minutes)
    db.get("pets", b.pet_id)
    p = a_service(db, b.product_id)
    if b.groomer_id:
        g = db.get("groomers", b.groomer_id, lock=True)
        if not g["is_active"]:
            fail(422, "This groomer is not active", "এই গ্রুমার সক্রিয় নন")
        if db.one("""SELECT 1 FROM grooming_jobs WHERE groomer_id=%s AND id<>%s AND deleted_at IS NULL AND status NOT IN ('cancelled','no_show')
                     AND tstzrange(starts_at,ends_at) && tstzrange(%s,%s)""", [b.groomer_id, id or 0, b.starts_at, end]):
            fail(409, "This groomer is busy at that time", "এই সময়ে গ্রুমারের অন্য কাজ আছে")
    d = b.model_dump(exclude={"minutes"}) | {"ends_at": end, "price": p["sale_price"] if b.price is None else b.price}
    return db.update("grooming_jobs", id, d) if id else db.insert("grooming_jobs", d)


@r.post("/grooming")
def add_grooming(b: GroomIn, c: Ctx = need("care.write")):
    return book_grooming(c.db, b)


@r.put("/grooming/{id}")
def edit_grooming(id: int, b: GroomIn, c: Ctx = need("care.write")):
    if c.db.get("grooming_jobs", id, lock=True)["status"] not in ("scheduled", "arrived"):
        fail(409, "This booking can no longer be changed", "এই বুকিং আর বদলানো যাবে না")
    return book_grooming(c.db, b, id)


@r.post("/grooming/{id}/status")
def grooming_status(id: int, b: GroomStatus, c: Ctx = need("care.write")):
    g = c.db.get("grooming_jobs", id, lock=True)
    if b.status not in FLOW[g["status"]]:
        fail(409, f"Cannot go from {g['status']} to {b.status}", "এই স্ট্যাটাস পরিবর্তন সম্ভব নয়")
    g = c.db.update("grooming_jobs", id, {"status": b.status} | ({"result_note": b.result_note} if b.result_note else {}))
    sent = False
    if b.status == "completed" and b.notify:
        pet = c.db.get("pets", g["pet_id"])
        sent = bool(messaging.queue(c.db, c.db.get("clients", pet["client_id"]), "grooming_done", {"pet": pet["name"]}, dedupe=f"grooming:{id}"))
    return {**g, "notified": sent}


@r.post("/grooming/{id}/photo")
def grooming_photo(id: int, file: UploadFile = File(), kind: Literal["before", "after"] = Form(), c: Ctx = need("care.write")):
    c.db.get("grooming_jobs", id)
    key = storage.save(file, f"grooming/{id}")
    c.db.update("grooming_jobs", id, {f"{kind}_photo": key})
    return {"url": storage.url(key)}


# ---------- boarding ----------
@r.get("/kennels")
def kennels(c: Ctx = need("care.read")):
    return c.db.all("""SELECT k.*, p.name service, p.sale_price daily_rate FROM kennels k JOIN products p ON p.id=k.product_id
                       WHERE k.branch_id=work_branch() AND k.deleted_at IS NULL ORDER BY k.is_active DESC, k.name""")


@r.post("/kennels")
def add_kennel(b: KennelIn, c: Ctx = need("plan.write")):
    a_service(c.db, b.product_id)
    return c.db.insert("kennels", b.model_dump())


@r.put("/kennels/{id}")
def edit_kennel(id: int, b: KennelIn, c: Ctx = need("plan.write")):
    c.db.get("kennels", id)
    a_service(c.db, b.product_id)
    return c.db.update("kennels", id, b.model_dump())


STAY = f"""SELECT s.*, {PET}, k.name kennel_name, i.invoice_no, (SELECT max(created_at) FROM boarding_logs l WHERE l.stay_id=s.id AND l.kind='fed') last_fed
  FROM boarding_stays s JOIN pets p ON p.id=s.pet_id JOIN clients c ON c.id=p.client_id JOIN kennels k ON k.id=s.kennel_id
  LEFT JOIN invoices i ON i.id=s.invoice_id AND i.status<>'returned' WHERE s.deleted_at IS NULL"""


@r.get("/boarding")
def boarding(start: date, end: date, c: Ctx = need("care.read")):
    """Stays touching this period, plus anyone still in the house."""
    return c.db.all(STAY + """ AND s.branch_id=work_branch() AND s.status<>'cancelled'
        AND (s.status='checked_in' OR daterange(s.check_in, s.check_out, '[]') && daterange(%s, %s, '[]')) ORDER BY s.check_in, s.id""", [start, end])


@r.get("/boarding/{id}")
def stay(id: int, c: Ctx = need("care.read")):
    s = c.db.one(STAY + " AND s.id=%s", [id]) or fail(404, "Not found", "পাওয়া যায়নি")
    s["logs"] = logs(c.db, id)
    return s


def logs(db, id):
    rows = db.all("SELECT l.id, l.kind, l.note, l.photo, l.created_at, u.name user_name FROM boarding_logs l LEFT JOIN users u ON u.id=l.created_by WHERE stay_id=%s AND l.deleted_at IS NULL ORDER BY l.id DESC", [id])
    for x in rows:
        x["url"] = storage.url(x.pop("photo"))
    return rows


def book_stay(db, b: StayIn, id=None):
    if b.check_out <= b.check_in:
        fail(422, "Check-out must be after check-in", "ছাড়ার তারিখ আসার তারিখের পরে হতে হবে")
    pet = db.get("pets", b.pet_id)
    k = db.get("kennels", b.kennel_id, lock=True)
    if not k["is_active"] or k["species"] not in ("all", pet["species"]):
        fail(422, "This kennel is not suitable for this pet", "এই কেনেল এই পেটের জন্য নয়")
    if db.one("""SELECT 1 FROM boarding_stays WHERE kennel_id=%s AND id<>%s AND deleted_at IS NULL AND status IN ('reserved','checked_in')
                 AND daterange(check_in,check_out) && daterange(%s,%s)""", [b.kennel_id, id or 0, b.check_in, b.check_out]):
        fail(409, "This kennel is taken on those dates", "এই তারিখে কেনেলটি খালি নেই")
    d = b.model_dump() | {"daily_rate": db.get("products", k["product_id"])["sale_price"] if b.daily_rate is None else b.daily_rate}
    return db.update("boarding_stays", id, d) if id else db.insert("boarding_stays", d)


@r.post("/boarding")
def add_stay(b: StayIn, c: Ctx = need("care.write")):
    return book_stay(c.db, b)


@r.put("/boarding/{id}")
def edit_stay(id: int, b: StayIn, c: Ctx = need("care.write")):
    s = c.db.get("boarding_stays", id, lock=True)
    if s["status"] not in ("reserved", "checked_in") or s["invoice_id"]:
        fail(409, "This booking can no longer be changed", "এই বুকিং আর বদলানো যাবে না")
    return book_stay(c.db, b, id)


@r.post("/boarding/{id}/check-in")
def check_in(id: int, c: Ctx = need("care.write")):
    s = c.db.get("boarding_stays", id, lock=True)
    if s["status"] != "reserved":
        fail(409, "This stay cannot be checked in", "এই বুকিং চেক-ইন করা যাবে না")
    if c.db.one("SELECT 1 FROM boarding_stays WHERE kennel_id=%s AND status='checked_in' AND deleted_at IS NULL", [s["kennel_id"]]):
        fail(409, "Another pet is still in this kennel", "এই কেনেলে এখনো অন্য পেট আছে")
    today = c.db.val("SELECT current_date")
    if today >= s["check_out"]:
        fail(409, "The booked dates have passed; change them first", "বুকিংয়ের তারিখ পার হয়ে গেছে; আগে তারিখ বদলান")
    # an early or late arrival is billed from the real day; the kennel check above runs again through the constraint
    return c.db.update("boarding_stays", id, {"status": "checked_in", "check_in": today, "checked_in_at": c.db.val("SELECT now()")})


@r.post("/boarding/{id}/check-out")
def check_out(id: int, c: Ctx = need("care.write")):
    s = c.db.get("boarding_stays", id, lock=True)
    if s["status"] != "checked_in":
        fail(409, "This pet is not checked in", "এই পেট চেক-ইন করা নেই")
    d = {"status": "checked_out", "checked_out_at": c.db.val("SELECT now()")}
    if not s["invoice_id"]:  # bill the nights really stayed, at least one
        d["check_out"] = max(c.db.val("SELECT current_date"), s["check_in"] + timedelta(days=1))
    return c.db.update("boarding_stays", id, d)


@r.post("/boarding/{id}/cancel")
def cancel_stay(id: int, c: Ctx = need("care.write")):
    if c.db.get("boarding_stays", id, lock=True)["status"] != "reserved":
        fail(409, "Only a reservation can be cancelled", "শুধু রিজার্ভেশন বাতিল করা যায়")
    return c.db.update("boarding_stays", id, {"status": "cancelled"})


@r.post("/boarding/{id}/logs")
def add_log(id: int, kind: Literal["fed", "walk", "medicine", "note"] = Form(), note: str = Form(""), file: UploadFile | None = File(None), c: Ctx = need("care.write")):
    if c.db.get("boarding_stays", id)["status"] != "checked_in":
        fail(409, "This pet is not checked in", "এই পেট চেক-ইন করা নেই")
    if kind == "note" and not note.strip() and not file:
        fail(422, "Write something or add a photo", "কিছু লিখুন বা ছবি দিন")
    c.db.insert("boarding_logs", {"stay_id": id, "kind": kind, "note": note.strip()[:1000] or None, "photo": storage.save(file, f"boarding/{id}") if file else None})
    return logs(c.db, id)


@r.delete("/boarding-logs/{id}")
def del_log(id: int, c: Ctx = need("care.write")):
    return soft_delete(c.db, "boarding_logs", id)
