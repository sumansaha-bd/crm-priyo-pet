import csv
import io
from datetime import date
from typing import Literal

from fastapi import APIRouter, Response

from .. import pdf
from ..errors import fail
from ..security import Ctx, need
from ..tasks import stock_alerts

r = APIRouter(tags=["dashboard & reports"])

# name -> (title en, title bn, [(column, en, bn, total?)], sql). All read the sales_lines ledger; returns are negative on the day they happen.
REPORTS = {
    "daily-sales": ("Daily sales", "দৈনিক বিক্রয়", [("day", "Date", "তারিখ", 0), ("invoices", "Invoices", "ইনভয়েস", 1), ("services", "Services", "সেবা", 1),
                    ("goods", "Products", "পণ্য", 1), ("returns", "Returns", "ফেরত", 1), ("net", "Net sales", "নিট বিক্রি", 1)], """
        SELECT day, count(DISTINCT invoice_id) FILTER (WHERE qty>0) invoices, coalesce(sum(amount) FILTER (WHERE qty>0 AND item_type='service'),0) services,
          coalesce(sum(amount) FILTER (WHERE qty>0 AND item_type<>'service'),0) goods, coalesce(sum(amount) FILTER (WHERE qty<0),0) returns, sum(amount) net
        FROM sales_lines WHERE day BETWEEN %(a)s AND %(b)s GROUP BY day ORDER BY day"""),
    "monthly-income": ("Monthly income", "মাসিক আয়", [("month", "Month", "মাস", 0), ("services", "Services", "সেবা", 1), ("goods", "Products", "পণ্য", 1),
                       ("net", "Net sales", "নিট বিক্রি", 1), ("cost", "Cost of goods", "পণ্যের ক্রয়মূল্য", 1), ("commission", "Commission", "কমিশন", 1), ("profit", "Gross profit", "মোট লাভ", 1)], """
        SELECT to_char(day,'YYYY-MM') AS month, coalesce(sum(amount) FILTER (WHERE item_type='service'),0) services, coalesce(sum(amount) FILTER (WHERE item_type<>'service'),0) goods,
          sum(amount) net, sum(cost) AS cost, sum(commission) commission, sum(amount-cost-commission) profit
        FROM sales_lines WHERE day BETWEEN %(a)s AND %(b)s GROUP BY 1 ORDER BY 1"""),
    "doctors": ("Doctor visits & commission", "ডাক্তার অনুযায়ী ভিজিট ও কমিশন", [("doctor", "Doctor", "ডাক্তার", 0), ("visits", "Visits", "ভিজিট", 1), ("rate", "Current rate %", "বর্তমান হার %", 0),
                ("service_income", "Service income", "সেবার আয়", 1), ("commission", "Commission", "কমিশন", 1)], """
        SELECT u.name doctor, (SELECT count(*) FROM visits v WHERE v.doctor_id=u.id AND v.deleted_at IS NULL AND v.visit_at::date BETWEEN %(a)s AND %(b)s) visits,
          u.commission_rate rate, coalesce(s.inc,0) service_income, coalesce(s.com,0) commission
        FROM users u LEFT JOIN (SELECT doctor_id, sum(amount) FILTER (WHERE item_type='service') inc, sum(commission) com FROM sales_lines
          WHERE day BETWEEN %(a)s AND %(b)s GROUP BY 1) s ON s.doctor_id=u.id WHERE u.role='doctor' ORDER BY commission DESC, u.name"""),
    "product-profit": ("Profit by product", "পণ্য অনুযায়ী লাভ", [("product", "Product", "পণ্য", 0), ("qty", "Qty sold", "বিক্রির পরিমাণ", 0), ("net", "Net sales", "নিট বিক্রি", 1),
                       ("cost", "Cost", "ক্রয়মূল্য", 1), ("profit", "Profit", "লাভ", 1), ("margin", "Margin %", "মার্জিন %", 0)], """
        SELECT p.name product, sum(qty) qty, sum(amount) net, sum(cost) AS cost, sum(amount-cost) profit, round(100*sum(amount-cost)/nullif(sum(amount),0),1) margin
        FROM sales_lines l JOIN products p ON p.id=l.product_id WHERE day BETWEEN %(a)s AND %(b)s AND item_type<>'service' GROUP BY p.id, p.name ORDER BY profit DESC"""),
    "branches": ("Branches", "শাখা অনুযায়ী", [("branch", "Branch", "শাখা", 0), ("invoices", "Invoices", "ইনভয়েস", 1), ("services", "Services", "সেবা", 1), ("goods", "Products", "পণ্য", 1),
                 ("net", "Net sales", "নিট বিক্রি", 1), ("profit", "Gross profit", "মোট লাভ", 1)], """
        SELECT b.name branch, count(DISTINCT l.invoice_id) FILTER (WHERE qty>0) invoices, coalesce(sum(amount) FILTER (WHERE item_type='service'),0) services,
          coalesce(sum(amount) FILTER (WHERE item_type<>'service'),0) goods, coalesce(sum(amount),0) net, coalesce(sum(amount-cost-commission),0) profit
        FROM branches b LEFT JOIN sales_lines l ON l.branch_id=b.id AND day BETWEEN %(a)s AND %(b)s
        WHERE b.deleted_at IS NULL AND (app_branch() IS NULL OR b.id=app_branch()) GROUP BY b.id ORDER BY net DESC, b.name"""),
    "care": ("Grooming & boarding", "গ্রুমিং ও বোর্ডিং", [("service", "Service", "সার্ভিস", 0), ("count", "Bookings", "বুকিং", 1), ("qty", "Quantity / nights", "পরিমাণ / রাত", 1), ("net", "Invoiced", "ইনভয়েস হয়েছে", 1)], """
        SELECT p.name service, count(*) AS count, coalesce(sum(x.n),0) qty, coalesce(sum(x.net),0) net FROM (
          SELECT g.product_id, 1 n, (SELECT sum(net_total) FROM invoice_items it WHERE it.invoice_id=g.invoice_id AND it.product_id=g.product_id) net FROM grooming_jobs g
            WHERE g.status='completed' AND g.deleted_at IS NULL AND g.starts_at::date BETWEEN %(a)s AND %(b)s AND (app_branch() IS NULL OR g.branch_id=app_branch())
          UNION ALL SELECT k.product_id, s.check_out-s.check_in, (SELECT sum(net_total) FROM invoice_items it WHERE it.invoice_id=s.invoice_id AND it.product_id=k.product_id) FROM boarding_stays s JOIN kennels k ON k.id=s.kennel_id
            WHERE s.status='checked_out' AND s.deleted_at IS NULL AND s.check_out BETWEEN %(a)s AND %(b)s AND (app_branch() IS NULL OR s.branch_id=app_branch())
        ) x JOIN products p ON p.id=x.product_id GROUP BY p.id ORDER BY net DESC, p.name"""),
}


