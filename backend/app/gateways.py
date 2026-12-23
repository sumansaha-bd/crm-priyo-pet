"""Online payment gateways. Each one has start() -> (url to send the customer to, gateway reference)
and check() -> Result. A payment counts only when the gateway itself confirms it, server to server."""
import base64
import json
import re
import secrets
import time
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

import httpx

from .config import cfg


@dataclass
class Result:
    status: str  # paid, failed, pending, review
    trx_id: str | None = None
    amount: Decimal | None = None
    note: str | None = None


class GatewayError(Exception):
    pass


def available():
    out = []
    if cfg.sslcz_store_id and cfg.sslcz_store_password:
        out.append("sslcommerz")
    if cfg.bkash_app_key and cfg.bkash_app_secret and cfg.bkash_username and cfg.bkash_password:
        out.append("bkash")
    if cfg.nagad_merchant_id and cfg.nagad_public_key and cfg.nagad_private_key:
        out.append("nagad")
    return out


def _call(method, url, **k):
    try:
        r = httpx.request(method, url, timeout=25, **k)
        return r.json()
    except (httpx.HTTPError, ValueError) as e:
        raise GatewayError(f"{type(e).__name__} from the payment gateway") from e


# ---------- SSLCommerz ----------
def _ssl_start(op, inv, back, ipn, ip):
    c = inv["client"] or {}
    d = _call("POST", f"{cfg.sslcz_url}/gwprocess/v4/api.php", data={
        "store_id": cfg.sslcz_store_id, "store_passwd": cfg.sslcz_store_password, "total_amount": f"{op['amount']:.2f}", "currency": "BDT", "tran_id": op["order_no"],
        "success_url": back, "fail_url": back, "cancel_url": back + "?cancel=1", "ipn_url": ipn, "emi_option": 0, "shipping_method": "NO", "num_of_item": 1,
        "product_name": inv["invoice_no"], "product_category": "Veterinary", "product_profile": "general",
        # the gateway insists on an address and e-mail; nothing personal is sent beyond name and phone
        "cus_name": c.get("name") or "Customer", "cus_email": "no-reply@example.com", "cus_phone": c.get("phone") or "01700000000",
        "cus_add1": "Dhaka", "cus_city": "Dhaka", "cus_postcode": "1000", "cus_country": "Bangladesh"})
    if d.get("status") != "SUCCESS" or not d.get("GatewayPageURL"):
        raise GatewayError(str(d.get("failedreason") or "SSLCommerz refused the request")[:300])
    return d["GatewayPageURL"], d.get("sessionkey")


def _ssl_check(op, params):
    auth = {"store_id": cfg.sslcz_store_id, "store_passwd": cfg.sslcz_store_password, "v": 1, "format": "json"}
    if params.get("val_id"):
        rows = [_call("GET", f"{cfg.sslcz_url}/validator/api/validationserverAPI.php", params={"val_id": params["val_id"], **auth})]
    else:
        rows = _call("GET", f"{cfg.sslcz_url}/validator/api/merchantTransIDvalidationAPI.php", params={"tran_id": op["order_no"], **auth}).get("element") or []
    rows = [x for x in rows if x.get("tran_id") == op["order_no"]]
    for x in rows:
        if x.get("status") in ("VALID", "VALIDATED"):
            if x.get("currency_type", x.get("currency", "BDT")) != "BDT":
                return Result("review", x.get("bank_tran_id"), Decimal(str(x["amount"])), "paid in another currency")
            risky = str(x.get("risk_level", "0")) == "1"
            return Result("review" if risky else "paid", x.get("bank_tran_id") or x.get("val_id"), Decimal(str(x["amount"])), "the gateway marked it as risky" if risky else None)
    if any(x.get("status") in ("FAILED", "CANCELLED", "EXPIRED") for x in rows):
        return Result("failed", note=rows[-1]["status"].lower())
    return Result("pending")


# ---------- bKash tokenized checkout, without agreement ----------
_token = {"value": None, "until": 0.0}


def _bkash(path, body):
    if _token["until"] < time.time():
        d = _call("POST", f"{cfg.bkash_url}/tokenized/checkout/token/grant", headers={"username": cfg.bkash_username, "password": cfg.bkash_password, "Accept": "application/json"},
                  json={"app_key": cfg.bkash_app_key, "app_secret": cfg.bkash_app_secret})
        if not d.get("id_token"):
            raise GatewayError(str(d.get("statusMessage") or d.get("msg") or "bKash login failed")[:300])
        _token.update(value=d["id_token"], until=time.time() + min(int(d.get("expires_in") or 3600), 3600) - 300)
    return _call("POST", f"{cfg.bkash_url}/tokenized/checkout/{path}", headers={"Authorization": _token["value"], "X-APP-Key": cfg.bkash_app_key, "Accept": "application/json"}, json=body)


