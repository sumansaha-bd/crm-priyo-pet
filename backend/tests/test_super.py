import pytest
from fastapi.testclient import TestClient

from app.main import app
from conftest import PW


def body(**k):
    return {"name": "X", "email": "x@t.co", "role": "manager", "password": "long-enough-1", **k}


@pytest.mark.parametrize("who", ["admin", "manager", "reception", "doctor"])
def test_panel_is_super_only(api, who):
    for m, p in [("GET", "/super/overview"), ("GET", "/super/sign-ins"), ("POST", "/super/sign-out-all"), ("POST", "/super/users/1/sign-out"), ("POST", "/super/users/1/unlock")]:
        api[who](m, p, expect=403)


def test_admin_cannot_rise(api):
    a, s = api["admin"], api["super"]
    for role in ("admin", "superadmin"):
        a("POST", "/users", body(role=role), 403)
    a("PUT", f"/users/{s.id}", body(role="superadmin", email="super@t.co"), 403)  # nor take over the super admin's password
    a("PUT", f"/users/{s.id}", body(role="manager", email="super@t.co"), 403)
    a("PUT", f"/users/{a.id}", body(role="superadmin", email="admin@t.co"), 409)
    uid = a("POST", "/users", body())["id"]
    a("PUT", f"/users/{uid}", body(role="admin"), 403)
    s("PUT", f"/users/{uid}", body(role="admin"))
    a("PUT", f"/users/{uid}", body(role="manager"), 403)
    a("PUT", f"/users/{a.id}", {"name": "admin", "email": "admin@t.co", "role": "admin"})  # own details still work
    s("PUT", f"/users/{s.id}", {"name": "s", "email": "super@t.co", "role": "admin"}, 409)
    s("PUT", f"/users/{s.id}", {"name": "s", "email": "super@t.co", "role": "superadmin", "is_active": False}, 409)


def test_accounts(api):
    s = api["super"]
    uid = s("POST", "/users", body(email="y@t.co"))["id"]
    c = TestClient(app, headers={"user-agent": "Test phone"})
    go = lambda pw="long-enough-1": c.post("/api/auth/login", json={"email": "y@t.co", "password": pw}).status_code
    assert go() == 200 and c.get("/api/clients").status_code == 200
    s("POST", f"/super/users/{uid}/sign-out")
    assert c.get("/api/clients").status_code == 401
    assert [go("bad") for _ in range(5)] == [401] * 5 and go() == 429
    u = next(x for x in s("GET", "/super/overview")["users"] if x["id"] == uid)
    assert u["locked"] and u["last_sign_in"]
    s("POST", f"/super/users/{uid}/unlock")
    assert go() == 200
    rows = s("GET", f"/super/sign-ins?user_id={uid}")
    assert [r["ok"] for r in rows] == [True] + [False] * 5 + [True] and rows[0]["device"] == "Test phone"
    assert len(s("GET", f"/super/sign-ins?user_id={uid}&failed=true")) == 5
    s("POST", f"/super/users/{s.id}/sign-out", expect=409)
    s("POST", "/super/users/999999/unlock", expect=404)


def test_overview_and_full_access(api, make):
    s = api["super"]
    client, svc = make.client(), make.product(type="service", sale_price=100)
    inv = s("POST", "/invoices", {"client_id": client["id"], "items": [{"product_id": svc["id"], "quantity": 1}]})
    assert inv["id"]
    d = s("GET", "/super/overview")
    assert sum(float(b["today"]) for b in d["branches"]) >= 100 and d["totals"]["clients"] >= 1
    assert all("superadmin" in v for v in d["access"].values()) and d["access"]["super.manage"] == ["superadmin"]
    assert "password_hash" not in d["users"][0] and "totp_secret" not in d["users"][0]
    for p in ("/dashboard", "/users", "/settings", "/audit", "/branches", "/cash", "/reports/branches?start=2026-01-01&end=2026-12-31"):
        s("GET", p)


def test_sign_out_all(api):
    c = TestClient(app)
    assert c.post("/api/auth/login", json={"email": "manager@t.co", "password": PW}).status_code == 200
    try:
        assert api["super"]("POST", "/super/sign-out-all")["count"] >= 5
        assert c.get("/api/clients").status_code == 401
        api["super"]("GET", "/super/overview")
    finally:  # the shared test sessions sign in again
        for w, a in api.items():
            if w != "super":
                assert a.c.post("/api/auth/login", json={"email": f"{w}@t.co", "password": PW}).status_code == 200
