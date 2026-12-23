"""The Vercel entry point as a real server: ordinary database role, transaction pooler, no Redis and no disk."""
import os
import shutil
import socket
import subprocess
import sys
import time
from urllib.parse import urlsplit

import httpx
import psycopg
import pytest
from conftest import ADMIN_URL

from app.config import BASE

NAME, PW = f"priyo_hosted_{os.getpid()}", "hosted-pass-1"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 2000


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait(p):
    for _ in range(100):
        try:
            return socket.create_connection(("127.0.0.1", p), 1).close()
        except OSError:
            time.sleep(0.1)
    raise RuntimeError("server did not start")


@pytest.fixture(scope="module")
def database(tmp_path_factory):
    with psycopg.connect(ADMIN_URL, autocommit=True) as c:
        c.execute(f"CREATE ROLE {NAME} LOGIN PASSWORD '{PW}'")
        c.execute(f"CREATE DATABASE {NAME} OWNER {NAME}")
    u = urlsplit(ADMIN_URL)
    direct = pooled = f"postgresql://{NAME}:{PW}@{u.hostname}:{u.port}/{NAME}"
    bouncer = None
    if shutil.which("pgbouncer"):
        d, p = tmp_path_factory.mktemp("pgb"), port()
        (d / "users").write_text(f'"{NAME}" "{PW}"\n')
        (d / "ini").write_text(f"""[databases]
{NAME} = host={u.hostname} port={u.port}
[pgbouncer]
listen_addr = 127.0.0.1
listen_port = {p}
unix_socket_dir =
auth_type = scram-sha-256
auth_file = {d}/users
pool_mode = transaction
default_pool_size = 3
""")
        d.chmod(0o755)
        for f in d.iterdir():
            f.chmod(0o644)
        d.parent.chmod(0o755), d.parent.parent.chmod(0o755)
        user = ["-u", "nobody"] if os.getuid() == 0 else []
        bouncer = subprocess.Popen(["pgbouncer", *user, str(d / "ini")])
        wait(p)
        pooled = f"postgresql://{NAME}:{PW}@127.0.0.1:{p}/{NAME}"
    yield {"DATABASE_URL": pooled, "DATABASE_URL_UNPOOLED": direct}
    if bouncer:
        bouncer.terminate()
        bouncer.wait()
    with psycopg.connect(ADMIN_URL, autocommit=True) as c:
        c.execute(f"DROP DATABASE {NAME} WITH (FORCE)")
        c.execute(f"DROP ROLE {NAME}")


@pytest.fixture
def serve():
    running = []

    def start(**env):
        p = port()
        keep = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LD_LIBRARY_PATH")}
        running.append(subprocess.Popen([sys.executable, "-m", "uvicorn", "app.hosted:app", "--port", str(p)], cwd=BASE,
                                        env={**keep, "HOSTED": "true", "VERCEL_PROJECT_PRODUCTION_URL": "crm.example.com", **env}))
        wait(p)
        return httpx.Client(base_url=f"http://127.0.0.1:{p}", timeout=60)
    yield start
    for r in running:
        r.terminate()
        assert r.wait(20) is not None


SECRETS = {"SECRET_KEY": "k" * 40, "CRON_SECRET": "c" * 20}


def test_missing_settings_are_named(serve):
    r = serve(SECRET_KEY="short").get("/")
    assert r.status_code == 503 and all(k in r.text for k in ("DATABASE_URL", "SECRET_KEY", "CRON_SECRET"))
    assert "short" not in r.text


def test_unreachable_database(serve):
    r = serve(**SECRETS, DATABASE_URL="postgresql://u:hunter2pass@127.0.0.1:1/x").get("/api/health")
    assert r.status_code == 503 and "DATABASE_URL" in r.text and "hunter2pass" not in r.text


def test_demo_password_refused(serve, database):
    r = serve(**SECRETS, **database, ADMIN_EMAIL="a@t.co", ADMIN_PASSWORD="PriyoDemo#2026").get("/")
    assert r.status_code == 503 and "ADMIN_PASSWORD" in r.text and "ADMIN_EMAIL" not in r.text


