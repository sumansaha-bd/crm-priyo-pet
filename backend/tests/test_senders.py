"""The real sending code against local stand-ins for Meta, the SMS gateway, a mail server and S3."""
import json
import ssl
import subprocess
import threading
from email import message_from_bytes, policy
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs

import httpx
import pytest

from app import backup, messaging, tasks
from app.config import cfg


@pytest.fixture
def web(monkeypatch):
    got = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            got.append((self.path, dict(self.headers), self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"messages":[{"id":"wamid.X"}]}')

        def log_message(self, *a):
            pass
    s = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    base, post = f"http://127.0.0.1:{s.server_port}", httpx.post
    monkeypatch.setattr(httpx, "post", lambda url, **k: post(url.replace("https://graph.facebook.com", base), **k))
    monkeypatch.setattr(cfg, "messaging_dry_run", False)
    monkeypatch.setattr(cfg, "sms_url", base + "/sms")
    yield got
    s.shutdown()


def test_whatsapp_request(api, make, web, monkeypatch):
    monkeypatch.setattr(cfg, "wa_token", "tok")
    monkeypatch.setattr(cfg, "wa_phone_number_id", "555")
    c = make.client(phone="01711112222", whatsapp="01711112222")
    api["reception"]("POST", "/messages", {"client_id": c["id"], "text": "রিপোর্ট\nতৈরি"})
    path, head, body = web[0]
    b = json.loads(body)
    assert path == f"/{cfg.wa_api_version}/555/messages" and head["Authorization"] == "Bearer tok"
    assert b["to"] == "8801711112222" and b["template"]["name"] == "priyo_custom"
    assert [p["text"] for p in b["template"]["components"][0]["parameters"]][:2] == ["Test Client", "রিপোর্ট তৈরি"]
    assert api["reception"]("GET", f"/clients/{c['id']}")["messages"][0]["status"] == "sent"


def test_sms_request(api, make, web):
    c = make.client(phone="01711113333")
    api["reception"]("POST", "/messages", {"client_id": c["id"], "text": "আসুন"})
    f = parse_qs(web[0][2].decode())
    assert f["number"] == ["8801711113333"] and "আসুন" in f["message"][0]


@pytest.mark.parametrize("trusted", [True, False])
def test_email(tmp_path, monkeypatch, trusted):
    from aiosmtpd.controller import Controller
    key, crt, got = tmp_path / "k", tmp_path / "c", []
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost",
                    "-keyout", key, "-out", crt], check=True, capture_output=True)
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(crt, key)

    class H:
        async def handle_DATA(self, server, session, envelope):
            got.append(envelope)
            return "250 OK"
    ctl = Controller(H(), hostname="localhost", port=0, tls_context=server, require_starttls=True)
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        ctl.port = s.getsockname()[1]
    ctl.start()
    try:
        if trusted:
            monkeypatch.setattr(ssl, "create_default_context", lambda real=ssl.create_default_context: real(cafile=crt))
        for k, v in {"smtp_host": "localhost", "smtp_port": ctl.port, "smtp_from": "crm@example.com"}.items():
            monkeypatch.setattr(cfg, k, v)
        if not trusted:
            with pytest.raises(ssl.SSLCertVerificationError):
                messaging.send_email("a@b.co", "x", "y")
            assert not got
            return
        messaging.send_email("a@b.co", "স্টক সতর্কতা", "কম স্টক")
        m = message_from_bytes(got[0].content, policy=policy.default)
        assert got[0].rcpt_tos == ["a@b.co"] and m["Subject"] == "স্টক সতর্কতা" and "কম স্টক" in m.get_content()
    finally:
        ctl.stop()


def test_manager_gets_stock_email(api, make, monkeypatch):
    sent = []
    monkeypatch.setattr(cfg, "messaging_dry_run", False)
    monkeypatch.setattr(messaging, "send_email", lambda *a: sent.append(a))
    p = make.product(reorder_level=5)
    api["admin"]("PUT", "/settings", {"values": {"manager_email": "m@t.co"}})
    tasks.email_stock_alerts()
    assert sent[0][0] == "m@t.co" and p["name"] in sent[0][2]


def test_backup_copies_new_files_once(monkeypatch, tmp_path):
    store = {}

    class S3:
        def get_paginator(self, _):
            return self

        def paginate(self, Bucket, Prefix):
            return [{"Contents": [{"Key": k} for k in store if k.startswith(Prefix)]}]

        def upload_file(self, path, bucket, key):
            store[key] = open(path, "rb").read()
    (tmp_path / "pets/1").mkdir(parents=True)
    (tmp_path / "pets/1/a.jpg").write_bytes(b"photo")
    monkeypatch.setattr(cfg, "storage_dir", str(tmp_path))
    monkeypatch.setattr(cfg, "backup_s3_bucket", "b")
    assert [backup.copy_files(S3()), backup.copy_files(S3())] == [1, 0]
    assert store == {"files/pets/1/a.jpg": b"photo"}
