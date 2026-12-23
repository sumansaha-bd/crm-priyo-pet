"""One group per line of the acceptance checklist (section 11), plus the rules behind it."""
import hashlib
import hmac
import json
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import psycopg
import pytest

from app import messaging, tasks
from app.config import cfg
from app.db import session

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 50
TODAY = datetime.now(ZoneInfo("Asia/Dhaka")).date()


def pdf_text(r, tmp_path):
    f = tmp_path / "x.pdf"
    f.write_bytes(r.content)
    assert "+Bn" in subprocess.check_output(["pdffonts", f], text=True)  # the bundled Bangla font is embedded
    return subprocess.check_output(["pdftotext", "-layout", f, "-"], text=True)


# 1 ---- registration with photo and alert
def test_registration_photo_alert_duplicate(api, make):
    rec = api["reception"]
    c = make.client(phone="+880 1812-345678", pet={"allergies": "Penicillin", "is_aggressive": True})
    assert c["phone"] == "01812345678"
    pid = c["pets"][0]["id"]
    rec("POST", f"/pets/{pid}/photos", files={"file": ("a.png", PNG)}, data={"profile": "true"})
    p = rec("GET", f"/pets/{pid}")
    assert p["allergies"] == "Penicillin" and p["photo_url"]
    assert rec("GET", "/clients/check-phone?phone=01812345678")["duplicate"]["id"] == c["id"]
    rec("POST", "/clients", {"name": "x", "phone": "০১৮১২৩৪৫৬৭৮"}, 409)
    # private file: works signed, not tampered, not a disguised file
    assert rec.c.get(p["photo_url"]).status_code == 200
    assert rec.c.get(p["photo_url"][:-3] + "abc").status_code == 403
    assert rec.c.get(p["photo_url"].split("?")[0]).status_code == 422
    rec("POST", f"/pets/{pid}/photos", expect=415, files={"file": ("a.png", b"<script>")})


# 2 ---- search within a second on 10,000+ records
def test_search_speed(api):
    with session() as db:
        db.run("INSERT INTO clients(name,phone) SELECT 'Person '||md5(g::text), '019'||lpad(g::text,8,'0') FROM generate_series(1,20000) g")
        db.run("INSERT INTO pets(client_id,name,species) SELECT id, 'Pet '||md5(id::text), 'dog' FROM clients WHERE phone LIKE '019%%'")
        db.run("ANALYZE clients")
        one = db.one("SELECT c.id, c.name, c.phone, p.name pet FROM clients c JOIN pets p ON p.client_id=c.id WHERE phone='01900012345'")
    for q in (one["name"], one["name"][7:20], one["phone"], "00012345", one["pet"], "Pe"):
        t = time.perf_counter()
        rows = api["reception"]("GET", "/search", params={"q": q})
        assert time.perf_counter() - t < 1
        assert q == "Pe" or one["id"] in [r["id"] for r in rows], q


# 3 ---- double booking
def test_double_booking_race(api, make):
    pets = [make.client()["pets"][0]["id"] for _ in range(8)]
    body = lambda p, t="11:00": {"pet_id": p, "doctor_id": api["doctor"].id, "starts_at": f"2030-01-05T{t}:00", "minutes": 30}
    with ThreadPoolExecutor(8) as ex:
        codes = list(ex.map(lambda p: api["reception"].c.post("/api/appointments", json=body(p)).status_code, pets))
    assert sorted(codes) == [200] + [409] * 7
    api["reception"]("POST", "/appointments", body(pets[0], "11:15"), 409)  # partial overlap
    api["reception"]("POST", "/appointments", body(pets[0], "11:30"))
    with pytest.raises(psycopg.errors.ExclusionViolation), session() as db:  # even bypassing the application
        db.run("INSERT INTO appointments(pet_id,doctor_id,starts_at,ends_at) SELECT pet_id,doctor_id,starts_at,ends_at FROM appointments WHERE starts_at='2030-01-05 11:00+06'")


def test_status_flow(api, make):
    a = api["reception"]("POST", "/appointments", {"pet_id": make.client()["pets"][0]["id"], "doctor_id": api["doctor"].id, "starts_at": "2030-02-05T11:00:00"})
    s = lambda x, e=200: api["reception"]("POST", f"/appointments/{a['id']}/status", {"status": x}, e)
    s("completed", 409); s("arrived"); s("in_progress"); s("completed"); s("cancelled", 409)