@r.get("/dashboard")
def dashboard(c: Ctx = need("client.read")):
    db, u = c.db, c.user
    mine = u["id"] if u["role"] == "doctor" else None
    low, exp = stock_alerts(db)
    d = {"appointments": db.all("""SELECT a.id, a.starts_at, a.status, a.type, p.id pet_id, p.name pet_name, p.species, c.name client_name, u.name doctor_name FROM appointments a
            JOIN pets p ON p.id=a.pet_id JOIN clients c ON c.id=p.client_id JOIN users u ON u.id=a.doctor_id WHERE a.deleted_at IS NULL AND (app_branch() IS NULL OR a.branch_id=app_branch())
            AND a.starts_at>=current_date AND a.starts_at<current_date+1 AND (%s::bigint IS NULL OR a.doctor_id=%s) ORDER BY a.starts_at""", [mine, mine]),
         "dues": db.all("SELECT *, due_on-current_date AS days FROM dues WHERE due_on BETWEEN current_date AND current_date+7 ORDER BY due_on LIMIT 10"),
         "due_count": db.val("SELECT count(*) FROM dues WHERE due_on BETWEEN current_date AND current_date+7"),
         "overdue_count": db.val("SELECT count(*) FROM dues WHERE due_on<current_date"), "low": low, "expiring": exp}
    d["care"] = db.one("""SELECT (SELECT count(*) FROM grooming_jobs WHERE deleted_at IS NULL AND starts_at>=current_date AND starts_at<current_date+1 AND status NOT IN ('cancelled','no_show')
            AND (app_branch() IS NULL OR branch_id=app_branch())) grooming,
        (SELECT count(*) FROM boarding_stays WHERE deleted_at IS NULL AND status='checked_in' AND (app_branch() IS NULL OR branch_id=app_branch())) boarding,
        (SELECT count(*) FROM booking_requests WHERE deleted_at IS NULL AND status='pending' AND (app_branch() IS NULL OR branch_id=app_branch())) bookings,
        (SELECT count(*) FROM online_payments WHERE status='review') review""")
    if c.can("invoice.read"):
        d["receivables"] = db.all("""SELECT c.id client_id, coalesce(c.name,'Walk-in') name, c.phone, sum(total-returned-paid) due FROM invoices i LEFT JOIN clients c ON c.id=i.client_id
            WHERE total-returned-paid>0 AND (app_branch() IS NULL OR i.branch_id=app_branch()) GROUP BY c.id ORDER BY due DESC LIMIT 10""")
    if c.can("report.read"):
        d["income"] = db.one("""SELECT coalesce(sum(amount) FILTER (WHERE day=current_date),0) today, coalesce(sum(amount),0) AS month,
            (SELECT coalesce(sum(total-returned-paid),0) FROM invoices WHERE app_branch() IS NULL OR branch_id=app_branch()) due FROM sales_lines WHERE day>=date_trunc('month',current_date)""")
        d["income"]["collected_today"] = db.val("SELECT coalesce(sum(amount),0) FROM payments WHERE paid_at>=current_date AND method<>'points' AND (app_branch() IS NULL OR branch_id=app_branch())")
        d["trend"] = db.all("""SELECT g::date AS day, coalesce(sum(amount) FILTER (WHERE item_type='service'),0) services, coalesce(sum(amount) FILTER (WHERE item_type<>'service'),0) goods
            FROM generate_series(current_date-29,current_date,'1 day') g LEFT JOIN sales_lines l ON l.day=g::date GROUP BY g ORDER BY g""")
        d["top"] = db.all("""SELECT p.name, p.base_unit, sum(qty) qty, sum(amount) amount FROM sales_lines l JOIN products p ON p.id=l.product_id
            WHERE day>=current_date-29 AND item_type<>'service' GROUP BY p.id HAVING sum(qty)>0 ORDER BY sum(amount) DESC LIMIT 10""")
    return d


