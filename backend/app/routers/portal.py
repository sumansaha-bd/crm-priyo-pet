"""Client side: online booking for everyone, and an app for clients who sign in. Never reveals whether a phone number is known."""
import hashlib
import hmac
import logging
import secrets
import time
from datetime import date, datetime, timedelta
from datetime import time as clock
from typing import Literal

import jwt
from fastapi import APIRouter, Request, Response
from pydantic import Field

from .. import gateways, messaging, pdf, storage
from ..config import cfg
from ..db import session
from ..errors import fail
from ..security import Ctx, need
from ..util import In, OptDate, OptNum, Phone, Req, Text
from . import care, clinic
from .loyalty import summary

r = APIRouter(tags=["client portal"])
log = logging.getLogger("portal")
COOKIE, DAYS, HORIZON = "priyo_client", 30, 60
KEY = hashlib.sha256(b"client-portal|" + cfg.secret_key.encode()).hexdigest()  # a client's token can never pass as a staff session


def token(client, seconds, use):
    return jwt.encode({"sub": str(client["id"]), "v": client["portal_version"], "use": use, "exp": int(time.time()) + seconds}, KEY, "HS256")


def read(db, tok, use):
    try:
        t = jwt.decode(tok or "", KEY, ["HS256"])
    except jwt.PyJWTError:
        return None
    if t.get("use") != use:
        return None
    return db.one("SELECT * FROM clients WHERE id=%s AND portal_version=%s AND deleted_at IS NULL", [int(t["sub"]), t["v"]])


def me(db, req, required=True):
    c = read(db, req.cookies.get(COOKIE), "session")
    return c or (fail(401, "Please sign in", "অনুগ্রহ করে লগইন করুন") if required else None)


def signed_in(res, client):
    res.set_cookie(COOKIE, token(client, DAYS * 86400, "session"), httponly=True, samesite="lax", secure=not cfg.dev, max_age=DAYS * 86400, path="/")


def is_open(db):
    s = db.settings()
    if s.get("portal_enabled") != "1":
        fail(403, "Online booking is closed. Please call the clinic", "অনলাইন বুকিং বন্ধ আছে। ক্লিনিকে ফোন করুন")
    return s


def can_send_code():
    return not cfg.messaging_dry_run and bool(cfg.sms_url or (cfg.wa_token and cfg.wa_phone_number_id))


class PhoneIn(In):
    phone: Phone


class CodeIn(In):
    phone: Phone
    code: Req


class LinkIn(In):
    token: Req


class BookIn(In):
    branch_id: int
    kind: Literal["consultation", "vaccination", "deworming", "checkup", "followup", "grooming", "boarding"]
    doctor_id: int | None = None
    starts_at: datetime
    until: OptDate = None  # boarding only
    pet_id: int | None = None  # signed-in clients
    name: Text = None
    phone: Text = None
    pet_name: Text = None
    species: Literal["dog", "cat", "other"] = "dog"
    note: Text = None
    consent: bool = False


@r.get("/portal/info")
def info(req: Request):
    with session() as db:
        s = db.settings()
        c = me(db, req, False)
        return {**{k: s.get(k, "") for k in ("clinic_name", "clinic_name_bn", "clinic_phone", "clinic_address", "open_time", "close_time", "slot_minutes")}, "logo": storage.url(s.get("logo")),
                "open": s.get("portal_enabled") == "1", "signed_in": bool(c), "can_send_code": can_send_code(), "today": db.val("SELECT current_date"), "horizon": HORIZON,
                "branches": db.all("SELECT id, name, name_bn, address, phone FROM branches WHERE is_active AND deleted_at IS NULL ORDER BY id"),
                "doctors": db.all("SELECT id, name, branch_id FROM users WHERE role='doctor' AND is_active AND deleted_at IS NULL ORDER BY name")}