# 4 ---- prescription: template, dose, versions, QR, Bangla PDF
def test_prescription(api, make, tmp_path):
    doc = api["doctor"]
    pet = make.client(pet={"name": "মিষ্টি"})["pets"][0]
    med = make.product(generic_name="Amoxicillin", dose_mg_per_kg=15, strength_mg=250, base_unit="tablet")
    alt = make.product(generic_name="amoxicillin"); make.stock(alt, 5)
    assert [x["id"] for x in doc("GET", f"/products/{med['id']}/alternatives")] == [alt["id"]]
    d = doc("GET", f"/dose?product_id={med['id']}&weight=8.4")
    assert d["mg"] == 126 and d["units"] == 0.5
    v = doc("POST", "/visits", {"pet_id": pet["id"]})
    doc("PUT", f"/visits/{v['id']}", {"weight_kg": 8.4, "diagnosis": "Dermatitis"})
    item = {"product_id": med["id"], "medicine_name": med["name"], "dose": "½ tablet", "times_per_day": "1+0+1", "days": 7, "instructions": "খাবারের পর"}
    doc("POST", "/rx-templates", {"name": "Skin", "items": [item], "instructions": "পরিষ্কার রাখুন"})
    tpl = doc("GET", "/rx-templates")[0]
    rx = doc("POST", f"/visits/{v['id']}/prescriptions", {"items": tpl["items"], "instructions": tpl["instructions"]})
    doc("GET", f"/prescriptions/{rx['id']}/pdf", expect=409)
    api["doctor2"]("PUT", f"/prescriptions/{rx['id']}", {"items": []}, 403)
    f = doc("POST", f"/prescriptions/{rx['id']}/finalize")
    doc("PUT", f"/prescriptions/{rx['id']}", {"items": []}, 409)
    with pytest.raises(psycopg.errors.RestrictViolation), session() as db:
        db.run("UPDATE prescription_items SET dose='9' WHERE prescription_id=%s", [rx["id"]])
    # snapshot survives a product rename
    api["manager"]("PUT", f"/products/{med['id']}", {"name": "Renamed", "type": "medicine", "sale_price": 1})
    text = pdf_text(doc("GET", f"/prescriptions/{rx['id']}/pdf"), tmp_path)
    assert med["name"] in text and "BVC-1" in text and "Dermatitis" in text
    assert "আসল" in doc.c.get(f"/verify/rx/{f['qr_hash']}").text
    v2 = doc("POST", f"/prescriptions/{rx['id']}/revise")
    assert v2["version_number"] == 2 and v2["parent_prescription_id"] == rx["id"]
    doc("POST", f"/prescriptions/{rx['id']}/revise", expect=409)
    doc("POST", f"/prescriptions/{v2['id']}/finalize")
    assert "নতুন ভার্সন" in doc.c.get(f"/verify/rx/{f['qr_hash']}").text
    assert doc.c.get("/verify/rx/nope").status_code == 404
    pdf_text(doc("GET", f"/visits/{v['id']}/consent.pdf?procedure=Spay"), tmp_path)


def test_allergy_blocks_finalize(api, make):
    doc = api["doctor"]
    med = make.product(generic_name="Amoxicillin")
    for note, blocked in (("Penicillin", True), ("amoxicillin", True), ("Meloxicam", False), (None, False)):
        v = doc("POST", "/visits", {"pet_id": make.client(pet={"allergies": note})["pets"][0]["id"]})
        rx = doc("POST", f"/visits/{v['id']}/prescriptions", {"items": [{"product_id": med["id"], "medicine_name": med["name"], "dose": "1", "times_per_day": "1"}]})
        doc("POST", f"/prescriptions/{rx['id']}/finalize", expect=409 if blocked else 200)
        if blocked:
            doc("POST", f"/prescriptions/{rx['id']}/finalize?allergy_ok=true")


