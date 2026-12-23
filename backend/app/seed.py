"""python -m app.seed admin <email> <name>   create the first admin (asks for a password)
   python -m app.seed superadmin <email> <name>   create a super admin, who manages the admins
   python -m app.seed demo                   sample data for training; refuses to run on a non-empty database"""
import getpass
import os
import random
import sys
from datetime import date, datetime, timedelta

from .db import session
from .security import hash_password

DEMO_PASSWORD = "PriyoDemo#2026"


def admin(email, name, role="admin"):
    pw = os.environ.get("ADMIN_PASSWORD") or getpass.getpass("Password (10+ characters): ")
    if len(pw) < 10:
        sys.exit("Password too short")
    with session() as db:
        print("created user", db.insert("users", {"name": name, "email": email, "role": role, "password_hash": hash_password(pw)})["id"])


def demo():
    from .routers import billing as bl, inventory as inv
    from .security import Ctx
    rnd = random.Random(7)
    today = date.today()
    with session() as db:
        if db.val("SELECT count(*) FROM users"):
            sys.exit("Database is not empty; demo data not added")
        h = hash_password(DEMO_PASSWORD)
        u = {k: db.insert("users", {"name": n, "email": f"{k}@demo.local", "role": r, "password_hash": h, "registration_no": reg, "commission_rate": c}) for k, n, r, reg, c in [
            ("super", "Demo Super Admin", "superadmin", None, 0), ("admin", "Demo Admin", "admin", None, 0), ("manager", "Demo Manager", "manager", None, 0), ("reception", "Demo Reception", "reception", None, 0),
            ("doctor", "Farhana Rahman", "doctor", "BVC-0000-1", 30), ("doctor2", "Tanvir Hasan", "doctor", "BVC-0000-2", 25)]}
        db.set_user(u["admin"]["id"])
        for k, v in {"clinic_address": "ঢাকা, বাংলাদেশ", "clinic_phone": "01700000000", "manager_email": "manager@demo.local"}.items():
            db.run("UPDATE settings SET value=%s WHERE key=%s", [v, k])
        sup = db.insert("suppliers", {"name": "Demo Pharma Distribution", "phone": "01700000099"})
        P = {}
        def prod(name, type, price, cost=0, stock=0, **k):
            P[name] = p = db.insert("products", {"name": name, "type": type, "sale_price": price, "purchase_price": cost, **k})
            if stock:
                for frac, days in ((0.4, rnd.choice([40, 120, 150, 200])), (0.6, rnd.choice([240, 400, 600]))):
                    b = db.insert("stock_batches", {"product_id": p["id"], "batch_no": f"B{rnd.randint(1000,9999)}", "expiry": today + timedelta(days=days), "supplier_id": sup["id"], "purchase_price": cost})
                    inv.move(db, p["id"], b["id"], "purchase", round(stock * frac), cost, note="opening stock")
        tab = dict(base_unit="tablet", strip_unit="strip", strip_factor=10, pack_unit="box", conversion_factor=100)
        prod("Consultation", "service", 500, base_unit="visit"); prod("Surgery: Spay / Neuter", "service", 4500, base_unit="service"); prod("Wound dressing", "service", 300, base_unit="service")
        prod("Moxacil Vet 250", "medicine", 8, 5.2, 900, generic_name="Amoxicillin", reorder_level=100, dose_mg_per_kg=15, strength_mg=250, barcode="8900000000011", **tab)
        prod("Amoxi-Pet 250", "medicine", 9, 6, 200, generic_name="Amoxicillin", reorder_level=50, dose_mg_per_kg=15, strength_mg=250, **tab)
        prod("Metro-V 200", "medicine", 3, 1.8, 60, generic_name="Metronidazole", reorder_level=100, dose_mg_per_kg=15, strength_mg=200, **tab)
        prod("Melocam Oral 1.5", "medicine", 14, 9, 100, generic_name="Meloxicam", reorder_level=20, dose_mg_per_kg=0.1, strength_mg=1.5, base_unit="ml", pack_unit="bottle", conversion_factor=10)
        prod("Rabies vaccine", "medicine", 450, 280, 40, generic_name="Rabies vaccine", reorder_level=10, base_unit="dose")
        prod("DHPPi vaccine", "medicine", 900, 610, 24, generic_name="DHPPi", reorder_level=10, base_unit="dose")
        prod("Tricat vaccine", "medicine", 950, 640, 6, generic_name="FVRCP", reorder_level=10, base_unit="dose")
        prod("Worm-out tablet", "medicine", 40, 22, 120, generic_name="Praziquantel + Pyrantel", reorder_level=30, **tab)
        prod("Cat dry food 1.5kg", "food", 850, 690, 30, reorder_level=10, base_unit="bag"); prod("Dog dry food 3kg", "food", 1450, 1180, 25, reorder_level=8, base_unit="bag")
        prod("Cat litter 10L", "accessory", 620, 470, 20, reorder_level=6, base_unit="bag"); prod("Adjustable collar", "accessory", 250, 130, 40, reorder_level=10)
        pr = {n: db.insert("protocols", dict(kind=k, name=n, species=s, interval_value=i, interval_unit=un, product_id=P[pn]["id"])) for k, n, s, i, un, pn in [
            ("vaccine", "Rabies", "all", 12, "month", "Rabies vaccine"), ("vaccine", "DHPPi", "dog", 12, "month", "DHPPi vaccine"), ("vaccine", "Tricat", "cat", 12, "month", "Tricat vaccine"), ("deworming", "Worm-out", "all", 90, "day", "Worm-out tablet")]}
        from psycopg.types.json import Jsonb
        mox = P["Moxacil Vet 250"]["id"]
        db.insert("prescription_templates", {"name": "Skin infection (cat/dog)", "instructions": "ক্ষতস্থান শুকনো ও পরিষ্কার রাখুন।\nচাটতে দেবেন না, প্রয়োজনে কলার পরান।\n৭ দিন পর আবার দেখান।", "items": Jsonb([
            {"product_id": mox, "medicine_name": "Moxacil Vet 250", "dose": "", "times_per_day": "1+0+1", "days": 7, "quantity": 7, "instructions": "খাবারের পর"}])})
        clients = [("Nusrat Jahan", [("Mishti", "cat", "Persian", "female", "Penicillin", False)]), ("Rakib Hossain", [("Tiger", "dog", "German Shepherd", "male", None, True), ("Luna", "cat", "Local", "female", None, False)]),
                   ("Sadia Islam", [("Coco", "dog", "Spitz", "female", None, False)]), ("Arif Chowdhury", [("Simba", "cat", "Local", "male", None, False)]), ("Tasnim Akter", [("Bruno", "dog", "Labrador", "male", None, False)]),
                   ("মাহমুদ হাসান", [("মিনি", "cat", "দেশি", "female", None, False)]), ("Farzana Kabir", [("Oreo", "cat", "Mixed", "male", None, False)]), ("Imran Khan", [("Rocky", "dog", "Local", "male", None, False)])]
        pets = []
        for n, (name, ps) in enumerate(clients):
            ph = f"0170000{n+1:04d}"
            c = db.insert("clients", {"name": name, "phone": ph, "whatsapp": ph if n % 3 else None, "email": f"client{n+1}@demo.local", "address": "Dhaka", "opt_in": n != 4})
            for pn, sp, br, sx, al, ag in ps:
                pets.append(db.insert("pets", {"client_id": c["id"], "name": pn, "species": sp, "breed": br, "sex": sx, "dob": today - timedelta(days=rnd.randint(400, 2500)), "allergies": al, "is_aggressive": ag, "behavior_alert": "অপরিচিত মানুষ দেখলে কামড়াতে পারে" if ag else None}))
        docs = [u["doctor"]["id"], u["doctor2"]["id"]]
        dx = ["Dermatitis", "Gastroenteritis", "Otitis externa", "Healthy, routine check", "Fever, under observation"]
        ctx = Ctx(db, u["reception"])
        for i, p in enumerate(pets):
            w = rnd.uniform(2.5, 4) if p["species"] == "cat" else rnd.uniform(9, 24)
            for k in range(5):
                w *= rnd.uniform(1.0, 1.06)
                db.insert("visits", {"pet_id": p["id"], "doctor_id": docs[i % 2], "visit_at": datetime.combine(today - timedelta(days=200 - k * 45 + i), datetime.min.time().replace(hour=11)).astimezone(), "weight_kg": round(w, 2), "temperature_f": round(rnd.uniform(100.5, 103), 1), "symptoms": "চুলকানি ও অরুচি", "diagnosis": rnd.choice(dx)})
            q = pr["Worm-out"] if i % 3 == 0 else pr["Rabies"]
            due = today + timedelta(days=[7, 1, 3, -5, 7, 30, -20, 5, 1][i])
            db.insert("vaccinations_deworming", {"pet_id": p["id"], "protocol_id": q["id"], "kind": q["kind"], "name": q["name"], "given_on": due - timedelta(days=90 if q["kind"] == "deworming" else 365), "next_due": due, "doctor_id": docs[i % 2], "batch_no": "DEMO"})
        db.set_user(u["reception"]["id"])
        for i, st in enumerate(["completed", "in_progress", "arrived", "scheduled", "scheduled", "scheduled"]):
            t = datetime.combine(today, datetime.min.time()).replace(hour=10 + i, minute=30 * (i % 2)).astimezone()
            db.insert("appointments", {"pet_id": pets[i]["id"], "doctor_id": docs[i % 2], "starts_at": t, "ends_at": t + timedelta(minutes=30), "status": st, "type": rnd.choice(["consultation", "vaccination", "followup"])})
        goods = [n for n in P if P[n]["type"] in ("food", "accessory")]
        for back in range(29, -1, -1):
            for _ in range(rnd.randint(1, 3)):
                p = rnd.choice(pets)
                items = [{"product_id": P["Consultation"]["id"], "quantity": 1}] if rnd.random() < .7 else []
                if rnd.random() < .06: items.append({"product_id": P["Surgery: Spay / Neuter"]["id"], "quantity": 1})
                if rnd.random() < .5: items.append({"product_id": mox, "quantity": 1, "unit": "strip"})
                if not items or rnd.random() < .4: items.append({"product_id": P[rnd.choice(goods)]["id"], "quantity": 1})
                x = bl.create(bl.InvoiceIn(pet_id=p["id"], doctor_id=rnd.choice(docs), items=items), ctx)
                if rnd.random() < .88:
                    m = rnd.choice(["cash", "cash", "bkash", "nagad"])
                    bl.pay(db, x, bl.PayIn(amount=x["total"], method=m, transaction_id=None if m == "cash" else f"DEMO{x['id']}"))
                # demo only: spread the sales over the last 30 days
                db.run("UPDATE invoices SET invoice_date=current_date-%s::int WHERE id=%s", [back, x["id"]])
                db.run("UPDATE payments SET paid_at=now()-make_interval(days=>%s) WHERE invoice_id=%s", [back, x["id"]])
        phase2(db, P, pets, today, rnd)
    print(f"Demo users: super, admin, manager, reception, doctor, doctor2 @demo.local  password: {DEMO_PASSWORD}")