def free_slots(db, doctor_id, day):
    s = db.settings()
    step = int(s.get("slot_minutes") or 30)
    a, z = (datetime.combine(day, clock.fromisoformat(s[k]), clinic.DHAKA) for k in ("open_time", "close_time"))
    busy = db.all("SELECT starts_at, ends_at FROM appointments WHERE doctor_id=%s AND deleted_at IS NULL AND status NOT IN ('cancelled','no_show') AND ends_at>%s AND starts_at<%s", [doctor_id, a, z])
    busy += [{"starts_at": x["starts_at"], "ends_at": x["starts_at"] + timedelta(minutes=step)} for x in
             db.all("SELECT starts_at FROM booking_requests WHERE doctor_id=%s AND status='pending' AND deleted_at IS NULL AND starts_at>=%s AND starts_at<%s", [doctor_id, a, z])]
    out, now = [], datetime.now(clinic.DHAKA) + timedelta(minutes=30)
    while a + timedelta(minutes=step) <= z:
        e = a + timedelta(minutes=step)
        if a >= now and not any(x["starts_at"] < e and x["ends_at"] > a for x in busy):
            out.append(a)
        a = e
    return out


@r.get("/portal/slots")
def slots(doctor_id: int, day: date):
    """Free times only; never who has the others."""
    with session() as db:
        is_open(db)
        if not 0 <= (day - db.val("SELECT current_date")).days <= HORIZON or not db.one("SELECT 1 FROM users WHERE id=%s AND role='doctor' AND is_active AND deleted_at IS NULL", [doctor_id]):
            return []
        return [x.strftime("%H:%M") for x in free_slots(db, doctor_id, day)]


@r.post("/portal/bookings")
def book(b: BookIn, req: Request):
    from ..util import norm_phone
    ip = hmac.new(KEY.encode(), (req.client.host if req.client else "?").encode(), hashlib.sha256).hexdigest()[:24]
    with session() as db:
        is_open(db)
        c = me(db, req, False)
        d = b.model_dump() | {"ip_hash": ip}
        if c:
            pet = db.get("pets", b.pet_id or 0)
            if pet["client_id"] != c["id"]:
                fail(404, "Pet not found", "পেট পাওয়া যায়নি")
            d |= {"client_id": c["id"], "name": c["name"], "phone": c["phone"], "pet_name": pet["name"], "species": pet["species"], "consent": c["opt_in"]}
        else:
            d |= {"pet_id": None, "phone": norm_phone(b.phone)}
            if not b.name or not d["phone"] or not b.pet_name:
                fail(422, "Name, a valid phone number and the pet's name are required", "নাম, সঠিক ফোন নম্বর ও পেটের নাম দিন")
            if max(len(b.name), len(b.pet_name)) > 100:
                fail(422, "The name is too long", "নামটি বেশি বড়")
        if len(b.note or "") > 500:
            fail(422, "The note is too long", "নোটটি বেশি বড়")
        db.run("SELECT pg_advisory_xact_lock(715003)")
        if not db.one("SELECT 1 FROM branches WHERE id=%s AND is_active AND deleted_at IS NULL", [b.branch_id]):
            fail(422, "Choose a branch", "শাখা বেছে নিন")
        if db.val("SELECT count(*) FROM booking_requests WHERE phone=%s AND status='pending'", [d["phone"]]) >= 3 or \
                db.val("SELECT count(*) FROM booking_requests WHERE ip_hash=%s AND created_at>now()-interval '1 hour'", [ip]) >= 10:
            fail(429, "You already have requests waiting. Please call the clinic", "আপনার আগের অনুরোধ অপেক্ষায় আছে। ক্লিনিকে ফোন করুন")
        at = b.starts_at if b.starts_at.tzinfo else b.starts_at.replace(tzinfo=clinic.DHAKA)
        d["starts_at"] = at = at.astimezone(clinic.DHAKA)
        days = (at.date() - db.val("SELECT current_date")).days
        if not 0 <= days <= HORIZON or (b.kind != "boarding" and at < datetime.now(clinic.DHAKA)):
            fail(422, f"Choose a date within {HORIZON} days", f"{HORIZON} দিনের মধ্যে একটি তারিখ বেছে নিন")
        if b.kind == "boarding":
            if not b.until or not 0 < (b.until - at.date()).days <= 90:
                fail(422, "Choose the date you will collect your pet", "পেট ফেরত নেওয়ার তারিখ দিন")
            d["doctor_id"] = None
        else:
            d["until"] = None
            if b.kind == "grooming":
                d["doctor_id"] = None
            elif not b.doctor_id or not db.one("SELECT 1 FROM users WHERE id=%s AND role='doctor' AND is_active AND deleted_at IS NULL", [b.doctor_id]) or at not in free_slots(db, b.doctor_id, at.date()):
                fail(409, "That time has just been taken. Choose another", "সময়টি এইমাত্র নেওয়া হয়ে গেছে। অন্য সময় বেছে নিন")
        x = db.insert("booking_requests", d)
        return {"id": x["id"], "status": x["status"]}


