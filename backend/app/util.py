import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field

from .errors import fail

_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")


def norm_phone(s):
    """+880 1712-345678, 8801712345678, ০১৭১২৩৪৫৬৭৮ all become 01712345678."""
    raw = (s or "").translate(_DIGITS).strip()
    d = re.sub(r"\D", "", raw)
    if d.startswith("880") and len(d) == 13:
        d = d[2:]
    if re.fullmatch(r"01[3-9]\d{8}", d):
        return d
    if raw.startswith("+") and 8 <= len(d) <= 15 and not d.startswith("880"):
        return "+" + d
    return None


def intl(phone):
    """Digits with country code, as WhatsApp and SMS gateways expect."""
    return "88" + phone if phone.startswith("01") else phone.lstrip("+")


def _phone(v):
    p = norm_phone(v)
    if not p:
        raise ValueError("invalid phone number / ফোন নম্বর সঠিক নয়")
    return p


def _email(v):
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v):
        raise ValueError("invalid email / ইমেইল সঠিক নয়")
    return v


def _blank(v):
    return None if isinstance(v, str) and not v.strip() else v


Phone = Annotated[str, AfterValidator(_phone)]
Email = Annotated[str, AfterValidator(_email)]
Req = Annotated[str, Field(min_length=1, max_length=300)]
Text = Annotated[Annotated[str, Field(max_length=10000)] | None, BeforeValidator(_blank)]
OptPhone = Annotated[Phone | None, BeforeValidator(_blank)]
OptEmail = Annotated[Email | None, BeforeValidator(_blank)]
OptDate = Annotated[date | None, BeforeValidator(_blank)]
Num = Annotated[Decimal, Field(ge=0, le=Decimal("99999999"), allow_inf_nan=False)]
Pos = Annotated[Decimal, Field(gt=0, le=Decimal("99999999"), allow_inf_nan=False)]
OptNum = Annotated[Num | None, BeforeValidator(_blank)]
OptPos = Annotated[Pos | None, BeforeValidator(_blank)]


class In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def money(x):
    return Decimal(x).quantize(Decimal("0.01"), ROUND_HALF_UP)


def like(q):
    return "%" + re.sub(r"([\\%_])", r"\\\1", q.strip()) + "%"


def soft_delete(db, table, id):
    if not db.run(f"UPDATE {table} SET deleted_at=now() WHERE id=%s AND deleted_at IS NULL", [id]):
        fail(404, "Not found", "পাওয়া যায়নি")
    return {"ok": True}


def num(x):
    """Decimal('12.500') -> '12.5'"""
    return f"{Decimal(x):.3f}".rstrip("0").rstrip(".")
