import os
import tempfile

import psycopg
import pytest

ADMIN_URL = os.environ.get("TEST_DATABASE_URL", "postgresql://priyo:priyo@localhost:5432/priyo")
NAME = f"priyo_test_{os.getpid()}"
os.environ.update(ENV="test", DATABASE_URL=ADMIN_URL.rsplit("/", 1)[0] + "/" + NAME, REQUIRE_ADMIN_2FA="false", TASKS_INLINE="true", MESSAGING_DRY_RUN="true",
                  STORAGE_DIR=tempfile.mkdtemp(), BACKUP_DIR=tempfile.mkdtemp(), REDIS_URL="redis://localhost:1/0", WA_APP_SECRET="wa-secret", WA_VERIFY_TOKEN="vt")
with psycopg.connect(ADMIN_URL, autocommit=True) as c:
    c.execute(f"CREATE DATABASE {NAME}")

from fastapi.testclient import TestClient  # noqa: E402

from app.db import pool, session  # noqa: E402
from app.main import app  # noqa: E402
from app.migrate import migrate  # noqa: E402
from app.security import hash_password  # noqa: E402

PW = "correct-horse-9"


@pytest.fixture(scope="session", autouse=True)
def database():
    migrate()
    h = hash_password(PW)
    with session() as db:
        for n, r, rate in [("super", "superadmin", 0), ("admin", "admin", 0), ("manager", "manager", 0), ("reception", "reception", 0), ("doctor", "doctor", 30), ("doctor2", "doctor", 20)]:
            db.insert("users", {"name": n, "email": f"{n}@t.co", "role": r, "password_hash": h, "commission_rate": rate, "registration_no": "BVC-1"})
    yield
    pool.close()
    with psycopg.connect(ADMIN_URL, autocommit=True) as c:
        c.execute(f"DROP DATABASE {NAME} WITH (FORCE)")


class Api:
    def __init__(self, who):
        self.c = TestClient(app)
        r = self.c.post("/api/auth/login", json={"email": f"{who}@t.co", "password": PW})
        assert r.status_code == 200, r.text
        self.id = r.json()["id"]

    def __call__(self, method, path, body=None, expect=200, **k):
        r = self.c.request(method, "/api" + path, json=body, **k)
        assert r.status_code == expect, f"{method} {path}: {r.status_code} {r.text[:400]}"
        return r.json() if "json" in r.headers.get("content-type", "") else r


@pytest.fixture(scope="session")
def api(database):
    return {w: Api(w) for w in ("super", "admin", "manager", "reception", "doctor", "doctor2")}


_n = iter(range(10_000_000, 99_999_999))


@pytest.fixture
def make(api):
    class M:
        def client(self, **k):
            pet = {"name": "Mishti", "species": "cat", **k.pop("pet", {})}
            return api["reception"]("POST", "/clients", {"name": "Test Client", "phone": f"017{next(_n)}", "opt_in": True, "pets": [pet], **k})

        def product(self, **k):
            return api["manager"]("POST", "/products", {"name": f"P{next(_n)}", "type": "medicine", "sale_price": 10, **k})

        def stock(self, p, qty, expiry=None, cost=6, unit="base"):
            return api["manager"]("POST", "/stock-in", {"product_id": p["id"], "batch_no": f"B{next(_n)}", "expiry": expiry and str(expiry), "quantity": qty, "unit": unit, "unit_cost": cost})
    return M()
