"""Celery worker and schedule. Times are Asia/Dhaka."""
import logging

from celery import Celery
from celery.schedules import crontab

from . import messaging
from .config import cfg
from .db import session
from .util import num

log = logging.getLogger("tasks")
if cfg.sentry_dsn:
    import sentry_sdk
    sentry_sdk.init(cfg.sentry_dsn, environment=cfg.env, send_default_pii=False)

celery = Celery("priyo", broker=cfg.redis_url)
celery.conf.update(
    timezone="Asia/Dhaka", enable_utc=True, task_acks_late=True, broker_connection_retry_on_startup=True,
    task_publish_retry_policy={"max_retries": 1}, broker_transport_options={"socket_connect_timeout": 3},
    beat_schedule={
        "daily": {"task": "app.tasks.daily", "schedule": crontab(hour=9, minute=0)},
        "sweep": {"task": "app.tasks.sweep", "schedule": crontab(minute="*/10")},
        "payments": {"task": "app.tasks.check_payments", "schedule": crontab(minute="*/30")},
        "backup": {"task": "app.tasks.backup", "schedule": crontab(hour=2, minute=0)},
        "restore-test": {"task": "app.tasks.restore_test", "schedule": crontab(hour=3, minute=0, day_of_month=1)},
    })


@celery.task
def send_message(mid):
    messaging.deliver(mid)


@celery.task
def sweep():
    """Send rows left in the queue because the broker was unavailable."""
    with session() as db:
        ids = [r["id"] for r in db.all("SELECT id FROM messages WHERE status='queued' AND created_at < now() - interval '5 minutes' LIMIT 200")]
    for i in ids:
        send_message(i)


@celery.task
def daily():
    n = send_reminders()
    email_stock_alerts()
    return n


def send_reminders():
    """7 days and 1 day before a vaccine, dewormer or checkup. Safe to run twice: dedupe_key is unique."""
    n = 0
    with session() as db:
        for d in db.all("SELECT *, due_on - current_date AS days FROM dues WHERE due_on - current_date IN (1,7) AND opt_in"):
            c = db.get("clients", d["client_id"])
            if messaging.queue(db, c, f"reminder_{d['kind']}", {"pet": d["pet_name"], "name": d["name"], "date": d["due_on"].strftime("%d/%m/%Y")},
                               automatic=True, dedupe=f"{d['kind']}:{d['ref_id']}:{d['due_on']}:{d['days']}"):
                n += 1
        for m in db.all("""SELECT m.id, m.client_id, m.ends_on, p.name FROM memberships m JOIN membership_plans p ON p.id=m.plan_id JOIN invoices i ON i.id=m.invoice_id
                           WHERE m.deleted_at IS NULL AND i.status='paid' AND m.ends_on - current_date IN (3,15)
                             AND NOT EXISTS (SELECT 1 FROM memberships n WHERE n.client_id=m.client_id AND n.deleted_at IS NULL AND n.ends_on>m.ends_on)"""):
            if messaging.queue(db, db.get("clients", m["client_id"]), "membership_expiry", {"name": m["name"], "date": m["ends_on"].strftime("%d/%m/%Y")},
                               automatic=True, dedupe=f"membership:{m['id']}:{m['ends_on']}:{db.val('SELECT %s-current_date', [m['ends_on']])}"):
                n += 1
    return n


@celery.task
def check_payments():
    """Ask the gateways about payments whose customer never came back to our page."""
    from .routers.pay import finish
    with session() as db:
        rows = db.all("SELECT token FROM online_payments WHERE status='initiated' AND created_at BETWEEN now()-interval '3 days' AND now()-interval '15 minutes'")
    for x in rows:
        try:
            finish(x["token"], {})
        except Exception:
            log.exception("could not check an online payment")


def stock_alerts(db):
    days = int(db.settings().get("expiry_alert_days") or 60)
    low = db.all("""SELECT p.id, p.name, p.base_unit, s.stock, p.reorder_level FROM products p JOIN product_stock s ON s.product_id=p.id
                    WHERE p.deleted_at IS NULL AND p.type<>'service' AND s.stock < p.reorder_level ORDER BY s.stock/nullif(p.reorder_level,0), p.name""")
    exp = db.all("""SELECT b.id, p.name, p.base_unit, b.batch_no, b.quantity, b.expiry, b.expiry < current_date AS expired FROM stock_batches b
                    JOIN products p ON p.id=b.product_id WHERE b.deleted_at IS NULL AND (app_branch() IS NULL OR b.branch_id=app_branch()) AND b.quantity>0 AND b.expiry <= current_date + %s::int ORDER BY b.expiry""", [days])
    return low, exp


def email_stock_alerts():
    with session() as db:
        low, exp = stock_alerts(db)
        to = db.settings().get("manager_email")
    if not to or not (low or exp):
        return
    body = "কম স্টক / Low stock\n" + "\n".join(f"- {r['name']}: {num(r['stock'])} {r['base_unit']} (reorder {num(r['reorder_level'])})" for r in low)
    body += "\n\nমেয়াদ শেষ বা শেষের পথে / Expired or expiring\n" + "\n".join(
        f"- {r['name']} [{r['batch_no']}]: {num(r['quantity'])} {r['base_unit']}, {r['expiry']:%d/%m/%Y}{' EXPIRED' if r['expired'] else ''}" for r in exp)
    if cfg.messaging_dry_run:
        log.info("dry run, stock email to manager:\n%s", body)
    else:
        messaging.send_email(to, "স্টক সতর্কতা / Stock alert", body)


@celery.task
def backup():
    from .backup import create
    return str(create())


@celery.task
def restore_test():
    from .backup import verify
    return verify()