# 5 ---- due dates and reminders
def test_due_dates_and_reminders(api, make):
    doc = api["doctor"]
    pr = api["manager"]("POST", "/protocols", {"kind": "vaccine", "name": "Rabies", "interval_value": 12, "interval_unit": "month"})
    dw = api["manager"]("POST", "/protocols", {"kind": "deworming", "name": "Worm", "interval_value": 90, "interval_unit": "day"})
    yes, no = make.client(), make.client(opt_in=False)
    r = doc("POST", "/vaccinations", {"pet_id": yes["pets"][0]["id"], "protocol_id": pr["id"], "given_on": "2024-02-29"})
    assert r["next_due"] == "2025-02-28"
    for c in (yes, no):
        for days, p in ((83, dw), ):
            doc("POST", "/vaccinations", {"pet_id": c["pets"][0]["id"], "protocol_id": p["id"], "given_on": str(TODAY - timedelta(days=days))})
        doc("POST", "/checkups", {"pet_id": c["pets"][0]["id"], "checkup_on": str(TODAY), "next_checkup": str(TODAY + timedelta(days=1))})
    d = doc("GET", "/dues")
    assert {(x["kind"], x["days"]) for x in d["upcoming"] if x["client_id"] == yes["id"]} == {("deworming", 7), ("checkup", 1)}
    assert [x["kind"] for x in d["overdue"] if x["client_id"] == yes["id"]] == ["vaccine"]
    tasks.daily(); tasks.daily()  # second run must not send again
    msgs = lambda c: api["reception"]("GET", f"/clients/{c['id']}")["messages"]
    assert len(msgs(yes)) == 2 and all(m["status"] == "simulated" for m in msgs(yes))
    assert msgs(no) == []
    # a newer dose supersedes the overdue one
    doc("POST", "/vaccinations", {"pet_id": yes["pets"][0]["id"], "protocol_id": pr["id"], "given_on": str(TODAY)})
    assert not [x for x in doc("GET", "/dues")["overdue"] if x["client_id"] == yes["id"]]


# 6 ---- FEFO, units, returns, cash closing
def test_fefo_units_returns_cash(api, make):
    rec, mgr = api["reception"], api["manager"]
    p = make.product(strip_unit="strip", strip_factor=10, pack_unit="box", conversion_factor=100, sale_price=10)
    late, soon = make.stock(p, 1, TODAY + timedelta(days=400), 600, "pack"), make.stock(p, 15, TODAY + timedelta(days=20))
    old = make.stock(p, 50, TODAY - timedelta(days=1))
    svc = make.product(type="service", sale_price=500)
    cl = make.client()
    qty = lambda: {b["id"]: b["quantity"] for b in mgr("GET", f"/products/{p['id']}")["batches"]}
    assert qty()[late["id"]] == 100
    rec("POST", "/cash/close", {"opening_balance": 0, "counted_cash": 0, "note": "start"})
    inv = rec("POST", "/invoices", {"pet_id": cl["pets"][0]["id"], "doctor_id": api["doctor"].id, "discount": 70, "items": [
        {"product_id": p["id"], "quantity": 2, "unit": "strip"}, {"product_id": svc["id"], "quantity": 1}], "payments": [{"amount": 300, "method": "cash"}]})
    assert (inv["total"], inv["paid"], inv["status"]) == (630, 300, "partial")
    assert qty() == {soon["id"]: 0, late["id"]: 95, old["id"]: 50}  # expiring first, never expired
    assert rec("GET", f"/clients/{cl['id']}")["due"] == 330
    rec("POST", f"/invoices/{inv['id']}/payments", {"amount": 331, "method": "cash"}, 422)
    rec("POST", f"/invoices/{inv['id']}/payments", {"amount": 330, "method": "bkash"}, 422)  # needs transaction id
    assert rec("POST", f"/invoices/{inv['id']}/payments", {"amount": 330, "method": "bkash", "transaction_id": "T1"})["status"] == "paid"
    line = next(x for x in rec("GET", f"/invoices/{inv['id']}")["items"] if x["product_id"] == p["id"])
    assert line["net_total"] == 180
    out = rec("POST", f"/invoices/{inv['id']}/returns", {"items": [{"invoice_item_id": line["id"], "quantity": 1}]})
    assert out == {"amount": 90, "refunded": 90, "adjusted": 0}
    assert sum(v for k, v in qty().items() if k != old["id"]) == 105
    rec("POST", f"/invoices/{inv['id']}/returns", {"items": [{"invoice_item_id": line["id"], "quantity": 2}]}, 422)
    rec("POST", f"/invoices/{inv['id']}/returns", {"items": [{"invoice_item_id": line["id"], "quantity": 1, "restock": False}]})
    assert sum(v for k, v in qty().items() if k != old["id"]) == 105  # damaged goods do not return to shelf
    with session() as db:  # ledger always equals the shelves
        assert not db.all("SELECT b.id FROM stock_batches b LEFT JOIN stock_transactions t ON t.batch_id=b.id GROUP BY b.id HAVING b.quantity<>coalesce(sum(t.quantity),0)")
    # drawer: 300 in, 180 refunded
    assert rec("GET", "/cash")["movement"] == 120
    rec("POST", "/cash/close", {"opening_balance": 1000, "counted_cash": 1100}, 422)  # mismatch needs a note
    k = rec("POST", "/cash/close", {"opening_balance": 1000, "counted_cash": 1120})
    assert k["difference"] == 0 and rec("GET", "/cash")["movement"] == 0
    # commission: 30% of 450 net service income
    row = next(x for x in mgr("GET", f"/reports/doctors?start={TODAY}&end={TODAY}")["rows"] if x["doctor"] == "doctor")
    assert (row["service_income"], row["commission"]) == (450, 135)
    prof = next(x for x in mgr("GET", f"/reports/product-profit?start={TODAY}&end={TODAY}")["rows"] if x["product"] == p["name"])
    assert (prof["net"], prof["cost"]) == (0, 60)