# ---------- signing in ----------
def hashed(client_id, code):
    return hmac.new(KEY.encode(), f"{client_id}|{code}".encode(), hashlib.sha256).hexdigest()


@r.post("/portal/code")
def send_code(b: PhoneIn):
    if not can_send_code():
        fail(409, "Codes cannot be sent yet. Ask the clinic for your sign-in link", "কোড পাঠানো এখনো চালু হয়নি। ক্লিনিক থেকে লগইন লিংক নিন")
    with session() as db:
        c = db.one("SELECT * FROM clients WHERE phone=%s AND deleted_at IS NULL FOR UPDATE", [b.phone])
        if c and db.val("SELECT count(*) FROM portal_codes WHERE client_id=%s AND created_at>now()-interval '1 hour'", [c["id"]]) < 3:
            code = f"{secrets.randbelow(1_000_000):06d}"
            db.insert("portal_codes", {"client_id": c["id"], "code_hash": hashed(c["id"], code), "expires_at": db.val("SELECT now()+interval '10 minutes'")})
            db.after_commit.append(lambda: deliver(b.phone, code))
    return {"ok": True}


def deliver(phone, code):
    """Not stored in the message list, where staff could read it."""
    text = f"{code} আপনার লগইন কোড। ১০ মিনিট পর্যন্ত চলবে। কাউকে বলবেন না।"
    try:
        if cfg.sms_url:
            messaging.send_sms(phone, text)
        else:
            messaging.send_whatsapp(phone, {"body": "{code}", "wa_template": "priyo_login_code", "wa_language": "bn", "otp": True}, {"code": code})
    except Exception as e:
        log.warning("sign-in code was not delivered: %s", type(e).__name__)


@r.post("/portal/verify")
def verify(b: CodeIn, res: Response):
    ok = None
    with session() as db:  # a wrong try must be saved, so the error is raised afterwards
        c = db.one("SELECT * FROM clients WHERE phone=%s AND deleted_at IS NULL", [b.phone])
        x = c and db.one("SELECT * FROM portal_codes WHERE client_id=%s AND deleted_at IS NULL ORDER BY id DESC LIMIT 1 FOR UPDATE", [c["id"]])
        if x and x["attempts"] < 5 and db.val("SELECT %s>now()", [x["expires_at"]]):
            if hmac.compare_digest(x["code_hash"], hashed(c["id"], b.code)):
                db.run("UPDATE portal_codes SET deleted_at=now() WHERE client_id=%s", [c["id"]])
                ok = c
            else:
                db.run("UPDATE portal_codes SET attempts=attempts+1 WHERE id=%s", [x["id"]])
    if not ok:
        fail(401, "Wrong or expired code", "কোডটি ভুল বা মেয়াদ শেষ")
    signed_in(res, ok)
    return {"ok": True}


