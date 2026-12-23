"""Phase 2: branches, grooming, boarding, loyalty, memberships, portal, online payment."""
import base64
import json
from datetime import date, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from app import gateways
from app.config import cfg
from app.db import session
from app.main import app

TODAY = date.today()


def day(n=0):
    return str(TODAY + timedelta(days=n))


def service(make, price=500, **k):
    return make.product(type="service", sale_price=price, **k)


def settings(api, **v):
    api["admin"]("PUT", "/settings", {"values": {k: str(x) for k, x in v.items()}})


@pytest.fixture
def points(api):
    settings(api, loyalty_earn_taka=100, loyalty_point_value=2)
    yield
    settings(api, loyalty_earn_taka=0, loyalty_point_value=1)


@pytest.fixture
def branch2(api):
    """A second branch; the admin's client is switched back afterwards."""
    b = api["admin"]("POST", "/branches", {"name": "Uttara", "phone": "01700000222", "address": "Uttara, Dhaka"})
    yield b
    for w in ("admin", "manager"):
        api[w].c.cookies.delete("priyo_branch")


# ---------- branches ----------
def test_stock_is_kept_per_branch(api, make, branch2):
    p = make.product(sale_price=10)
    b = make.stock(p, 20, day(300), cost=6)
    api["manager"]("POST", f"/batches/{b['id']}/transfer", {"to_branch_id": branch2["id"], "quantity": 21}, expect=422)
    api["reception"]("POST", f"/batches/{b['id']}/transfer", {"to_branch_id": branch2["id"], "quantity": 1}, expect=403)
    moved = api["manager"]("POST", f"/batches/{b['id']}/transfer", {"to_branch_id": branch2["id"], "quantity": 8})
    assert (moved["quantity"], moved["batch_no"], moved["purchase_price"]) == (8, b["batch_no"], 6)
    here = api["reception"]("GET", f"/products/{p['id']}")
    assert here["stock"] == 12 and here["elsewhere"][0]["stock"] == 8 and [x["quantity"] for x in here["ledger"]] == [-8, 20]
    # the main branch cannot sell what is in Uttara
    api["reception"]("POST", "/invoices", {"items": [{"product_id": p["id"], "quantity": 13}]}, expect=409)
    api["manager"].c.cookies.set("priyo_branch", str(branch2["id"]))
    assert api["manager"]("GET", f"/products/{p['id']}")["stock"] == 8
    api["admin"].c.cookies.set("priyo_branch", str(branch2["id"]))
    i = api["admin"]("POST", "/invoices", {"items": [{"product_id": p["id"], "quantity": 5}], "payments": [{"amount": 50, "method": "cash"}]})
    assert i["branch_id"] == branch2["id"] and api["admin"]("GET", f"/products/{p['id']}")["stock"] == 3
    # its cash is in its own drawer, and its sales in its own report line
    assert api["admin"]("GET", "/cash")["received"] == 50
    assert i["id"] not in [x["id"] for x in api["reception"]("GET", "/invoices")]
    api["manager"].c.cookies.set("priyo_branch", "all")
    rows = {x["branch"]: x for x in api["manager"]("GET", f"/reports/branches?start={day()}&end={day()}")["rows"]}
    assert rows["Uttara"]["net"] == 50 and rows["Uttara"]["profit"] == 20 and "Main branch" in rows
    api["admin"]("PUT", f"/branches/{branch2['id']}", {"name": "Uttara", "is_active": False}, expect=409)


def test_only_managers_switch_branch(api, branch2):
    api["reception"].c.cookies.set("priyo_branch", str(branch2["id"]))
    assert api["reception"]("GET", "/settings/public")["branch_id"] != branch2["id"]
    api["reception"].c.cookies.delete("priyo_branch")
    api["manager"]("POST", "/branches", {"name": "X"}, expect=403)
    with session() as db:
        assert db.val("SELECT count(*) FROM invoices WHERE branch_id IS NULL") == 0


