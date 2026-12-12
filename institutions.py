"""
Institutional master data: KVS Regional Offices and the KV master list.

The Superadmin maintains this data. Regional Offices are seeded once (and can
be edited); the KV master list is imported as CSV.
"""
import csv
import io
import re

from models import KendriyaVidyalaya, Region

# KVS Regional Offices. Seeded only when the table is empty; editable by the Superadmin.
DEFAULT_REGIONS = [
    "Agra", "Ahmedabad", "Bengaluru", "Bhopal", "Bhubaneswar", "Chandigarh", "Chennai",
    "Dehradun", "Delhi", "Ernakulam", "Guwahati", "Gurugram", "Hyderabad", "Jabalpur",
    "Jaipur", "Jammu", "Kolkata", "Lucknow", "Mumbai", "Patna", "Raipur", "Ranchi",
    "Silchar", "Tinsukia", "Varanasi",
]

CSV_HEADERS = ["kv_code", "kv_name", "region", "cbse_school_code", "state", "is_active"]


def seed_regions(db):
    if db.query(Region).count() == 0:
        for name in DEFAULT_REGIONS:
            db.add(Region(code=name.upper(), name=name))
        db.commit()


def region_lookup(db):
    out = {}
    for r in db.query(Region).all():
        out[r.name.strip().lower()] = r
        out[r.code.strip().lower()] = r
    return out


_CODE_RE = re.compile(r"^[A-Za-z0-9\-/]{1,20}$")
_SCHOOL_CODE_RE = re.compile(r"^\d{3,10}$")


def import_kv_csv(db, raw: bytes, dry_run=False):
    """
    Upsert KV master records from CSV (keyed by kv_code).

    Returns {"created", "updated", "errors": [(line, message)], "total"}.
    Nothing is written if any line has an error.
    """
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    reader = csv.DictReader(io.StringIO(text))
    headers = [h.strip().lower() for h in (reader.fieldnames or [])]
    if "kv_code" not in headers or "kv_name" not in headers or "region" not in headers:
        return {"created": 0, "updated": 0, "total": 0,
                "errors": [(1, "CSV must have columns: kv_code, kv_name, region "
                               "(optional: cbse_school_code, state, is_active)")]}
    regions = region_lookup(db)
    existing = {k.kv_code.lower(): k for k in db.query(KendriyaVidyalaya).all()}
    by_school = {k.cbse_school_code: k for k in existing.values() if k.cbse_school_code}
    seen_codes, seen_school = {}, {}
    rows, errors = [], []
    for i, row in enumerate(reader, start=2):
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
        if not any(row.values()):
            continue
        code, name, reg = row.get("kv_code", ""), row.get("kv_name", ""), row.get("region", "")
        school = row.get("cbse_school_code", "")
        if not _CODE_RE.match(code):
            errors.append((i, f"Invalid kv_code '{code}'"))
            continue
        if not name:
            errors.append((i, "kv_name is required"))
            continue
        region = regions.get(reg.lower())
        if not region:
            errors.append((i, f"Unknown region '{reg}'"))
            continue
        if school and not _SCHOOL_CODE_RE.match(school):
            errors.append((i, f"Invalid cbse_school_code '{school}' (digits only)"))
            continue
        if code.lower() in seen_codes:
            errors.append((i, f"Duplicate kv_code '{code}' (also on line {seen_codes[code.lower()]})"))
            continue
        seen_codes[code.lower()] = i
        if school:
            if school in seen_school:
                errors.append((i, f"CBSE school code {school} repeated (line {seen_school[school]})"))
                continue
            seen_school[school] = i
            owner = by_school.get(school)
            if owner and owner.kv_code.lower() != code.lower():
                errors.append((i, f"CBSE school code {school} is already mapped to KV {owner.kv_code}"))
                continue
        active = row.get("is_active", "").lower() not in ("0", "false", "no", "n", "inactive")
        rows.append((code, name, region, school or None, row.get("state", ""), active))
    if errors or dry_run:
        return {"created": 0, "updated": 0, "total": len(rows), "errors": errors}
    created = updated = 0
    for code, name, region, school, state, active in rows:
        kv = existing.get(code.lower())
        if kv:
            kv.name, kv.region_id, kv.state, kv.is_active = name, region.id, state, active
            if school is not None:
                kv.cbse_school_code = school
            updated += 1
        else:
            db.add(KendriyaVidyalaya(kv_code=code, name=name, region_id=region.id,
                                     cbse_school_code=school, state=state, is_active=active))
            created += 1
    db.commit()
    return {"created": created, "updated": updated, "total": len(rows), "errors": []}


def export_kv_csv(db) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(CSV_HEADERS)
    for kv in db.query(KendriyaVidyalaya).order_by(KendriyaVidyalaya.region_id, KendriyaVidyalaya.name).all():
        w.writerow([kv.kv_code, kv.name, kv.region.name if kv.region else "", kv.cbse_school_code or "",
                    kv.state or "", "1" if kv.is_active else "0"])
    return buf.getvalue()


def kv_public_dict(kv):
    return {"id": kv.id, "kv_code": kv.kv_code, "name": kv.name, "region_id": kv.region_id}


def kv_institution_dict(kv):
    """Institution record supplied to authorised KV/RO users for local association."""
    return {"id": kv.id, "kv_code": kv.kv_code, "name": kv.name, "region_id": kv.region_id,
            "region": kv.region.name if kv.region else "", "cbse_school_code": kv.cbse_school_code or "",
            "state": kv.state or "", "is_active": bool(kv.is_active)}