@r.post("/portal/link")
def use_link(b: LinkIn, res: Response):
    with session() as db:
        c = read(db, b.token, "link")
    if not c:
        fail(401, "This link has expired. Ask the clinic for a new one", "লিংকের মেয়াদ শেষ। ক্লিনিক থেকে নতুন লিংক নিন")
    signed_in(res, c)
    return {"ok": True}


@r.post("/portal/logout")
def logout(res: Response):
    res.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@r.post("/clients/{id}/portal-link")
def make_link(id: int, c: Ctx = need("client.write")):
    """For staff to hand to a client whose identity they know."""
    return {"url": f"{cfg.base_url}/portal/login#{token(c.db.get('clients', id), 48 * 3600, 'link')}", "hours": 48}


@r.post("/clients/{id}/portal-reset")
def reset(id: int, c: Ctx = need("client.write")):
    """Signs the client out on every phone and cancels old links."""
    c.db.get("clients", id, lock=True)
    c.db.run("UPDATE clients SET portal_version=portal_version+1 WHERE id=%s", [id])
    return {"ok": True}


# ---------- signed-in client ----------
@r.get("/portal/me")
def home(req: Request):
    with session() as db:
        c = me(db, req)
        id = c["id"]
        pets = db.all("SELECT id, name, species, breed, sex, dob, allergies, profile_photo FROM pets WHERE client_id=%s AND deleted_at IS NULL AND NOT is_deceased ORDER BY id", [id])
        for p in pets:
            p["photo_url"] = storage.url(p.pop("profile_photo"))
            p["dues"] = db.all("SELECT kind, name, due_on, due_on<current_date overdue FROM dues WHERE pet_id=%s ORDER BY due_on", [p["id"]])
            p["vaccinations"] = db.all("SELECT kind, name, given_on, next_due FROM vaccinations_deworming WHERE pet_id=%s AND deleted_at IS NULL ORDER BY given_on DESC LIMIT 30", [p["id"]])
            p["prescriptions"] = db.all("""SELECT r.id, r.rx_date, u.name doctor_name FROM prescriptions r JOIN visits v ON v.id=r.visit_id JOIN users u ON u.id=r.doctor_id WHERE v.pet_id=%s AND r.status='final'
                AND r.deleted_at IS NULL AND NOT EXISTS (SELECT 1 FROM prescriptions n WHERE n.parent_prescription_id=r.id AND n.status='final') ORDER BY r.id DESC LIMIT 30""", [p["id"]])
        stays = db.all("""SELECT s.id, p.name pet_name, s.check_in, s.check_out FROM boarding_stays s JOIN pets p ON p.id=s.pet_id WHERE p.client_id=%s AND s.status='checked_in' AND s.deleted_at IS NULL""", [id])
        for x in stays:
            x["logs"] = [{k: l[k] for k in ("id", "kind", "note", "url", "created_at")} for l in care.logs(db, x["id"])[:20]]
        rw = summary(db, id)
        return {"name": c["name"], "phone": c["phone"], "opt_in": c["opt_in"], "pets": pets, "stays": stays, "points": rw["points"], "point_value": rw["point_value"],
                "memberships": [{k: m[k] for k in ("id", "name", "pet_name", "starts_on", "ends_on", "service_discount", "product_discount", "benefits")} for m in rw["memberships"] if m["current"] and m["invoice_status"] == "paid"],
                "upcoming": db.all("""SELECT * FROM (SELECT a.starts_at, a.type kind, a.status, p.name pet_name, u.name doctor_name FROM appointments a JOIN pets p ON p.id=a.pet_id JOIN users u ON u.id=a.doctor_id
                      WHERE p.client_id=%(c)s AND a.deleted_at IS NULL AND a.starts_at>=current_date AND a.status IN ('scheduled','arrived','in_progress')
                    UNION ALL SELECT g.starts_at, 'grooming', g.status, p.name, NULL FROM grooming_jobs g JOIN pets p ON p.id=g.pet_id
                      WHERE p.client_id=%(c)s AND g.deleted_at IS NULL AND g.starts_at>=current_date AND g.status IN ('scheduled','arrived','in_progress')
                    UNION ALL SELECT s.check_in::timestamptz, 'boarding', s.status, p.name, NULL FROM boarding_stays s JOIN pets p ON p.id=s.pet_id
                      WHERE p.client_id=%(c)s AND s.deleted_at IS NULL AND s.status='reserved' AND s.check_out>current_date) x ORDER BY starts_at""", {"c": id}),
                "requests": db.all("SELECT id, kind, starts_at, until, pet_name, status, reply FROM booking_requests WHERE client_id=%s AND deleted_at IS NULL AND (status='pending' OR (status='declined' AND updated_at>now()-interval '7 days')) ORDER BY id DESC LIMIT 20", [id]),
                "invoices": db.all("SELECT id, invoice_no, invoice_date, total, returned, total-returned-paid due, status, qr_hash FROM invoices WHERE client_id=%s AND deleted_at IS NULL ORDER BY id DESC LIMIT 50", [id]),
                "gateways": gateways.available()}