def test_return_clears_due_before_refund(api, make):
    p = make.product(type="service", sale_price=100)
    inv = api["reception"]("POST", "/invoices", {"items": [{"product_id": p["id"], "quantity": 3}], "payments": [{"amount": 150, "method": "cash"}]})
    it = api["reception"]("GET", f"/invoices/{inv['id']}")["items"][0]["id"]
    ret = lambda: api["reception"]("POST", f"/invoices/{inv['id']}/returns", {"items": [{"invoice_item_id": it, "quantity": 1}]})
    assert [ret()["refunded"], ret()["refunded"], ret()["refunded"]] == [0, 50, 100]
    i = api["reception"]("GET", f"/invoices/{inv['id']}")
    assert (i["status"], i["due"], i["paid"]) == ("returned", 0, 0)


def test_last_piece_sold_once(api, make):
    p = make.product(); make.stock(p, 1)
    with ThreadPoolExecutor(6) as ex:
        codes = list(ex.map(lambda _: api["reception"].c.post("/api/invoices", json={"items": [{"product_id": p["id"], "quantity": 1}]}).status_code, range(6)))
    assert sorted(codes) == [200] + [409] * 5


def test_invoice_pdfs(api, make, tmp_path):
    p = make.product(type="service", sale_price=1234.5)
    inv = api["reception"]("POST", "/invoices", {"items": [{"product_id": p["id"], "quantity": 1}]})
    for size in ("a4", "80mm"):
        assert "1,234.50" in pdf_text(api["reception"]("GET", f"/invoices/{inv['id']}/pdf?size={size}"), tmp_path)
    api["reception"]("POST", "/invoices", {"items": [{"product_id": p["id"], "quantity": 1, "price": -5}]}, 422)


# 7 ---- consent, STOP, fallback
def wa(api, value, secret="wa-secret"):
    body = json.dumps({"entry": [{"changes": [{"value": value}]}]}).encode()
    sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return api["admin"].c.post("/api/webhooks/whatsapp", content=body, headers={"x-hub-signature-256": sig}).status_code


def test_stop_blocks_everything(api, make):
    c = make.client()
    api["reception"]("POST", "/messages", {"client_id": c["id"], "text": "hi"})
    msg = {"messages": [{"from": "88" + c["phone"], "text": {"body": " stop. "}}]}
    assert wa(api, msg, "forged") == 403
    assert api["reception"]("GET", f"/clients/{c['id']}")["opt_in"] is True
    assert wa(api, msg) == 200
    assert api["reception"]("GET", f"/clients/{c['id']}")["opt_in"] is False
    api["reception"]("POST", "/messages", {"client_id": c["id"], "text": "hi"}, 409)


