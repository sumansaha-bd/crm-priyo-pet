from typing import Literal

from fastapi import APIRouter, File, Form, UploadFile

from .. import storage
from ..errors import fail
from ..security import Ctx, need
from ..util import In, OptDate, OptEmail, OptPhone, Phone, Req, Text, like, norm_phone, soft_delete

r = APIRouter(tags=["clients & pets"])


class PetIn(In):
    name: Req
    species: Literal["dog", "cat", "other"]
    breed: Text = None
    sex: Literal["male", "female", "unknown"] = "unknown"
    dob: OptDate = None
    color: Text = None
    microchip: Text = None
    allergies: Text = None
    behavior_alert: Text = None
    is_aggressive: bool = False
    is_deceased: bool = False


class ClientIn(In):
    name: Req
    phone: Phone
    whatsapp: OptPhone = None
    email: OptEmail = None
    address: Text = None
    note: Text = None
    opt_in: bool = False


class Registration(ClientIn):
    pets: list[PetIn] = []


def dup(db, phone, exclude=0):
    return db.one("SELECT id, name, phone FROM clients WHERE phone=%s AND id<>%s AND deleted_at IS NULL", [phone, exclude])


def reject_dup(db, phone, exclude=0):
    d = dup(db, phone, exclude)
    if d:
        fail(409, f"This phone already belongs to {d['name']}", f"এই ফোন নম্বরে আগেই অ্যাকাউন্ট আছে: {d['name']}", client_id=d["id"])


@r.get("/search")
def search(q: str, c: Ctx = need("client.read")):
    """Name, phone or pet name; backed by pg_trgm indexes."""
    if len(q.strip()) < 2:
        return []
    phone = norm_phone(q)
    return c.db.all("""
      WITH hit AS (SELECT id, max(s) s FROM (
          SELECT id, similarity(name,%(q)s) + 0.2 s FROM clients WHERE deleted_at IS NULL AND (name ILIKE %(l)s OR name %% %(q)s)
          UNION ALL SELECT id, 1.5 FROM clients WHERE deleted_at IS NULL AND phone LIKE %(p)s
          UNION ALL SELECT client_id, similarity(name,%(q)s) + 0.1 FROM pets WHERE deleted_at IS NULL AND (name ILIKE %(l)s OR name %% %(q)s)
        ) x GROUP BY id ORDER BY s DESC LIMIT 30)
      SELECT c.id, c.name, c.phone, coalesce((SELECT json_agg(json_build_object('id',p.id,'name',p.name,'species',p.species) ORDER BY p.id)
        FROM pets p WHERE p.client_id=c.id AND p.deleted_at IS NULL),'[]') pets
      FROM hit JOIN clients c USING(id) WHERE c.deleted_at IS NULL ORDER BY hit.s DESC, c.name""",
                    {"q": q.strip(), "l": like(q), "p": like(phone or q)})


@r.get("/clients")
def list_clients(page: int = 1, c: Ctx = need("client.read")):
    return {"total": c.db.val("SELECT count(*) FROM clients WHERE deleted_at IS NULL"), "rows": c.db.all("""
      SELECT c.id, c.name, c.phone, coalesce((SELECT json_agg(json_build_object('id',p.id,'name',p.name,'species',p.species) ORDER BY p.id)
        FROM pets p WHERE p.client_id=c.id AND p.deleted_at IS NULL),'[]') pets
      FROM clients c WHERE deleted_at IS NULL ORDER BY id DESC LIMIT 30 OFFSET %s""", [(max(page, 1) - 1) * 30])}


@r.get("/clients/check-phone")
def check_phone(phone: str, exclude: int = 0, c: Ctx = need("client.read")):
    p = norm_phone(phone)
    return {"valid": bool(p), "duplicate": dup(c.db, p, exclude) if p else None}


@r.post("/clients")
def create_client(b: Registration, c: Ctx = need("client.write")):
    reject_dup(c.db, b.phone)
    d = b.model_dump(exclude={"pets"})
    cl = c.db.insert("clients", d)
    cl["pets"] = [c.db.insert("pets", {**p.model_dump(), "client_id": cl["id"]}) for p in b.pets]
    return cl


@r.get("/clients/{id}")
def get_client(id: int, c: Ctx = need("client.read")):
    cl = c.db.get("clients", id)
    cl["pets"] = c.db.all("SELECT * FROM pets WHERE client_id=%s AND deleted_at IS NULL ORDER BY id", [id])
    for p in cl["pets"]:
        p["photo_url"] = storage.url(p["profile_photo"])
    cl["due"] = c.db.val("SELECT coalesce(sum(total-returned-paid),0) FROM invoices WHERE client_id=%s", [id])
    cl["last_visit"] = c.db.one("""SELECT v.id, v.visit_at, v.diagnosis, p.name pet_name, u.name doctor_name FROM visits v JOIN pets p ON p.id=v.pet_id
        JOIN users u ON u.id=v.doctor_id WHERE p.client_id=%s AND v.deleted_at IS NULL ORDER BY visit_at DESC LIMIT 1""", [id])
    cl["invoices"] = c.db.all("""SELECT id, invoice_no, invoice_date, total, returned, paid, status FROM invoices WHERE client_id=%s
        ORDER BY id DESC LIMIT 50""", [id]) if c.can("invoice.read") else []
    cl["messages"] = c.db.all("SELECT id, channel, content, status, created_at FROM messages WHERE client_id=%s ORDER BY id DESC LIMIT 20", [id])
    return cl


