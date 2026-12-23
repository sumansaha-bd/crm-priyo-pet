"""Bring in old records:  python -m app.import_csv old.csv [--commit]
Columns: client_name, phone, whatsapp, email, address, pet_name, species, breed, sex, dob (YYYY-MM-DD), allergies
One row per pet; rows with the same phone join one client. Without --commit nothing is saved, only checked.
Imported clients start WITHOUT message consent: consent must be asked for, not assumed."""
import csv
import sys

from pydantic import ValidationError

from .db import session
from .routers.clients import ClientIn, PetIn


def run(path, commit):
    ok, bad = 0, []
    with open(path, encoding="utf-8-sig", newline="") as f, session() as db:
        for n, x in enumerate(csv.DictReader(f), 2):
            try:
                c = ClientIn(name=x["client_name"], phone=x["phone"], whatsapp=x.get("whatsapp"), email=x.get("email"), address=x.get("address"))
                p = PetIn(name=x["pet_name"], species=(x.get("species") or "other").strip().lower(), breed=x.get("breed"), sex=(x.get("sex") or "unknown").strip().lower(),
                          dob=x.get("dob"), allergies=x.get("allergies")) if (x.get("pet_name") or "").strip() else None
            except (ValidationError, KeyError) as e:
                bad.append(f"line {n}: {e.errors()[0]['loc'][0] + ': ' + e.errors()[0]['msg'] if isinstance(e, ValidationError) else f'missing column {e}'}")
                continue
            cl = db.one("SELECT id FROM clients WHERE phone=%s AND deleted_at IS NULL", [c.phone]) or db.insert("clients", c.model_dump())
            if p and not db.one("SELECT 1 FROM pets WHERE client_id=%s AND lower(name)=lower(%s) AND deleted_at IS NULL", [cl["id"], p.name]):
                db.insert("pets", {**p.model_dump(), "client_id": cl["id"]})
            ok += 1
        if not commit:
            db.conn.rollback()
    print(*bad, sep="\n")
    print(f"{ok} rows ok, {len(bad)} rejected, {'saved' if commit else 'NOT saved (add --commit)'}")


if __name__ == "__main__":
    run(sys.argv[1], "--commit" in sys.argv) if len(sys.argv) > 1 else sys.exit(__doc__)