def test_consent_withdrawn_while_queued(api, make):
    c = make.client()
    with session() as db:
        m = db.insert("messages", {"client_id": c["id"], "channel": "sms", "recipient": c["phone"], "template": "custom", "content": "x"})
        db.run("UPDATE clients SET opt_in=false WHERE id=%s", [c["id"]])
    messaging.deliver(m["id"])
    with session() as db:
        assert db.get("messages", m["id"])["status"] == "blocked"


def test_fallback_chain(api, make, monkeypatch):
    monkeypatch.setattr(cfg, "messaging_dry_run", False)
    monkeypatch.setattr(messaging, "send_whatsapp", lambda *a: "wamid.1")
    sms = []
    monkeypatch.setattr(messaging, "send_sms", lambda to, text: sms.append(to))
    c = make.client(phone="01611111111", whatsapp="01611111111", email="a@b.co")
    api["reception"]("POST", "/messages", {"client_id": c["id"], "text": "hi"})
    # Meta reports failure later -> email (SMTP not configured, fails) -> SMS
    assert wa(api, {"statuses": [{"id": "wamid.1", "status": "failed", "errors": []}]}) == 200
    m = api["reception"]("GET", f"/clients/{c['id']}")["messages"]
    assert [(x["channel"], x["status"]) for x in m] == [("sms", "sent"), ("email", "failed"), ("whatsapp", "failed")]
    assert sms == ["01611111111"]


def test_emergency_broadcast(api, make):
    a, b = make.client(), make.client(opt_in=False)
    for h, c in ((10, a), (11, b)):
        api["reception"]("POST", "/appointments", {"pet_id": c["pets"][0]["id"], "doctor_id": api["doctor2"].id, "starts_at": f"2031-01-05T{h}:00:00"})
    r = api["reception"]("POST", "/appointments/broadcast", {"doctor_id": api["doctor2"].id, "day": "2031-01-05"})
    assert (r["appointments"], r["queued"], r["skipped"][0]["reason"]) == (2, 1, "no_consent")
    assert api["reception"]("POST", "/appointments/broadcast", {"doctor_id": api["doctor2"].id, "day": "2031-01-05"})["queued"] == 0


# 8 ---- RBAC
def test_reception_never_sees_cost_or_reports(api, make):
    rec = api["reception"]
    p = make.product(purchase_price=6); make.stock(p, 5)
    inv = rec("POST", "/invoices", {"items": [{"product_id": p["id"], "quantity": 1}]})
    seen = json.dumps([rec("GET", "/products"), rec("GET", f"/products/{p['id']}"), rec("GET", f"/invoices/{inv['id']}"), inv, rec("GET", "/dashboard"), rec("GET", "/stock-alerts")])
    for word in ("purchase_price", "unit_cost", "cost_total", "commission_rate", "income", "trend"):
        assert word not in seen, word
    for name in ("daily-sales", "monthly-income", "doctors", "product-profit"):
        rec("GET", f"/reports/{name}?start=2026-01-01&end=2026-12-31", expect=403)


@pytest.mark.parametrize("who,method,path,body", [
    ("reception", "POST", "/visits", {"pet_id": 1}), ("reception", "POST", "/visits/1/prescriptions", {}), ("reception", "GET", "/users", None),
    ("reception", "POST", "/stock-in", {}), ("reception", "GET", "/suppliers", None), ("doctor", "PUT", "/products/1", {}), ("doctor", "GET", "/reports/doctors", None), ("doctor", "GET", "/invoices", None),
    ("manager", "POST", "/users", {}), ("manager", "PUT", "/settings", {}), ("manager", "GET", "/audit", None), ("manager", "PUT", "/visits/1", {})])
def test_forbidden(api, who, method, path, body):
    r = api[who].c.request(method, "/api" + path, json=body)
    assert r.status_code == 403, r.text


def test_every_route_needs_login():
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app)
    public = ("/api/auth/login", "/api/auth/logout", "/api/health", "/api/webhooks", "/api/files",
              "/api/portal/", "/api/pay/")  # the portal checks the client's own sign-in; see test_phase2
    n = 0
    for path, ops in app.openapi()["paths"].items():
        if path.startswith("/api") and not path.startswith(public):
            for m in ops:
                import re
                assert c.request(m, re.sub(r"\{\w+\}", "1", path)).status_code in (401, 422), (m, path)
                n += 1
    assert n > 70


