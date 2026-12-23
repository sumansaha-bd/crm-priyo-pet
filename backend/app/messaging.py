"""Outbound messages: consent check -> channel -> automatic fallback."""
import logging
import re
import smtplib
import ssl
from email.message import EmailMessage

import httpx
from psycopg.types.json import Jsonb

from .config import cfg
from .db import session
from .util import intl

log = logging.getLogger("messaging")
CHANNELS = ("whatsapp", "email", "sms")


def render(body, params):
    return re.sub(r"\{(\w+)\}", lambda m: str(params.get(m[1], "")), body)


def address(client, channel):
    return client["email"] if channel == "email" else (client["whatsapp"] or None) if channel == "whatsapp" else client["phone"]


def route(db, client, after=None):
    """First channel in the configured order that this client can receive on, optionally after `after`."""
    order = [c.strip() for c in db.settings().get("fallback_order", "").split(",") if c.strip() in CHANNELS] or list(CHANNELS)
    if after:
        order = order[order.index(after) + 1:] if after in order else []
    return next((c for c in order if address(client, c)), None)


def queue(db, client, template, params, automatic=False, dedupe=None, channel=None):
    """Store a message and send it after commit. Returns None when consent, address or dedupe forbids it."""
    if not client["opt_in"]:
        return None
    channel = channel or route(db, client)
    if not channel or not address(client, channel):
        return None
    s = db.settings()
    t = db.one("SELECT * FROM message_templates WHERE key=%s", [template])
    params = {"client": client["name"], "clinic": s["clinic_name_bn"] or s["clinic_name"], "phone": s["clinic_phone"], **params}
    m = db.one("""INSERT INTO messages(client_id,channel,recipient,template,params,content,subject,automatic,dedupe_key)
                  VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (dedupe_key) DO NOTHING RETURNING *""",
               [client["id"], channel, address(client, channel), template, Jsonb(params), render(t["body"], params), s["clinic_name"], automatic, dedupe])
    if m:
        db.after_commit.append(lambda: dispatch(m["id"]))
    return m


def dispatch(mid):
    from .tasks import send_message
    if cfg.tasks_inline:
        send_message(mid)
    else:
        try:
            send_message.delay(mid)
        except Exception:  # broker down: the sweep job picks up queued rows later
            log.exception("could not enqueue message %s", mid)


def send_email(to, subject, body):
    if not cfg.smtp_host:
        raise RuntimeError("SMTP is not configured")
    e = EmailMessage()
    e["From"], e["To"], e["Subject"] = cfg.smtp_from or cfg.smtp_user, to, subject
    e.set_content(body)
    tls = ssl.create_default_context()  # smtplib does not check the server's certificate unless told to
    implicit = cfg.smtp_port == 465
    with (smtplib.SMTP_SSL(cfg.smtp_host, cfg.smtp_port, timeout=20, context=tls) if implicit else smtplib.SMTP(cfg.smtp_host, cfg.smtp_port, timeout=20)) as s:
        if not implicit:
            s.starttls(context=tls)
        if cfg.smtp_user:
            s.login(cfg.smtp_user, cfg.smtp_password)
        s.send_message(e)


def send_whatsapp(to, tpl, params):
    """Business-initiated messages must use a template approved in Meta Business Manager.
    Its {{1}}, {{2}}... follow the order placeholders first appear in our template body."""
    if not (cfg.wa_token and cfg.wa_phone_number_id):
        raise RuntimeError("WhatsApp is not configured")
    names = list(dict.fromkeys(re.findall(r"\{(\w+)\}", tpl["body"])))
    r = httpx.post(f"https://graph.facebook.com/{cfg.wa_api_version}/{cfg.wa_phone_number_id}/messages", timeout=20,
                   headers={"Authorization": f"Bearer {cfg.wa_token}"},
                   json={"messaging_product": "whatsapp", "to": intl(to), "type": "template", "template": {
                       "name": tpl["wa_template"], "language": {"code": tpl["wa_language"]},
                       "components": [{"type": "body", "parameters": [
                           {"type": "text", "text": re.sub(r"\s+", " ", str(params.get(n) or "-"))} for n in names]}]
                           # Meta's sign-in code templates also need the code for their "copy code" button
                           + ([{"type": "button", "sub_type": "url", "index": "0", "parameters": [{"type": "text", "text": params["code"]}]}] if tpl.get("otp") else [])}})
    if r.status_code >= 400:
        raise RuntimeError(f"WhatsApp {r.status_code}: {r.text[:300]}")
    return r.json()["messages"][0]["id"]


def send_sms(to, text):
    if not cfg.sms_url:
        raise RuntimeError("SMS gateway is not configured")
    r = httpx.post(cfg.sms_url, timeout=20, data={cfg.sms_field_key: cfg.sms_api_key, cfg.sms_field_sender: cfg.sms_sender_id,
                                                  cfg.sms_field_to: intl(to), cfg.sms_field_text: text})
    if r.status_code >= 400:
        raise RuntimeError(f"SMS {r.status_code}: {r.text[:300]}")


def deliver(mid):
    # Claim the row first so a retried job can never send twice.
    with session() as db:
        m = db.one("UPDATE messages SET status='sending' WHERE id=%s AND status='queued' RETURNING *", [mid])
        if not m:
            return
        c = db.get("clients", m["client_id"])
        if not c["opt_in"]:  # consent withdrawn while queued
            db.update("messages", mid, {"status": "blocked", "error": "no consent"})
            return
        tpl = db.one("SELECT * FROM message_templates WHERE key=%s", [m["template"]])
    try:
        pid, status = None, "sent"
        if cfg.messaging_dry_run:
            status = "simulated"
        elif m["channel"] == "whatsapp":
            pid = send_whatsapp(m["recipient"], tpl, m["params"])
        elif m["channel"] == "email":
            send_email(m["recipient"], m["subject"], m["content"])
        else:
            send_sms(m["recipient"], m["content"])
        with session() as db:
            db.run("UPDATE messages SET status=%s, provider_id=%s, sent_at=now() WHERE id=%s", [status, pid, mid])
    except Exception as e:
        log.warning("message %s failed on %s: %s", mid, m["channel"], e)
        with session() as db:
            failed(db, mid, str(e))


def failed(db, mid, error):
    """Mark failed once and hand over to the next channel."""
    m = db.one("UPDATE messages SET status='failed', error=%s WHERE id=%s AND status<>'failed' RETURNING *", [error[:500], mid])
    if not m or not m["client_id"]:
        return
    c = db.one("SELECT * FROM clients WHERE id=%s AND deleted_at IS NULL", [m["client_id"]])
    nxt = c and c["opt_in"] and route(db, c, after=m["channel"])
    if nxt:
        n = db.insert("messages", {"client_id": c["id"], "channel": nxt, "recipient": address(c, nxt), "template": m["template"],
                                   "params": Jsonb(m["params"]), "content": m["content"], "subject": m["subject"],
                                   "automatic": m["automatic"], "fallback_of": mid})
        db.after_commit.append(lambda: dispatch(n["id"]))


def inbound(db, phone, text):
    """STOP stops everything immediately; START resumes."""
    from .util import norm_phone
    word = re.sub(r"[^\w]", "", (text or "")).strip().upper()
    p = norm_phone(phone) or norm_phone("+" + phone.lstrip("+"))
    if p and word in ("STOP", "UNSUBSCRIBE", "স্টপ", "START"):
        return db.run("UPDATE clients SET opt_in=%s, opt_changed_at=now() WHERE (phone=%s OR whatsapp=%s) AND deleted_at IS NULL",
                      [word == "START", p, p])
    return 0