# ---------- grooming and boarding ----------
def test_grooming_to_invoice(api, make):
    c, s = make.client(), service(make, 800)
    g = api["manager"]("POST", "/groomers", {"name": "Rina"})
    body = {"pet_id": c["pets"][0]["id"], "product_id": s["id"], "groomer_id": g["id"], "starts_at": f"{day(1)}T11:00:00", "minutes": 60, "price": 950}
    j = api["reception"]("POST", "/grooming", body)
    api["reception"]("POST", "/grooming", {**body, "starts_at": f"{day(1)}T11:30:00"}, expect=409)
    api["doctor"]("POST", "/grooming", body, expect=403)
    api["reception"]("POST", f"/grooming/{j['id']}/status", {"status": "completed"}, expect=409)
    for st in ("arrived", "in_progress"):
        api["reception"]("POST", f"/grooming/{j['id']}/status", {"status": st})
    done = api["reception"]("POST", f"/grooming/{j['id']}/status", {"status": "completed", "notify": True})
    assert done["notified"]
    b = api["reception"]("GET", f"/grooming/{j['id']}/billables")
    assert b["items"][0]["product"]["sale_price"] == 950
    inv = {"grooming_id": j["id"], "items": [{"product_id": s["id"], "quantity": 1, "price": 950}]}
    i = api["reception"]("POST", "/invoices", inv)
    assert i["total"] == 950 and i["client_id"] == c["id"]
    api["reception"]("POST", "/invoices", inv, expect=409)
    row = api["reception"]("GET", f"/grooming?start={day(1)}")[0]
    assert row["invoice_no"] == i["invoice_no"]


def test_boarding_stay(api, make):
    c, c2, s = make.client(), make.client(pet={"species": "dog"}), service(make, 700, base_unit="night")
    k = api["manager"]("POST", "/kennels", {"name": "K1", "species": "cat", "product_id": s["id"]})
    body = {"pet_id": c["pets"][0]["id"], "kennel_id": k["id"], "check_in": day(), "check_out": day(3)}
    st = api["reception"]("POST", "/boarding", body)
    api["reception"]("POST", "/boarding", {**body, "check_in": day(2), "check_out": day(4)}, expect=409)
    api["reception"]("POST", "/boarding", {**body, "pet_id": c2["pets"][0]["id"], "check_in": day(5), "check_out": day(6)}, expect=422)
    api["reception"]("POST", "/boarding", {**body, "check_in": day(3), "check_out": day(4)})  # leaves and arrives the same day
    r = api["reception"].c.post(f"/api/boarding/{st['id']}/logs", data={"kind": "fed"})
    assert r.status_code == 409
    api["reception"]("POST", f"/boarding/{st['id']}/check-in")
    r = api["reception"].c.post(f"/api/boarding/{st['id']}/logs", data={"kind": "fed", "note": "ate well"})
    assert r.status_code == 200 and r.json()[0]["note"] == "ate well"
    out = api["reception"]("POST", f"/boarding/{st['id']}/check-out")
    assert out["check_out"] == day(1)  # left on the first day: one night
    b = api["reception"]("GET", f"/boarding/{st['id']}/billables")
    assert b["items"][0]["quantity"] == 1
    i = api["reception"]("POST", "/invoices", {"stay_id": st["id"], "items": [{"product_id": s["id"], "quantity": 1, "price": 700}]})
    assert i["total"] == 700
    care = api["manager"]("GET", f"/reports/care?start={day()}&end={day(1)}")
    assert [x["net"] for x in care["rows"] if x["service"] == s["name"]] == [700]