@r.get("/reports/{name}")
def report(name: str, start: date, end: date, format: Literal["json", "csv", "pdf"] = "json", c: Ctx = need("report.read")):
    if name not in REPORTS:
        fail(404, "Unknown report", "রিপোর্ট পাওয়া যায়নি")
    if end < start:
        fail(422, "End date is before start date", "শেষের তারিখ শুরুর আগে")
    en, bn, cols, q = REPORTS[name]
    rows = c.db.all(q, {"a": start, "b": end})
    totals = {k: sum(x[k] for x in rows) for k, *_, t in cols if t}
    if format == "json":
        return {"title": {"en": en, "bn": bn}, "columns": [{"key": k, "en": e, "bn": b, "total": bool(t)} for k, e, b, t in cols], "rows": rows, "totals": totals}
    if format == "pdf":
        return pdf.report(c.db, en, bn, cols, rows, totals, start, end)
    f = io.StringIO()
    w = csv.writer(f)
    w.writerow([f"{e} / {b}" for _, e, b, _ in cols])
    for x in rows:
        # a leading = + - @ in a name would run as a formula in Excel
        w.writerow(["'" + v if isinstance(v, str) and v[:1] in "=+-@\t\r" and v else v for v in (x[k] for k, *_ in cols)])
    w.writerow([totals.get(k, "Total" if i == 0 else "") for i, (k, *_) in enumerate(cols)])
    return Response("\ufeff" + f.getvalue(), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{name}-{start}-{end}.csv"'})
