"""Appointments, visits, attachments, vaccines / deworming / checkups."""
from datetime import date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, File, Form, UploadFile
from psycopg import errors as pgerr
from pydantic import Field

from .. import messaging, storage
from ..errors import fail
from ..security import Ctx, need
from ..util import In, OptDate, OptPos, Req, Text, soft_delete

r = APIRouter(tags=["clinic"])
DHAKA = ZoneInfo("Asia/Dhaka")
FLOW = {"scheduled": {"arrived", "cancelled", "no_show"}, "arrived": {"in_progress", "cancelled", "no_show"},
        "in_progress": {"completed", "cancelled"}, "completed": set(), "cancelled": set(), "no_show": {"arrived"}}
APPT = """SELECT a.*, p.name pet_name, p.species, p.allergies, p.is_aggressive, p.behavior_alert, c.id client_id, c.name client_name, c.phone,
  u.name doctor_name, v.id visit_id FROM appointments a JOIN pets p ON p.id=a.pet_id JOIN clients c ON c.id=p.client_id JOIN users u ON u.id=a.doctor_id
  LEFT JOIN visits v ON v.appointment_id=a.id AND v.deleted_at IS NULL WHERE a.deleted_at IS NULL"""


class ApptIn(In):
    pet_id: int
    doctor_id: int
    starts_at: datetime
    minutes: int | None = Field(None, ge=5, le=480)
    type: Literal["consultation", "vaccination", "deworming", "checkup", "surgery", "followup", "emergency"] = "consultation"
    note: Text = None


class StatusIn(In):
    status: Literal["arrived", "in_progress", "completed", "cancelled", "no_show"]


class Broadcast(In):
    doctor_id: int
    day: date
    cancel: bool = False


class VisitIn(In):
    pet_id: int | None = None
    appointment_id: int | None = None
    doctor_id: int | None = None


class VisitEdit(In):
    weight_kg: OptPos = None
    temperature_f: OptPos = None
    symptoms: Text = None
    diagnosis: Text = None
    treatment_note: Text = None


class ProtocolIn(In):
    kind: Literal["vaccine", "deworming"]
    name: Req
    species: Literal["all", "dog", "cat", "other"] = "all"
    interval_value: int = Field(gt=0, le=3650)
    interval_unit: Literal["day", "month"]
    product_id: int | None = None


class DoseIn(In):
    pet_id: int
    protocol_id: int
    visit_id: int | None = None
    given_on: date
    batch_no: Text = None
    next_due: OptDate = None
    note: Text = None


class CheckupIn(In):
    pet_id: int
    visit_id: int | None = None
    checkup_on: date
    next_checkup: OptDate = None
    note: Text = None


@r.get("/doctors")
def doctors(c: Ctx = need("client.read")):
    return c.db.all("SELECT id, name FROM users WHERE role='doctor' AND is_active AND deleted_at IS NULL ORDER BY name")


# ---------- appointments ----------
@r.get("/appointments")
def appointments(start: date, end: date | None = None, doctor_id: int | None = None, c: Ctx = need("client.read")):
    return c.db.all(APPT + " AND a.branch_id=work_branch() AND a.starts_at >= %s::date AND a.starts_at < %s::date + 1 AND (%s::bigint IS NULL OR a.doctor_id=%s) ORDER BY a.starts_at",
                    [start, end or start, doctor_id, doctor_id])


def book(db, b: ApptIn, id=None):
    if b.starts_at.tzinfo is None:
        b.starts_at = b.starts_at.replace(tzinfo=DHAKA)
    end = b.starts_at + timedelta(minutes=b.minutes or int(db.settings().get("slot_minutes") or 30))
    db.get("pets", b.pet_id)
    # Lock the doctor's row: two people booking the same doctor are served one after the other.
    if not db.one("SELECT id FROM users WHERE id=%s AND role='doctor' AND is_active AND deleted_at IS NULL FOR UPDATE", [b.doctor_id]):
        fail(422, "Choose an active doctor", "সক্রিয় ডাক্তার বেছে নিন")
    if db.one("""SELECT 1 FROM appointments WHERE doctor_id=%s AND id<>%s AND deleted_at IS NULL AND status NOT IN ('cancelled','no_show')
                 AND tstzrange(starts_at,ends_at) && tstzrange(%s,%s)""", [b.doctor_id, id or 0, b.starts_at, end]):
        fail(409, "This slot is already booked", "এই স্লটটি আগেই বুক করা হয়েছে")
    d = b.model_dump(exclude={"minutes"}) | {"ends_at": end}
    return db.update("appointments", id, d) if id else db.insert("appointments", d)


@r.post("/appointments")
def create_appt(b: ApptIn, c: Ctx = need("appointment.write")):
    return book(c.db, b)