# ---------- points and membership ----------
def test_points_are_earned_spent_and_returned(api, make, points):
    c, s = make.client(), service(make, 1000)
    i = api["reception"]("POST", "/invoices", {"client_id": c["id"], "items": [{"product_id": s["id"], "quantity": 1}], "payments": [{"amount": 550, "method": "cash"}]})
    bal = lambda: api["reception"]("GET", f"/clients/{c['id']}/rewards")["points"]
    assert bal() == 5
    api["reception"]("POST", f"/invoices/{i['id']}/payments", {"amount": 450, "method": "cash"})
    assert bal() == 10
    j = api["reception"]("POST", "/invoices", {"client_id": c["id"], "items": [{"product_id": s["id"], "quantity": 1}]})
    api["reception"]("POST", f"/invoices/{j['id']}/payments", {"amount": 22, "method": "points"}, expect=422)  # only 10 points = 20 taka
    api["reception"]("POST", f"/invoices/{j['id']}/payments", {"amount": 5, "method": "points"}, expect=422)  # not whole points
    api["reception"]("POST", f"/invoices/{j['id']}/payments", {"amount": 20, "method": "points"})
    assert bal() == 0
    api["reception"]("POST", f"/invoices/{j['id']}/payments", {"amount": 980, "method": "cash"})
    assert bal() == 9  # nothing is earned on the part paid with points
    line = api["reception"]("GET", f"/invoices/{j['id']}")["items"][0]
    r = api["reception"]("POST", f"/invoices/{j['id']}/returns", {"items": [{"invoice_item_id": line["id"], "quantity": 1}]})
    assert (r["refunded"], r["refunded_points"]) == (980, 20)  # points come back as points, not as cash
    assert bal() == 10
    api["reception"]("POST", f"/clients/{c['id']}/points", {"points": 5, "note": "x"}, expect=403)
    api["manager"]("POST", f"/clients/{c['id']}/points", {"points": -11, "note": "x"}, expect=422)


def test_no_points_when_switched_off(api, make):
    c, s = make.client(), service(make, 1000)
    api["reception"]("POST", "/invoices", {"client_id": c["id"], "items": [{"product_id": s["id"], "quantity": 1}], "payments": [{"amount": 1000, "method": "cash"}]})
    assert api["reception"]("GET", f"/clients/{c['id']}/rewards")["points"] == 0


def test_membership_benefits(api, make):
    c, visit, food = make.client(), service(make, 500), make.product(type="food", sale_price=100)
    make.stock(food, 50)
    plan = api["manager"]("POST", "/membership-plans", {"name": "Gold", "price": 3000, "months": 12, "service_discount": 20, "product_discount": 5, "benefits": [{"product_id": visit["id"], "quantity": 2}]})
    api["reception"]("POST", "/invoices", {"client_id": c["id"], "items": [{"product_id": plan["product_id"], "quantity": 1}]}, expect=422)
    m = api["reception"]("POST", f"/clients/{c['id']}/memberships", {"plan_id": plan["id"]})
    body = {"client_id": c["id"], "items": [{"product_id": visit["id"], "quantity": 3}, {"product_id": food["id"], "quantity": 2}], "discount": 5}
    assert api["reception"]("POST", "/invoices/preview", body)["total"] == 1695  # not paid yet: no benefits
    api["reception"]("POST", f"/invoices/{m['invoice_id']}/payments", {"amount": 3000, "method": "cash"})
    # two visits free, the third 20% off, food 5% off, then 5 taka by hand
    q = api["reception"]("POST", "/invoices/preview", body)
    assert (q["subtotal"], q["membership"], q["membership_discount"], q["total"]) == (1700, "Gold", 1110, 585)
    i = api["reception"]("POST", "/invoices", body)
    full = api["reception"]("GET", f"/invoices/{i['id']}")
    assert (i["total"], i["discount"], full["membership"]) == (585, 1115, "Gold")
    assert sum(x["net_total"] for x in full["items"]) == 585
    left = lambda: api["reception"]("GET", f"/clients/{c['id']}/rewards")["memberships"][0]["benefits"][0]["left"]
    assert left() == 0
    assert api["reception"]("POST", "/invoices/preview", body)["membership_discount"] == 310  # none free any more
    line = next(x for x in full["items"] if x["product_id"] == visit["id"])
    api["reception"]("POST", f"/invoices/{i['id']}/returns", {"items": [{"invoice_item_id": line["id"], "quantity": 3}]})
    assert left() == 2
    # returning the package ends the membership
    line = api["reception"]("GET", f"/invoices/{m['invoice_id']}")["items"][0]
    api["reception"]("POST", f"/invoices/{m['invoice_id']}/returns", {"items": [{"invoice_item_id": line["id"], "quantity": 1}]})
    assert api["reception"]("POST", "/invoices/preview", body)["membership"] is None
    pdf = api["reception"]("GET", f"/invoices/{i['id']}/pdf")
    assert pdf.content[:5] == b"%PDF-"


