"""PDFs via WeasyPrint/Pango, which shapes Bangla conjuncts correctly; the font is embedded."""
import base64
import functools
from datetime import date, datetime
from zoneinfo import ZoneInfo

import segno
from fastapi import Response
from jinja2 import Environment, FileSystemLoader
from markupsafe import Markup

from . import gateways, storage
from .config import BASE, cfg
from .errors import fail

DHAKA = ZoneInfo("Asia/Dhaka")
env = Environment(loader=FileSystemLoader(BASE / "app" / "templates"), autoescape=True)
env.filters["taka"] = lambda x: f"৳{x:,.2f}"
env.filters["g"] = lambda x: f"{x:,.3f}".rstrip("0").rstrip(".")
env.filters["d"] = lambda x: (x.astimezone(DHAKA) if isinstance(x, datetime) else x).strftime("%d/%m/%Y") if x else ""
env.filters["css"] = lambda x: Markup("".join(ch for ch in x if ch not in "\"\\<>\n\r"))
SPECIES = {"dog": "Dog / কুকুর", "cat": "Cat / বিড়াল", "other": "Other / অন্যান্য"}
SEX = {"male": "Male / পুরুষ", "female": "Female / স্ত্রী", "unknown": "-"}
METHOD = {"cash": "নগদ / Cash", "bkash": "bKash", "nagad": "Nagad", "card": "Card", "points": "পয়েন্ট / Points", "online": "অনলাইন / Online"}


@functools.lru_cache(1)
def _fonts():
    from weasyprint.text.fonts import FontConfiguration
    return FontConfiguration()


def _fetcher():
    """Templates only use bundled fonts and data: URIs; never let a document fetch anything else."""
    from weasyprint.urls import URLFetcher

    class Local(URLFetcher):
        def fetch(self, url, headers=None):
            if not url.startswith(("data:", (BASE / "assets").as_uri())):
                raise ValueError("blocked url")
            return super().fetch(url, headers)
    return Local(allowed_protocols={"file", "data"})