def test_audit_log(api, make):
    c = make.client()
    api["reception"]("PUT", f"/clients/{c['id']}", {"name": "Changed", "phone": c["phone"]})
    row = api["admin"]("GET", "/audit?table=clients")["rows"][0]
    assert row["user_name"] == "reception" and row["old_value"]["name"] == "Test Client" and row["new_value"]["name"] == "Changed"
    for q in ("DELETE FROM audit_logs", "UPDATE audit_logs SET action='x'", "TRUNCATE audit_logs"):
        with pytest.raises(psycopg.errors.RestrictViolation), session() as db:
            db.run(q)
    with session() as db:
        assert not db.val("SELECT count(*) FROM audit_logs WHERE coalesce(old_value::text,'')||coalesce(new_value::text,'') LIKE '%%argon2%%'")


def test_lockout_and_2fa(api, monkeypatch):
    import pyotp
    from fastapi.testclient import TestClient
    from app.main import app
    api["admin"]("POST", "/users", {"name": "N", "email": "n@t.co", "role": "admin", "password": "short"}, 422)
    uid = api["admin"]("POST", "/users", {"name": "N", "email": "n@t.co", "role": "admin", "password": "long-enough-1"})["id"]
    c = TestClient(app)
    go = lambda pw="long-enough-1", code="": c.post("/api/auth/login", json={"email": "N@t.co", "password": pw, "code": code})
    monkeypatch.setattr(cfg, "require_admin_2fa", True)
    assert go().json()["must_enroll_2fa"] is True
    assert c.get("/api/clients").status_code == 403  # nothing works until 2FA is on
    t = pyotp.TOTP(c.post("/api/auth/2fa/setup").json()["secret"])
    code = t.now()
    assert c.post("/api/auth/2fa/enable", json={"code": code}).status_code == 200
    assert c.get("/api/clients").status_code == 200
    assert go().json() == {"need_code": True}
    assert go(code=code).status_code == 401  # a code works once
    assert go(code=t.at(time.time() + 30)).status_code == 200
    with session() as db:
        db.run("UPDATE users SET failed_logins=0 WHERE id=%s", [uid])
    assert [go("bad").status_code for _ in range(5)] == [401] * 5
    assert go().status_code == 429
    monkeypatch.setattr(cfg, "require_admin_2fa", False)
    # a role or password change ends the existing session
    api["admin"]("PUT", f"/users/{uid}", {"name": "N", "email": "n@t.co", "role": "admin", "password": "long-enough-2"})
    assert c.get("/api/clients").status_code == 401


# 9 ---- backup and restore
def test_backup_restore(api):
    from app import backup
    f = backup.create()
    assert backup.verify(f)["rows"]["users"] >= 5


def test_reports_export(api, tmp_path):
    for n in ("daily-sales", "monthly-income", "doctors", "product-profit"):
        u = f"/reports/{n}?start=2026-01-01&end={TODAY}"
        assert api["manager"]("GET", u + "&format=csv").content.startswith(b"\xef\xbb\xbf")
        pdf_text(api["manager"]("GET", u + "&format=pdf"), tmp_path)


def test_settings_and_import(api, tmp_path, capsys):
    api["admin"]("PUT", "/settings", {"values": {"slot_minutes": "abc"}}, 422)
    api["admin"]("PUT", "/settings", {"values": {"slot_minutes": "20", "open_time": "09:00"}})
    assert api["doctor"]("GET", "/settings/public")["slot_minutes"] == "20"
    from app.import_csv import run
    f = tmp_path / "old.csv"
    f.write_text("client_name,phone,pet_name,species\nA,01511111111,Tom,cat\nA,01511111111,Rex,dog\nB,123,X,cat\n")
    run(f, False)
    assert api["reception"]("GET", "/search?q=01511111111") == []
    run(f, True)
    assert "1 rejected" in capsys.readouterr().out
    assert len(api["reception"]("GET", "/search?q=01511111111")[0]["pets"]) == 2