# ---------- portal ----------
@pytest.fixture
def web(database):
    return TestClient(app)


def doctor_day(web, api, n=3):
    d = api["doctor"].id
    return d, web.get(f"/api/portal/slots?doctor_id={d}&day={day(n)}").json()


def test_guest_booking(api, web):
    info = web.get("/api/portal/info").json()
    d, free = doctor_day(web, api)
    assert free[0] == info["open_time"]
    g = {"branch_id": info["branches"][0]["id"], "kind": "checkup", "doctor_id": d, "starts_at": f"{day(3)}T{free[0]}:00", "name": "Guest", "phone": "+8801899000111", "pet_name": "Leo", "species": "dog", "consent": True}
    r = web.post("/api/portal/bookings", json=g)
    assert r.status_code == 200, r.text
    assert web.post("/api/portal/bookings", json=g).status_code == 409  # the slot is held
    assert free[0] not in doctor_day(web, api)[1]
    assert web.post("/api/portal/bookings", json={**g, "starts_at": f"{day(3)}T{free[1]}:07"}).status_code == 409  # not a real slot
    assert web.post("/api/portal/bookings", json={**g, "phone": "123", "starts_at": f"{day(3)}T{free[2]}:00"}).status_code == 422
    q = next(x for x in api["reception"]("GET", "/bookings") if x["phone"] == "01899000111")
    assert q["known_id"] is None and "ip_hash" not in q
    ok = api["reception"]("POST", f"/bookings/{q['id']}/confirm", {"starts_at": q["starts_at"]})
    assert ok["appointment_id"] and ok["notified"]
    api["reception"]("POST", f"/bookings/{q['id']}/confirm", {"starts_at": q["starts_at"]}, expect=409)
    cl = api["reception"]("GET", f"/clients/{ok['client_id']}")
    assert (cl["phone"], cl["pets"][0]["name"], cl["opt_in"]) == ("01899000111", "Leo", True)
    for n in (4, 5, 6):
        assert web.post("/api/portal/bookings", json={**g, "starts_at": f"{day(3)}T{free[n]}:00"}).status_code == 200
    assert web.post("/api/portal/bookings", json={**g, "starts_at": f"{day(3)}T{free[7]}:00"}).status_code == 429
    settings(api, portal_enabled=0)
    assert web.get(f"/api/portal/slots?doctor_id={d}&day={day(3)}").status_code == 403
    settings(api, portal_enabled=1)


def test_client_sees_only_own_records(api, make, web):
    mine, other, s = make.client(), make.client(), service(make, 300)
    inv = lambda c: api["reception"]("POST", "/invoices", {"client_id": c["id"], "items": [{"product_id": s["id"], "quantity": 1}]})
    a, b = inv(mine), inv(other)
    assert web.get("/api/portal/me").status_code == 401
    url = api["reception"]("POST", f"/clients/{mine['id']}/portal-link")["url"]
    tok = url.split("#")[1]
    assert web.post("/api/portal/link", json={"token": tok + "x"}).status_code == 401
    assert web.post("/api/portal/link", json={"token": tok}).status_code == 200
    me = web.get("/api/portal/me").json()
    assert [i["invoice_no"] for i in me["invoices"]] == [a["invoice_no"]] and me["pets"][0]["id"] == mine["pets"][0]["id"]
    assert web.get(f"/api/portal/invoice/{a['id']}/pdf").content[:5] == b"%PDF-"
    assert web.get(f"/api/portal/invoice/{b['id']}/pdf").status_code == 404
    # a client's cookie opens nothing on the staff side, under either name
    assert web.get("/api/clients").status_code == 401
    web.cookies.set("priyo_session", web.cookies["priyo_client"])
    assert web.get("/api/clients").status_code == 401
    d, free = doctor_day(web, api, 4)
    body = {"branch_id": 1, "kind": "vaccination", "doctor_id": d, "starts_at": f"{day(4)}T{free[0]}:00"}
    assert web.post("/api/portal/bookings", json={**body, "pet_id": other["pets"][0]["id"]}).status_code == 404
    q = web.post("/api/portal/bookings", json={**body, "pet_id": mine["pets"][0]["id"]}).json()
    assert web.post(f"/api/portal/bookings/{q['id']}/cancel").status_code == 200
    api["reception"]("POST", f"/clients/{mine['id']}/portal-reset")
    assert web.get("/api/portal/me").status_code == 401 and web.post("/api/portal/link", json={"token": tok}).status_code == 401