def _bkash_start(op, inv, back, ipn, ip):
    d = _bkash("create", {"mode": "0011", "payerReference": op["order_no"], "callbackURL": back, "amount": f"{op['amount']:.2f}", "currency": "BDT", "intent": "sale", "merchantInvoiceNumber": op["order_no"]})
    if not d.get("bkashURL") or not d.get("paymentID"):
        raise GatewayError(str(d.get("statusMessage") or d.get("errorMessage") or "bKash refused the request")[:300])
    return d["bkashURL"], d["paymentID"]


def _bkash_check(op, params):
    d = {}
    if params.get("status") == "success":  # the customer approved; this call takes the money
        d = _bkash("execute", {"paymentID": op["gateway_ref"]})
    if d.get("transactionStatus") != "Completed":  # already executed, or the answer was lost: ask
        d = _bkash("payment/status", {"paymentID": op["gateway_ref"]})
    if d.get("transactionStatus") == "Completed":
        if d.get("merchantInvoiceNumber", op["order_no"]) != op["order_no"] or d.get("currency", "BDT") != "BDT":
            return Result("review", d.get("trxID"), Decimal(str(d["amount"])), "bKash returned another invoice or currency")
        return Result("paid", d.get("trxID"), Decimal(str(d["amount"])))
    if params.get("status") in ("failure", "cancel"):
        return Result("failed", note=params["status"])
    return Result("pending", note=str(d.get("statusMessage") or "")[:300] or None)


# ---------- Nagad ----------
def _key(text, kind):
    text = text.replace("\\n", "\n").strip()
    if "BEGIN" not in text:
        body = re.sub(r"\s+", "", text)
        text = f"-----BEGIN {kind} KEY-----\n" + "\n".join(body[i:i + 64] for i in range(0, len(body), 64)) + f"\n-----END {kind} KEY-----\n"
    return text.encode()


def _nagad_seal(data):
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding
    raw = json.dumps(data, separators=(",", ":")).encode()
    pub = serialization.load_pem_public_key(_key(cfg.nagad_public_key, "PUBLIC"))
    prv = serialization.load_pem_private_key(_key(cfg.nagad_private_key, "PRIVATE"), None)
    return {"sensitiveData": base64.b64encode(pub.encrypt(raw, padding.PKCS1v15())).decode(), "signature": base64.b64encode(prv.sign(raw, padding.PKCS1v15(), hashes.SHA256())).decode()}


def _nagad_open(text):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import padding
    return json.loads(serialization.load_pem_private_key(_key(cfg.nagad_private_key, "PRIVATE"), None).decrypt(base64.b64decode(text), padding.PKCS1v15()))


def _nagad_start(op, inv, back, ipn, ip):
    h = {"X-KM-Api-Version": "v-0.2.0", "X-KM-IP-V4": ip, "X-KM-Client-Type": "MOBILE_WEB", "Accept": "application/json"}
    mid, now = cfg.nagad_merchant_id, datetime.now().strftime("%Y%m%d%H%M%S")
    d = _call("POST", f"{cfg.nagad_url}/api/dfs/check-out/initialize/{mid}/{op['order_no']}", headers=h, json={
        "accountNumber": cfg.nagad_merchant_number, "dateTime": now, **_nagad_seal({"merchantId": mid, "datetime": now, "orderId": op["order_no"], "challenge": secrets.token_hex(20).upper()})})
    if not d.get("sensitiveData"):
        raise GatewayError(str(d.get("message") or d.get("reason") or "Nagad refused the request")[:300])
    s = _nagad_open(d["sensitiveData"])
    ref = s["paymentReferenceId"]
    d = _call("POST", f"{cfg.nagad_url}/api/dfs/check-out/complete/{ref}", headers=h, json={
        **_nagad_seal({"merchantId": mid, "orderId": op["order_no"], "currencyCode": "050", "amount": f"{op['amount']:.2f}", "challenge": s["challenge"]}),
        "paymentRefId": ref, "merchantCallbackURL": back, "additionalMerchantInfo": {}})
    if not d.get("callBackUrl"):
        raise GatewayError(str(d.get("message") or d.get("reason") or "Nagad refused the request")[:300])
    return d["callBackUrl"], ref


def _nagad_check(op, params):
    d = _call("GET", f"{cfg.nagad_url}/api/dfs/verify/payment/{op['gateway_ref']}", headers={"X-KM-Api-Version": "v-0.2.0", "Accept": "application/json"})
    if d.get("status") == "Success":
        if d.get("orderId") != op["order_no"]:
            return Result("review", d.get("issuerPaymentRefNo"), Decimal(str(d["amount"])), "Nagad returned another order")
        return Result("paid", d.get("issuerPaymentRefNo") or op["gateway_ref"], Decimal(str(d["amount"])))
    if d.get("status") in ("Failed", "Aborted", "Cancelled", "InvalidRequest", "Fraud", "UnknownFailed"):
        return Result("failed", note=d["status"])
    return Result("pending", note=str(d.get("status") or d.get("message") or "")[:300] or None)


START = {"sslcommerz": _ssl_start, "bkash": _bkash_start, "nagad": _nagad_start}
CHECK = {"sslcommerz": _ssl_check, "bkash": _bkash_check, "nagad": _nagad_check}