@r.post("/portal/bookings/{id}/cancel")
def cancel(id: int, req: Request):
    with session() as db:
        c = me(db, req)
        if not db.run("UPDATE booking_requests SET status='cancelled' WHERE id=%s AND client_id=%s AND status='pending'", [id, c["id"]]):
            fail(409, "This request can no longer be cancelled", "এই অনুরোধ আর বাতিল করা যাবে না")
        return {"ok": True}


@r.get("/portal/{kind}/{id}/pdf")
def document(kind: Literal["invoice", "prescription"], id: int, req: Request):
    with session() as db:
        c = me(db, req)
        if kind == "invoice":
            mine = db.one("SELECT 1 FROM invoices WHERE id=%s AND client_id=%s AND deleted_at IS NULL", [id, c["id"]])
        else:
            mine = db.one("""SELECT 1 FROM prescriptions r JOIN visits v ON v.id=r.visit_id JOIN pets p ON p.id=v.pet_id WHERE r.id=%s AND p.client_id=%s AND r.status='final' AND r.deleted_at IS NULL""", [id, c["id"]])
        if not mine:
            fail(404, "Not found", "পাওয়া যায়নি")
        return pdf.invoice(db, id, "a4") if kind == "invoice" else pdf.prescription(db, id)


# ---------- staff side of booking requests ----------
class Confirm(In):
    starts_at: datetime
    client_id: int | None = None  # empty: match by phone, or register a new client
    pet_id: int | None = None
    doctor_id: int | None = None
    product_id: int | None = None
    groomer_id: int | None = None
    kennel_id: int | None = None
    until: OptDate = None
    minutes: int | None = Field(None, ge=5, le=480)
    price: OptNum = None


class Decline(In):
    reply: Text = None


@r.get("/bookings")
def bookings(status: str = "pending", c: Ctx = need("care.read")):
    rows = c.db.all("""SELECT b.*, u.name doctor_name, k.id known_id, k.name known_name, (SELECT json_agg(json_build_object('id',p.id,'name',p.name,'species',p.species) ORDER BY p.id) FROM pets p WHERE p.client_id=k.id AND p.deleted_at IS NULL) known_pets
        FROM booking_requests b LEFT JOIN users u ON u.id=b.doctor_id LEFT JOIN clients k ON k.deleted_at IS NULL AND (k.id=b.client_id OR (b.client_id IS NULL AND k.phone=b.phone))
        WHERE b.branch_id=work_branch() AND b.deleted_at IS NULL AND (%s='' OR b.status=%s) ORDER BY b.starts_at LIMIT 200""", [status, status])
    for x in rows:
        x.pop("ip_hash")
    return rows