def test_sign_in_code(api, make, web, monkeypatch):
    from app.routers import portal
    c, sent = make.client(), {}
    assert web.post("/api/portal/code", json={"phone": c["phone"]}).status_code == 409  # nothing can be sent in test mode
    monkeypatch.setattr(portal, "can_send_code", lambda: True)
    monkeypatch.setattr(portal, "deliver", lambda p, code: sent.update({p: code}))
    known, unknown = (web.post("/api/portal/code", json={"phone": p}) for p in (c["phone"], "01911111111"))
    assert known.json() == unknown.json() and list(sent) == [c["phone"]]
    good = sent[c["phone"]]
    bad = "000000" if good != "000000" else "111111"
    for _ in range(5):
        assert web.post("/api/portal/verify", json={"phone": c["phone"], "code": bad}).status_code == 401
    assert web.post("/api/portal/verify", json={"phone": c["phone"], "code": good}).status_code == 401  # locked after five tries
    web.post("/api/portal/code", json={"phone": c["phone"]})
    assert web.post("/api/portal/verify", json={"phone": c["phone"], "code": sent[c["phone"]]}).status_code == 200
    assert web.post("/api/portal/verify", json={"phone": c["phone"], "code": sent[c["phone"]]}).status_code == 401  # once only
    with session() as db:
        assert not db.val("SELECT count(*) FROM messages WHERE content LIKE %s", [f"%{good}%"])


# ---------- online payment, against stand-ins that follow each gateway's documented request and response ----------
class Fake:
    """Plays all three gateways and keeps what each was asked."""
    def __init__(self):
        from cryptography.hazmat.primitives.asymmetric import rsa
        self.merchant, self.nagad = (rsa.generate_private_key(65537, 2048) for _ in range(2))
        self.paid, self.orders, self.down, self.risk = set(), {}, False, "0"

    def pem(self, key, private):
        from cryptography.hazmat.primitives import serialization as s
        b = key.private_bytes(s.Encoding.PEM, s.PrivateFormat.PKCS8, s.NoEncryption()) if private else key.public_key().public_bytes(s.Encoding.PEM, s.PublicFormat.SubjectPublicKeyInfo)
        return "".join(b.decode().splitlines()[1:-1])

    def __call__(self, method, url, **k):
        if self.down:
            raise httpx.ConnectError("down")
        return httpx.Response(200, json=self.answer(url, k))

    def answer(self, url, k):
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import padding
        b = k.get("json") or k.get("data") or k.get("params") or {}
        if "api.php" in url and "gwprocess" in url:
            self.orders[b["tran_id"]] = b["total_amount"]
            return {"status": "SUCCESS", "GatewayPageURL": f"https://gw/{b['tran_id']}", "sessionkey": "S"}
        if "merchantTransIDvalidationAPI" in url or "validationserverAPI" in url:
            o = b.get("tran_id") or b["val_id"][2:]
            row = {"tran_id": o, "status": "VALID" if o in self.paid else "PENDING", "amount": self.orders[o], "currency": "BDT", "bank_tran_id": "B" + o, "val_id": "V-" + o, "risk_level": self.risk}
            return {"element": [row]} if "tran_id" in b else row
        if url.endswith("token/grant"):
            return {"id_token": "T", "expires_in": 3600}
        if url.endswith("checkout/create"):
            assert k["headers"]["Authorization"] == "T" and b["mode"] == "0011"
            self.orders["PAY" + b["merchantInvoiceNumber"]] = b["amount"]
            return {"paymentID": "PAY" + b["merchantInvoiceNumber"], "bkashURL": "https://gw/bkash"}
        if url.endswith("checkout/execute"):
            if b["paymentID"] in self.paid:
                return {"statusCode": "2062", "statusMessage": "already completed"}
            self.paid.add(b["paymentID"])
        if url.endswith(("checkout/execute", "payment/status")):
            p = b["paymentID"]
            return {"transactionStatus": "Completed" if p in self.paid else "Initiated", "trxID": "X" + p, "amount": self.orders[p], "currency": "BDT", "merchantInvoiceNumber": p[3:]}
        if "check-out/initialize" in url:
            s = json.loads(self.nagad.decrypt(base64.b64decode(b["sensitiveData"]), padding.PKCS1v15()))
            self.merchant.public_key().verify(base64.b64decode(b["signature"]), json.dumps(s, separators=(",", ":")).encode(), padding.PKCS1v15(), hashes.SHA256())
            back = json.dumps({"paymentReferenceId": "N" + s["orderId"], "challenge": "C"}).encode()
            return {"sensitiveData": base64.b64encode(self.merchant.public_key().encrypt(back, padding.PKCS1v15())).decode(), "signature": ""}
        if "check-out/complete" in url:
            s = json.loads(self.nagad.decrypt(base64.b64decode(b["sensitiveData"]), padding.PKCS1v15()))
            assert s["challenge"] == "C" and s["currencyCode"] == "050"
            self.orders[url.rsplit("/", 1)[1]] = s["amount"]
            return {"status": "Success", "callBackUrl": "https://gw/nagad"}
        if "verify/payment" in url:
            ref = url.rsplit("/", 1)[1]
            return {"status": "Success" if ref in self.paid else "Initiated", "orderId": ref[1:], "amount": self.orders[ref], "issuerPaymentRefNo": "I" + ref}
        raise AssertionError(url)