def phase2(db, P, pets, today, rnd):
    """Second branch, grooming, boarding, membership, points and a waiting online request."""
    from .routers import care, inventory as inv, loyalty as lo
    from .routers.billing import PayIn
    from .security import Ctx
    ctx = Ctx(db, {"role": "manager", "id": None})
    b2 = db.insert("branches", {"name": "Uttara branch", "name_bn": "উত্তরা শাখা", "address": "উত্তরা, ঢাকা", "phone": "01700000222"})
    for n in ("Cat dry food 1.5kg", "Rabies vaccine"):
        b = db.one("SELECT id FROM stock_batches WHERE product_id=%s AND quantity>=5 ORDER BY id DESC LIMIT 1", [P[n]["id"]])
        if b:
            inv.transfer(b["id"], inv.TransferIn(to_branch_id=b2["id"], quantity=5, note="demo"), ctx)
    s = {n: db.insert("products", {"name": n, "type": "service", "sale_price": p, "base_unit": u}) for n, p, u in [
        ("Full grooming", 1500, "service"), ("Bath and nail trim", 700, "service"), ("Boarding, small", 600, "night"), ("Boarding, large", 900, "night")]}
    g = [db.insert("groomers", {"name": n})["id"] for n in ("Shila", "Rubel")]
    at = datetime.combine(today, datetime.min.time()).replace(hour=11).astimezone()
    for i, (n, st) in enumerate([("Full grooming", "in_progress"), ("Bath and nail trim", "scheduled"), ("Full grooming", "scheduled")]):
        j = care.book_grooming(db, care.GroomIn(pet_id=pets[i + 2]["id"], product_id=s[n]["id"], groomer_id=g[i % 2], starts_at=at + timedelta(hours=i), minutes=60))
        db.update("grooming_jobs", j["id"], {"status": st})
    k = [db.insert("kennels", {"name": n, "size": z, "species": sp, "product_id": s[p]["id"]})["id"] for n, z, sp, p in [
        ("C-1", "small", "cat", "Boarding, small"), ("C-2", "small", "cat", "Boarding, small"), ("D-1", "large", "dog", "Boarding, large"), ("D-2", "large", "dog", "Boarding, large")]]
    cat, dog = (next(p for p in pets if p["species"] == x) for x in ("cat", "dog"))
    st = care.book_stay(db, care.StayIn(pet_id=cat["id"], kennel_id=k[0], check_in=today - timedelta(days=1), check_out=today + timedelta(days=3), feeding="দিনে ৩ বার ভেজা খাবার", belongings="কম্বল, খেলনা"))
    db.update("boarding_stays", st["id"], {"status": "checked_in", "checked_in_at": db.val("SELECT now()-interval '1 day'")})
    db.insert("boarding_logs", {"stay_id": st["id"], "kind": "fed", "note": "সব খেয়েছে"})
    care.book_stay(db, care.StayIn(pet_id=dog["id"], kennel_id=k[2], check_in=today + timedelta(days=2), check_out=today + timedelta(days=6)))
    plan = lo.add_plan(lo.PlanIn(name="Healthy Pet Year", price=5000, months=12, service_discount=10, product_discount=5, benefits=[
        lo.Benefit(product_id=P["Consultation"]["id"], quantity=4), lo.Benefit(product_id=P["Rabies vaccine"]["id"], quantity=1)]), ctx)
    for k_, v in {"loyalty_earn_taka": "100", "loyalty_point_value": "1"}.items():
        db.run("UPDATE settings SET value=%s WHERE key=%s", [v, k_])
    lo.sell(pets[1]["client_id"], lo.SellIn(plan_id=plan["id"], payments=[PayIn(amount=5000, method="cash")]), ctx)
    db.insert("booking_requests", {"name": "Samira Haque", "phone": "01700000333", "pet_name": "Coffee", "species": "dog", "kind": "checkup", "consent": True, "note": "খেতে চাইছে না",
                                   "doctor_id": db.val("SELECT min(id) FROM users WHERE role='doctor'"), "starts_at": at + timedelta(days=1, hours=2)})


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["demo"]:
        demo()
    elif a[:1] in (["admin"], ["superadmin"]) and len(a) == 3:
        admin(a[1], a[2], a[0])
    else:
        sys.exit(__doc__)