@r.put("/clients/{id}")
def update_client(id: int, b: ClientIn, c: Ctx = need("client.write")):
    old = c.db.get("clients", id, lock=True)
    reject_dup(c.db, b.phone, id)
    d = b.model_dump()
    if d["opt_in"] != old["opt_in"]:
        d["opt_changed_at"] = c.db.val("SELECT now()")
    return c.db.update("clients", id, d)


@r.delete("/clients/{id}")
def delete_client(id: int, c: Ctx = need("user.manage")):
    if c.db.val("SELECT sum(total-returned-paid) FROM invoices WHERE client_id=%s", [id]):
        fail(409, "This client has unpaid dues", "এই ক্লায়েন্টের বকেয়া আছে")
    c.db.run("UPDATE pets SET deleted_at=now() WHERE client_id=%s AND deleted_at IS NULL", [id])
    return soft_delete(c.db, "clients", id)


@r.post("/clients/{id}/pets")
def add_pet(id: int, b: PetIn, c: Ctx = need("pet.write")):
    c.db.get("clients", id)
    return c.db.insert("pets", {**b.model_dump(), "client_id": id})


@r.put("/pets/{id}")
def update_pet(id: int, b: PetIn, c: Ctx = need("pet.write")):
    c.db.get("pets", id)
    return c.db.update("pets", id, b.model_dump())


@r.delete("/pets/{id}")
def delete_pet(id: int, c: Ctx = need("user.manage")):
    return soft_delete(c.db, "pets", id)


@r.get("/pets/{id}")
def get_pet(id: int, c: Ctx = need("clinical.read")):
    db = c.db
    p = db.get("pets", id)
    p["photo_url"] = storage.url(p["profile_photo"])
    p["client"] = db.one("SELECT id, name, phone, opt_in FROM clients WHERE id=%s", [p["client_id"]])
    p["photos"] = db.all("SELECT * FROM pet_photos WHERE pet_id=%s AND deleted_at IS NULL ORDER BY taken_on DESC, id DESC", [id])
    for f in p["photos"]:
        f["url"] = storage.url(f["file_path"])
    p["visits"] = db.all("""SELECT v.*, u.name doctor_name FROM visits v JOIN users u ON u.id=v.doctor_id
                            WHERE pet_id=%s AND v.deleted_at IS NULL ORDER BY visit_at DESC""", [id])
    p["vaccinations"] = db.all("""SELECT v.*, u.name doctor_name FROM vaccinations_deworming v LEFT JOIN users u ON u.id=v.doctor_id
                                  WHERE pet_id=%s AND v.deleted_at IS NULL ORDER BY given_on DESC, v.id DESC""", [id])
    p["checkups"] = db.all("SELECT * FROM checkups WHERE pet_id=%s AND deleted_at IS NULL ORDER BY checkup_on DESC", [id])
    p["prescriptions"] = db.all("""SELECT r.id, r.visit_id, r.version_number, r.status, r.rx_date, u.name doctor_name,
        (SELECT string_agg(medicine_name, ', ' ORDER BY i.id) FROM prescription_items i WHERE i.prescription_id=r.id AND i.deleted_at IS NULL) medicines
        FROM prescriptions r JOIN visits v ON v.id=r.visit_id JOIN users u ON u.id=r.doctor_id
        WHERE v.pet_id=%s AND r.deleted_at IS NULL ORDER BY r.id DESC""", [id])
    p["attachments"] = db.all("""SELECT a.* FROM visit_attachments a JOIN visits v ON v.id=a.visit_id
        WHERE v.pet_id=%s AND a.deleted_at IS NULL ORDER BY a.id DESC""", [id])
    for a in p["attachments"]:
        a["url"] = storage.url(a["file_path"])
    p["dues"] = db.all("SELECT kind, name, due_on, due_on < current_date overdue FROM dues WHERE pet_id=%s ORDER BY due_on", [id])
    return p


@r.post("/pets/{id}/photos")
def add_photo(id: int, file: UploadFile = File(), caption: str = Form(""), profile: bool = Form(False), c: Ctx = need("pet.write")):
    c.db.get("pets", id)
    key = storage.save(file, f"pets/{id}")
    ph = c.db.insert("pet_photos", {"pet_id": id, "file_path": key, "caption": caption[:300] or None})
    if profile:
        c.db.update("pets", id, {"profile_photo": key})
    return {**ph, "url": storage.url(key)}


@r.post("/pet-photos/{id}/profile")
def set_profile(id: int, c: Ctx = need("pet.write")):
    f = c.db.get("pet_photos", id)
    c.db.update("pets", f["pet_id"], {"profile_photo": f["file_path"]})
    return {"ok": True}


@r.delete("/pet-photos/{id}")
def delete_photo(id: int, c: Ctx = need("pet.write")):
    f = c.db.get("pet_photos", id)
    c.db.run("UPDATE pets SET profile_photo=NULL WHERE id=%s AND profile_photo=%s", [f["pet_id"], f["file_path"]])
    return soft_delete(c.db, "pet_photos", id)