@pytest.fixture
def gw(monkeypatch):
    f = Fake()
    for k, v in {"sslcz_store_id": "s", "sslcz_store_password": "p", "bkash_app_key": "a", "bkash_app_secret": "b", "bkash_username": "c", "bkash_password": "d",
                 "nagad_merchant_id": "M1", "nagad_public_key": f.pem(f.nagad, False), "nagad_private_key": f.pem(f.merchant, True)}.items():
        monkeypatch.setattr(cfg, k, v)
    monkeypatch.setattr(gateways.httpx, "request", f)
    gateways._token["until"] = 0
    return f


def bill(api, make, amount=750):
    c, s = make.client(), service(make, amount)
    i = api["reception"]("POST", "/invoices", {"client_id": c["id"], "items": [{"product_id": s["id"], "quantity": 1}]})
    return i


def op(inv):
    with session() as db:
        return db.one("SELECT * FROM online_payments WHERE invoice_id=%s ORDER BY id DESC LIMIT 1", [inv["id"]])


@pytest.mark.parametrize("gateway,method", [("sslcommerz", "online"), ("bkash", "bkash"), ("nagad", "nagad")])
def test_online_payment(api, make, web, gw, gateway, method):
    i = bill(api, make)
    assert web.get(f"/api/pay/{i['qr_hash']}").json()["gateways"] == ["sslcommerz", "bkash", "nagad"]
    assert web.post(f"/api/pay/{i['qr_hash']}", json={"gateway": gateway}).json()["url"].startswith("https://gw/")
    o = op(i)
    ret = f"/api/pay-return/{o['token']}"
    go = lambda q="": web.get(ret + q, follow_redirects=False).headers["location"]
    if gateway != "bkash":
        # someone opens the success address without paying
        assert go("?status=Success").endswith("result=initiated") and api["reception"]("GET", f"/invoices/{i['id']}")["paid"] == 0
        gw.paid.add(o["order_no"] if gateway == "sslcommerz" else "N" + o["order_no"])
    else:
        assert go("?status=cancel").endswith("result=cancelled")
    assert go("?status=success").endswith(f"/portal/pay/{i['qr_hash']}?result=paid")
    assert go("?status=success").endswith("result=paid")  # coming back twice pays once
    assert web.post(f"/api/pay-notify/{o['token']}", data={"val_id": "V-" + o["order_no"]}).json() == {"status": "paid"}
    full = api["reception"]("GET", f"/invoices/{i['id']}")
    assert (full["status"], len(full["payments"]), full["payments"][0]["method"], full["payments"][0]["amount"]) == ("paid", 1, method, 750)
    assert web.post(f"/api/pay/{i['qr_hash']}", json={"gateway": gateway}).status_code == 409