@r.put("/appointments/{id}")
def move_appt(id: int, b: ApptIn, c: Ctx = need("appointment.write")):
    if c.db.get("appointments", id, lock=True)["status"] not in ("scheduled", "arrived"):
        fail(409, "This appointment can no longer be changed", "এই অ্যাপয়েন্টমেন্ট আর বদলানো যাবে না")
    return book(c.db, b, id)


@r.post("/appointments/{id}/status")
def set_status(id: int, b: StatusIn, c: Ctx = need("appointment.status")):
    a = c.db.get("appointments", id, lock=True)
    if b.status not in FLOW[a["status"]]:
        fail(409, f"Cannot go from {a['status']} to {b.status}", "এই স্ট্যাটাস পরিবর্তন সম্ভব নয়")
    try:
        return c.db.update("appointments", id, {"status": b.status})
    except pgerr.ExclusionViolation:  # reviving a no-show whose slot was given away
        fail(409, "This slot has been given to someone else", "স্লটটি অন্য কাউকে দেওয়া হয়েছে")


@r.post("/appointments/broadcast")
def broadcast(b: Broadcast, c: Ctx = need("message.send")):
    """Doctor unexpectedly away: message everyone still waiting that day."""
    rows = c.db.all(APPT + " AND a.doctor_id=%s AND a.starts_at >= %s::date AND a.starts_at < %s::date + 1 AND a.status IN ('scheduled','arrived')",
                    [b.doctor_id, b.day, b.day])
    sent, skipped = 0, []
    for a in rows:
        cl = c.db.get("clients", a["client_id"])
        m = messaging.queue(c.db, cl, "reschedule", {"pet": a["pet_name"], "doctor": a["doctor_name"], "date": b.day.strftime("%d/%m/%Y")},
                            dedupe=f"reschedule:{a['id']}:{a['starts_at'].isoformat()}")
        if m:
            sent += 1
        else:
            already = c.db.one("SELECT 1 FROM messages WHERE dedupe_key=%s", [f"reschedule:{a['id']}:{a['starts_at'].isoformat()}"])
            skipped.append({"client": cl["name"], "phone": cl["phone"], "reason": "already_sent" if already else "no_consent" if not cl["opt_in"] else "no_address"})
        if b.cancel:
            c.db.update("appointments", a["id"], {"status": "cancelled"})
    return {"appointments": len(rows), "queued": sent, "skipped": skipped}


# ---------- visits ----------
@r.post("/visits")
def start_visit(b: VisitIn, c: Ctx = need("clinical.write")):
    db = c.db
    doctor = c.user["id"] if c.user["role"] == "doctor" else b.doctor_id
    if b.appointment_id:
        a = db.get("appointments", b.appointment_id, lock=True)
        v = db.one("SELECT * FROM visits WHERE appointment_id=%s AND deleted_at IS NULL", [a["id"]])
        if v:
            return v
        if a["status"] not in ("scheduled", "arrived", "in_progress"):
            fail(409, "This appointment is closed", "এই অ্যাপয়েন্টমেন্ট বন্ধ")
        if a["status"] != "in_progress":
            db.update("appointments", a["id"], {"status": "in_progress"})
        return db.insert("visits", {"appointment_id": a["id"], "pet_id": a["pet_id"], "doctor_id": doctor or a["doctor_id"]})
    if not b.pet_id or not doctor:
        fail(422, "Pet and doctor are required", "পেট ও ডাক্তার প্রয়োজন")
    db.get("pets", b.pet_id)
    return db.insert("visits", {"pet_id": b.pet_id, "doctor_id": doctor})


@r.get("/visits/{id}")
def get_visit(id: int, c: Ctx = need("clinical.read")):
    db = c.db
    v = db.get("visits", id)
    v["doctor_name"] = db.val("SELECT name FROM users WHERE id=%s", [v["doctor_id"]])
    v["appointment"] = db.one("SELECT id, status, type FROM appointments WHERE id=%s", [v["appointment_id"]])
    v["pet"] = db.one("SELECT * FROM pets WHERE id=%s", [v["pet_id"]])
    v["pet"]["photo_url"] = storage.url(v["pet"]["profile_photo"])
    v["pet"]["last_weight"] = db.val("SELECT weight_kg FROM visits WHERE pet_id=%s AND weight_kg IS NOT NULL AND deleted_at IS NULL ORDER BY visit_at DESC LIMIT 1", [v["pet_id"]])
    v["client"] = db.one("SELECT id, name, phone FROM clients WHERE id=%s", [v["pet"]["client_id"]])
    v["attachments"] = db.all("SELECT * FROM visit_attachments WHERE visit_id=%s AND deleted_at IS NULL ORDER BY id", [id])
    for a in v["attachments"]:
        a["url"] = storage.url(a["file_path"])
    v["prescriptions"] = db.all("""SELECT r.*, (SELECT id FROM prescriptions n WHERE n.parent_prescription_id=r.id AND n.deleted_at IS NULL) next_id,
        coalesce((SELECT json_agg(i ORDER BY i.id) FROM prescription_items i WHERE i.prescription_id=r.id AND i.deleted_at IS NULL),'[]') items
        FROM prescriptions r WHERE visit_id=%s AND deleted_at IS NULL ORDER BY id""", [id])
    v["vaccinations"] = db.all("SELECT * FROM vaccinations_deworming WHERE visit_id=%s AND deleted_at IS NULL ORDER BY id", [id])
    return v