def test_clinic_day(serve, database):
    env = {**SECRETS, **database, "REQUIRE_ADMIN_2FA": "false"}
    c = serve(**env, ADMIN_EMAIL="a@t.co", ADMIN_PASSWORD=PW)
    r = c.post("/api/auth/login", json={"email": "a@t.co", "password": PW})
    assert r.status_code == 200 and "Secure" in r.headers["set-cookie"]
    cookie = {"cookie": r.headers["set-cookie"].split(";")[0]}  # the cookie is HTTPS-only; this test speaks HTTP

    def call(method, path, code=200, **k):
        x = c.request(method, "/api" + path, headers=cookie, **k)
        assert x.status_code == code, x.text[:300]
        return x
    pet = call("POST", "/clients", json={"name": "রহিমা", "phone": "01711110000", "opt_in": True, "pets": [{"name": "Tuni", "species": "cat"}]}).json()["pets"][0]
    photo = call("POST", f"/pets/{pet['id']}/photos", files={"file": ("a.png", PNG)}, data={"profile": "true"}).json()
    doctor = call("POST", "/users", json={"name": "Dr", "email": "d@t.co", "role": "doctor", "password": "doctor-pass-1"}).json()["id"]
    visit = call("POST", "/visits", json={"pet_id": pet["id"], "doctor_id": doctor}).json()["id"]
    rx = call("POST", f"/visits/{visit}/prescriptions", json={"items": [{"medicine_name": "Syrup", "dose": "1 ml", "times_per_day": "1+0+1"}]}).json()["id"]
    call("POST", f"/prescriptions/{rx}/finalize")
    assert call("GET", f"/prescriptions/{rx}/pdf").content[:5] == b"%PDF-"
    for _ in range(12):  # enough repeats for psycopg to prepare statements if that were left on
        call("GET", "/clients")
    with psycopg.connect(database["DATABASE_URL_UNPOOLED"]) as d:
        assert d.execute("SELECT count(*) FROM audit_logs WHERE user_id IS NULL AND table_name='visits'").fetchone()[0] == 0

    # a new instance has the same data, and does not add the admin again or need the password
    # and a super admin can be added to a running clinic
    top = {"SUPER_ADMIN_EMAIL": "s@t.co", "SUPER_ADMIN_PASSWORD": "super-pass-12"}
    c = serve(**env, **{**top, "SUPER_ADMIN_EMAIL": "A@t.co"})  # taken: skipped, the site still runs
    assert c.get("/api/health").status_code == 200 and c.post("/api/auth/login", json={"email": "a@t.co", "password": "super-pass-12"}).status_code == 401
    c = serve(**env, **top)
    assert c.post("/api/auth/login", json={"email": "s@t.co", "password": "super-pass-12"}).json()["role"] == "superadmin"
    c = serve(**env, **{**top, "SUPER_ADMIN_EMAIL": "s2@t.co"})  # there is one already
    assert c.post("/api/auth/login", json={"email": "s2@t.co", "password": "super-pass-12"}).status_code == 401
    f = c.get(photo["url"])
    assert f.status_code == 200 and f.content == PNG and f.headers["content-type"] == "image/png"
    assert c.get(photo["url"][:-2] + "zz").status_code == 403
    assert len(call("GET", "/users").json()) == 3

    assert c.get("/api/cron/daily").status_code == 401
    r = c.get("/api/cron/daily", headers={"authorization": "Bearer " + SECRETS["CRON_SECRET"]})
    assert r.status_code == 200 and r.json() == {"unsent": True, "reminders": True, "stock": True, "payments": True}


def test_clock_through_pooler(database):
    code = "from app.db import session\nwith session() as db: print(db.val('SHOW timezone'))"
    r = subprocess.run([sys.executable, "-c", code], cwd=BASE, env={**os.environ, **database, "HOSTED": "true"}, capture_output=True, text=True)
    assert r.stdout.strip() == "Asia/Dhaka", r.stderr[-500:]