def render(db, tpl, name, branch=None, **ctx):
    from weasyprint import HTML
    s = db.settings()
    br = branch and db.one("SELECT address, phone FROM branches WHERE id=%s", [branch])
    if br:  # a branch with its own address prints that one
        s |= {"clinic_address": br["address"] or s["clinic_address"], "clinic_phone": br["phone"] or s["clinic_phone"]}
    logo = None
    if s.get("logo"):
        logo = f"data:{storage.TYPES[s['logo'].rsplit('.', 1)[1]]};base64," + base64.b64encode(storage.read(s["logo"])).decode()
    html = env.get_template(tpl).render(s=s, logo=logo, fonts=(BASE / "assets" / "fonts").as_uri(), SPECIES=SPECIES, SEX=SEX, METHOD=METHOD, now=datetime.now(DHAKA), **ctx)
    doc = HTML(string=html, url_fetcher=_fetcher()).render(font_config=_fonts())
    if tpl == "receipt.html":  # thermal roll: cut the page to the content height
        box = doc.pages[0]._page_box
        end = max((c.position_y + c.height for c in box.descendants() if getattr(c, "height", None) not in (None, "auto") and c.element_tag == "footer"), default=doc.pages[0].height)
        html = html.replace("80mm 1000mm", f"80mm {end * 25.4 / 96 + 6:.0f}mm")
        doc = HTML(string=html, url_fetcher=_fetcher()).render(font_config=_fonts())
    return Response(doc.write_pdf(), media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{name}.pdf"', "Cache-Control": "private, no-store"})


def qr(kind, h):
    url = f"{cfg.base_url}/verify/{kind}/{h}"
    return Markup(segno.make(url, error="m").svg_inline(scale=3, border=1))


def age(dob):
    if not dob:
        return "-"
    m = (date.today().year - dob.year) * 12 + date.today().month - dob.month - (date.today().day < dob.day)
    return f"{m // 12}y {m % 12}m" if m >= 12 else f"{max(m, 0)}m"


def _visit(db, id):
    v = db.get("visits", id)
    v["pet"] = db.one("SELECT * FROM pets WHERE id=%s", [v["pet_id"]])
    v["pet"]["age"] = age(v["pet"]["dob"])
    v["client"] = db.one("SELECT * FROM clients WHERE id=%s", [v["pet"]["client_id"]])
    v["doctor"] = db.one("SELECT name, registration_no, phone FROM users WHERE id=%s", [v["doctor_id"]])
    return v


def prescription(db, id):
    rx = db.get("prescriptions", id)
    if rx["status"] != "final":
        fail(409, "Finalize the prescription before printing", "প্রিন্টের আগে প্রেসক্রিপশন চূড়ান্ত করুন")
    items = db.all("SELECT i.*, p.generic_name FROM prescription_items i LEFT JOIN products p ON p.id=i.product_id WHERE prescription_id=%s ORDER BY i.id", [id])
    newer = db.val("SELECT version_number FROM prescriptions WHERE parent_prescription_id=%s AND status='final'", [id])
    return render(db, "prescription.html", f"prescription-{id}-v{rx['version_number']}", rx=rx, items=items, branch=db.val("SELECT branch_id FROM visits WHERE id=%s", [rx["visit_id"]]), v=_visit(db, rx["visit_id"]), newer=newer, qr=qr("rx", rx["qr_hash"]))


def consent(db, visit_id, procedure):
    return render(db, "consent.html", f"consent-{visit_id}", v=_visit(db, visit_id), procedure=procedure)


def invoice_data(db, id):
    i = db.get("invoices", id)
    i["items"] = db.all("""SELECT it.*, coalesce((SELECT sum(quantity) FROM invoice_return_items r WHERE r.invoice_item_id=it.id),0) returned_qty
                           FROM invoice_items it WHERE invoice_id=%s ORDER BY id""", [id])
    i["payments"] = db.all("SELECT * FROM payments WHERE invoice_id=%s ORDER BY id", [id])
    i["returns"] = db.all("SELECT * FROM invoice_returns WHERE invoice_id=%s ORDER BY id", [id])
    i["client"] = db.one("SELECT id, name, phone, address FROM clients WHERE id=%s", [i["client_id"]])
    i["pet"] = db.one("SELECT id, name, species FROM pets WHERE id=%s", [i["pet_id"]])
    i["doctor_name"] = db.val("SELECT name FROM users WHERE id=%s", [i["doctor_id"]])
    i["membership"] = db.val("SELECT p.name FROM memberships m JOIN membership_plans p ON p.id=m.plan_id WHERE m.id=%s", [i["membership_id"]])
    i["points"] = db.val("SELECT coalesce(sum(points),0) FROM loyalty_entries WHERE invoice_id=%s AND kind='earn'", [id])
    i["due"] = i["total"] - i["returned"] - i["paid"]
    return i


def invoice(db, id, size):
    i = invoice_data(db, id)
    return render(db, "invoice.html" if size == "a4" else "receipt.html", i["invoice_no"], branch=i["branch_id"], i=i, qr=qr("invoice", i["qr_hash"]))


def report(db, en, bn, cols, rows, totals, start, end):
    return render(db, "report.html", f"report-{start}-{end}", en=en, bn=bn, cols=cols, rows=rows, totals=totals, start=start, end=end)


def verify_page(db, kind, h):
    """Public page behind the QR code: enough to prove authenticity, no contact or medical details."""
    s, doc = db.settings(), None
    if kind == "rx":
        doc = db.one("""SELECT 'প্রেসক্রিপশন / Prescription' kind, '#'||r.id||' v'||r.version_number AS no, r.rx_date AS day, u.name doctor, u.registration_no, p.name pet, NULL::numeric total,
            EXISTS (SELECT 1 FROM prescriptions n WHERE n.parent_prescription_id=r.id AND n.status='final') superseded
            FROM prescriptions r JOIN visits v ON v.id=r.visit_id JOIN pets p ON p.id=v.pet_id JOIN users u ON u.id=r.doctor_id WHERE r.qr_hash=%s AND r.status='final'""", [h])
    elif kind == "invoice":
        doc = db.one("""SELECT 'ইনভয়েস / Invoice' kind, i.invoice_no AS no, i.invoice_date AS day, NULL doctor, NULL registration_no, p.name pet, i.total, false superseded, i.total-i.returned-i.paid due
            FROM invoices i LEFT JOIN pets p ON p.id=i.pet_id WHERE i.qr_hash=%s""", [h])
    return env.get_template("verify.html").render(s=s, doc=doc, pay=f"/portal/pay/{h}" if doc and kind == "invoice" and doc["due"] > 0 and gateways.available() else None), 200 if doc else 404