@r.post("/bookings/{id}/confirm")
def confirm(id: int, b: Confirm, c: Ctx = need("appointment.write")):
    db = c.db
    q = db.get("booking_requests", id, lock=True)
    if q["status"] != "pending":
        fail(409, "This request has already been answered", "এই অনুরোধের উত্তর আগেই দেওয়া হয়েছে")
    db.set_branch(q["branch_id"])
    cid = q["client_id"] or b.client_id
    cl = db.get("clients", cid) if cid else db.one("SELECT * FROM clients WHERE phone=%s AND deleted_at IS NULL", [q["phone"]])
    if not cl:
        cl = db.insert("clients", {"name": q["name"], "phone": q["phone"], "opt_in": q["consent"], "opt_changed_at": db.val("SELECT now()"), "note": "Online booking"})
    pid = q["pet_id"] or b.pet_id
    pet = db.get("pets", pid) if pid else db.one("SELECT * FROM pets WHERE client_id=%s AND lower(name)=lower(%s) AND species=%s AND deleted_at IS NULL", [cl["id"], q["pet_name"], q["species"]])
    if not pet:
        pet = db.insert("pets", {"client_id": cl["id"], "name": q["pet_name"], "species": q["species"]})
    if pet["client_id"] != cl["id"]:
        fail(422, "Pet belongs to another client", "পেটটি অন্য ক্লায়েন্টের")
    link = {}
    if q["kind"] == "grooming":
        if not b.product_id:
            fail(422, "Choose the grooming service", "গ্রুমিং সার্ভিস বেছে নিন")
        link["grooming_id"] = care.book_grooming(db, care.GroomIn(pet_id=pet["id"], product_id=b.product_id, groomer_id=b.groomer_id, starts_at=b.starts_at, minutes=max(b.minutes or 60, 10), price=b.price, instructions=q["note"]))["id"]
    elif q["kind"] == "boarding":
        if not b.kennel_id:
            fail(422, "Choose a kennel", "কেনেল বেছে নিন")
        day = (b.starts_at if b.starts_at.tzinfo else b.starts_at.replace(tzinfo=clinic.DHAKA)).astimezone(clinic.DHAKA).date()
        link["stay_id"] = care.book_stay(db, care.StayIn(pet_id=pet["id"], kennel_id=b.kennel_id, check_in=day, check_out=b.until or q["until"], daily_rate=b.price, note=q["note"]))["id"]
    else:
        link["appointment_id"] = clinic.book(db, clinic.ApptIn(pet_id=pet["id"], doctor_id=b.doctor_id or q["doctor_id"], starts_at=b.starts_at, minutes=b.minutes, type=q["kind"], note=q["note"]))["id"]
    db.update("booking_requests", id, {"status": "confirmed", "client_id": cl["id"], "pet_id": pet["id"], **link})
    when = b.starts_at.astimezone(clinic.DHAKA) if b.starts_at.tzinfo else b.starts_at
    sent = messaging.queue(db, cl, "booking_confirmed", {"pet": pet["name"], "date": when.strftime("%d/%m/%Y" if q["kind"] == "boarding" else "%d/%m/%Y %I:%M %p")}, dedupe=f"booking:{id}")
    return {**link, "client_id": cl["id"], "notified": bool(sent)}


@r.post("/bookings/{id}/decline")
def decline(id: int, b: Decline, c: Ctx = need("appointment.write")):
    q = c.db.get("booking_requests", id, lock=True)
    if q["status"] != "pending":
        fail(409, "This request has already been answered", "এই অনুরোধের উত্তর আগেই দেওয়া হয়েছে")
    c.db.update("booking_requests", id, {"status": "declined", "reply": b.reply})
    cl = q["client_id"] and c.db.get("clients", q["client_id"])
    sent = cl and messaging.queue(c.db, cl, "booking_declined", {"text": b.reply or "", "date": q["starts_at"].astimezone(clinic.DHAKA).strftime("%d/%m/%Y")}, dedupe=f"booking:{id}")
    return {"notified": bool(sent)}