def own_visit(c, id):
    v = c.db.get("visits", id, lock=True)
    if c.user["role"] == "doctor" and v["doctor_id"] != c.user["id"]:
        fail(403, "This visit belongs to another doctor", "ভিজিটটি অন্য ডাক্তারের")
    return v


@r.put("/visits/{id}")
def edit_visit(id: int, b: VisitEdit, c: Ctx = need("clinical.write")):
    own_visit(c, id)
    return c.db.update("visits", id, b.model_dump())


@r.post("/visits/{id}/complete")
def complete(id: int, c: Ctx = need("clinical.write")):
    v = own_visit(c, id)
    if v["appointment_id"]:
        c.db.run("UPDATE appointments SET status='completed' WHERE id=%s AND status='in_progress'", [v["appointment_id"]])
    return {"ok": True}


@r.post("/visits/{id}/attachments")
def attach(id: int, file: UploadFile = File(), kind: Literal["xray", "lab", "other"] = Form("lab"), note: str = Form(""), c: Ctx = need("clinical.write")):
    c.db.get("visits", id)
    key = storage.save(file, f"visits/{id}", allow_pdf=True)
    a = c.db.insert("visit_attachments", {"visit_id": id, "kind": kind, "file_path": key, "file_name": (file.filename or "file")[:200], "note": note[:500] or None})
    return {**a, "url": storage.url(key)}


@r.delete("/attachments/{id}")
def detach(id: int, c: Ctx = need("clinical.write")):
    return soft_delete(c.db, "visit_attachments", id)


# ---------- trackers ----------
@r.get("/protocols")
def protocols(c: Ctx = need("clinical.read")):
    return c.db.all("SELECT pr.*, p.name product_name FROM protocols pr LEFT JOIN products p ON p.id=pr.product_id WHERE pr.deleted_at IS NULL ORDER BY pr.kind DESC, pr.name")


@r.post("/protocols")
def add_protocol(b: ProtocolIn, c: Ctx = need("protocol.write")):
    return c.db.insert("protocols", b.model_dump())


@r.put("/protocols/{id}")
def edit_protocol(id: int, b: ProtocolIn, c: Ctx = need("protocol.write")):
    c.db.get("protocols", id)
    return c.db.update("protocols", id, b.model_dump())


@r.delete("/protocols/{id}")
def del_protocol(id: int, c: Ctx = need("protocol.write")):
    return soft_delete(c.db, "protocols", id)


@r.post("/vaccinations")
def give_dose(b: DoseIn, c: Ctx = need("clinical.write")):
    db = c.db
    pr = db.get("protocols", b.protocol_id)
    db.get("pets", b.pet_id)
    if b.visit_id and db.get("visits", b.visit_id)["pet_id"] != b.pet_id:
        fail(422, "Visit belongs to another pet", "ভিজিটটি অন্য পেটের")
    due = b.next_due or db.val("SELECT (%s::date + make_interval(days=>%s, months=>%s))::date", [
        b.given_on, pr["interval_value"] if pr["interval_unit"] == "day" else 0, pr["interval_value"] if pr["interval_unit"] == "month" else 0])
    return db.insert("vaccinations_deworming", {**b.model_dump(exclude={"next_due"}), "next_due": due, "kind": pr["kind"], "name": pr["name"],
                                                "doctor_id": c.user["id"] if c.user["role"] == "doctor" else None})


@r.delete("/vaccinations/{id}")
def del_dose(id: int, c: Ctx = need("clinical.write")):
    return soft_delete(c.db, "vaccinations_deworming", id)


@r.post("/checkups")
def add_checkup(b: CheckupIn, c: Ctx = need("clinical.write")):
    c.db.get("pets", b.pet_id)
    return c.db.insert("checkups", b.model_dump())


@r.get("/dues")
def dues(c: Ctx = need("clinical.read")):
    q = "SELECT *, due_on - current_date AS days FROM dues WHERE "
    return {"upcoming": c.db.all(q + "due_on BETWEEN current_date AND current_date+7 ORDER BY due_on, pet_name"),
            "overdue": c.db.all(q + "due_on < current_date ORDER BY due_on DESC LIMIT 300")}