def test_online_payment_that_needs_a_person(api, make, web, gw):
    # paid at the counter while the gateway page was open
    i = bill(api, make)
    web.post(f"/api/pay/{i['qr_hash']}", json={"gateway": "sslcommerz"})
    o = op(i)
    api["reception"]("POST", f"/invoices/{i['id']}/payments", {"amount": 750, "method": "cash"})
    gw.paid.add(o["order_no"])
    assert web.get(f"/api/pay-return/{o['token']}", follow_redirects=False).headers["location"].endswith("result=review")
    assert api["reception"]("GET", f"/invoices/{i['id']}")["paid"] == 750 and api["reception"]("GET", "/dashboard")["care"]["review"] == 1
    api["manager"]("POST", f"/online-payments/{o['id']}/resolve", {"note": "refunded in the SSLCommerz panel"})
    assert api["reception"]("POST", f"/online-payments/{o['id']}/check")["status"] == "resolved"
    # the gateway charged another amount
    j = bill(api, make)
    web.post(f"/api/pay/{j['qr_hash']}", json={"gateway": "nagad"})
    o = op(j)
    gw.paid.add("N" + o["order_no"])
    gw.orders["N" + o["order_no"]] = "1.00"
    web.get(f"/api/pay-return/{o['token']}", follow_redirects=False)
    assert op(j)["status"] == "review" and api["reception"]("GET", f"/invoices/{j['id']}")["paid"] == 0


def test_gateway_down_then_daily_check(api, make, web, gw):
    from app import tasks
    i = bill(api, make)
    gw.down = True
    assert web.post(f"/api/pay/{i['qr_hash']}", json={"gateway": "bkash"}).status_code == 502
    gw.down = False
    web.post(f"/api/pay/{i['qr_hash']}", json={"gateway": "sslcommerz"})
    o = op(i)
    gw.paid.add(o["order_no"])  # paid, but the browser never came back
    with session() as db:
        db.run("UPDATE online_payments SET created_at=now()-interval '20 minutes' WHERE id=%s", [o["id"]])
    tasks.check_payments()
    assert api["reception"]("GET", f"/invoices/{i['id']}")["status"] == "paid"


def test_pay_without_keys(api, make, web):
    i = bill(api, make)
    assert web.get(f"/api/pay/{i['qr_hash']}").json()["gateways"] == []
    assert web.post(f"/api/pay/{i['qr_hash']}", json={"gateway": "bkash"}).status_code == 409
    assert web.get("/api/pay/nope").status_code == 404


def test_new_tables_are_audited(api):
    with session() as db:
        have = {x["relname"] for x in db.all("SELECT c.relname FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid WHERE t.tgname='t_audit'")}
        tables = {x["tablename"] for x in db.all("SELECT tablename FROM pg_tables WHERE schemaname='public'")}
    assert tables - have == {"audit_logs", "schema_migrations", "sign_ins", "files", "portal_codes"}


def test_whatsapp_code_request(monkeypatch):
    from app import messaging
    from app.routers import portal
    sent = []
    monkeypatch.setattr(cfg, "wa_token", "t")
    monkeypatch.setattr(cfg, "wa_phone_number_id", "1")
    monkeypatch.setattr(messaging.httpx, "post", lambda url, **k: sent.append(k["json"]["template"]) or httpx.Response(200, json={"messages": [{"id": "x"}]}))
    portal.deliver("01700000001", "123456")
    assert [c["type"] for c in sent[0]["components"]] == ["body", "button"] and all(c["parameters"][0]["text"] == "123456" for c in sent[0]["components"])
