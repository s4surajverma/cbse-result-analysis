"""
Result-analysis figures — the definitions used in the regional result
reports and the historical comparisons.

  Appeared  = registered − absent
  Pass      = result PASS · Comp = COMP · Fail = everything else that appeared
              (Essential Repeat, FAIL, UFM)
  Pass %    = Pass ÷ Appeared × 100        (compartment is NOT counted as pass)
  P.I.      = N×W ÷ (Total grades × 8) × 100 over the main-5 grades of the
              appeared candidates (A1 = 8 … D2 = 1, E = 0)
  Marks bands count PASSED candidates only, by main-5 percentage:
              33–44.9 · 45–59.9 · 60–74.9 · 75–89.9 · 90 & above

Every structure here is ADDITIVE (counts and sums), so blocks for several
KVs or several groups can be merged and the percentages derived afterwards.
Gender keys: "B" boys, "G" girls, "T" total.
"""
from core.aggregation import (
    _detect_stream_from_subjects,
    aggregate_subject_wise,
    get_all_a1_students,
    get_subject_toppers,
)

GRADES = ["A1", "A2", "B1", "B2", "C1", "C2", "D1", "D2", "E"]
GRADE_POINTS = {"A1": 8, "A2": 7, "B1": 6, "B2": 5, "C1": 4, "C2": 3, "D1": 2, "D2": 1, "E": 0}
BANDS = ["33-44.9", "45-59.9", "60-74.9", "75-89.9", "90+"]
BAND_LABELS = {"33-44.9": "33% to 44.9%", "45-59.9": "45% to 59.9%", "60-74.9": "60% to 74.9%",
               "75-89.9": "75% to 89.9%", "90+": "90% & above"}
STREAMS = ["Science", "Commerce", "Humanities", "Vocational"]
GENDERS = ("B", "G", "T")

_STREAM_MAP = {
    "science": "Science", "sci": "Science", "sc": "Science", "sci.": "Science",
    "commerce": "Commerce", "comm": "Commerce", "com": "Commerce", "com.": "Commerce",
    "humanities": "Humanities", "hum": "Humanities", "arts": "Humanities", "hum.": "Humanities",
    "vocational": "Vocational", "voc": "Vocational",
}


def pct(n, d):
    return round(n * 100.0 / d, 2) if d else 0.0


def _marks(v):
    if isinstance(v, (int, float)):
        return int(v)
    s = str(v or "").strip()
    return int(s) if s.isdigit() else 0


def _grade_key(g):
    """Grade bucket of a main-5 entry; None when no grade was awarded (e.g. UFM), which is not counted."""
    g = str(g or "").strip().upper()
    if g in GRADE_POINTS:
        return g
    if g == "D":            # legacy single-D grade
        return "D1"
    if not g:
        return None
    return "E"              # E1/E2/AB in an appeared candidate's main subject: graded, no points


def result_status(student):
    s = str(student.get("result_status", "")).strip().upper()
    if s == "PASS":
        return "PASS"
    if s == "COMP":
        return "COMP"
    if s in ("ABSENT", "AB", "ABST"):
        return "ABSENT"
    return "FAIL"


def gender_key(student):
    g = str(student.get("gender", "")).strip().upper()
    return "B" if g in ("M", "B", "BOY", "MALE") else "G" if g in ("F", "G", "GIRL", "FEMALE") else None


def stream_of(student):
    mapped = _STREAM_MAP.get(str(student.get("stream", "")).strip().lower())
    return mapped or _detect_stream_from_subjects(student.get("subjects", []))


def band_of(percentage):
    if percentage >= 90:
        return "90+"
    if percentage >= 75:
        return "75-89.9"
    if percentage >= 60:
        return "60-74.9"
    if percentage >= 45:
        return "45-59.9"
    return "33-44.9"        # a passed candidate below 33% (grace) is reported in the lowest band


# ---------------------------------------------------------------------------
# Result blocks (overall / stream) — additive
# ---------------------------------------------------------------------------

def empty_stats():
    return {"registered": 0, "absent": 0, "appeared": 0, "passed": 0, "comp": 0, "fail": 0,
            "grades": {g: 0 for g in GRADES}, "bands": {b: 0 for b in BANDS},
            "n95": 0, "pct_sum": 0.0, "pct_count": 0, "pi_pos_sum": 0.0, "pi_pos_count": 0}


def empty_block():
    return {k: empty_stats() for k in GENDERS}


def _add_student(st, student, status):
    st["registered"] += 1
    if status == "ABSENT":
        st["absent"] += 1
        return
    st["appeared"] += 1
    if status == "PASS":
        st["passed"] += 1
    elif status == "COMP":
        st["comp"] += 1
    else:
        st["fail"] += 1
    for sub in student.get("pi_subjects", []):
        g = _grade_key(sub.get("grade"))
        if g:
            st["grades"][g] += 1
    p = float(student.get("percentage", 0.0) or 0.0)
    if status == "PASS":
        st["bands"][band_of(p)] += 1
        if p >= 95:
            st["n95"] += 1
    if status in ("PASS", "COMP", "FAIL") and str(student.get("result_status", "")).upper() != "UFM" and p > 0:
        st["pct_sum"] += p
        st["pct_count"] += 1
    pi = float(student.get("pi_value", 0.0) or 0.0)
    if pi > 0:
        st["pi_pos_sum"] += pi
        st["pi_pos_count"] += 1


def result_block(calc, predicate=None):
    """B/G/T block for the calculated (main-5) students that satisfy predicate."""
    blk = empty_block()
    for s in calc:
        if predicate and not predicate(s):
            continue
        status = result_status(s)
        _add_student(blk["T"], s, status)
        gk = gender_key(s)
        if gk:
            _add_student(blk[gk], s, status)
    return blk


def stream_blocks(calc):
    out = {}
    for name in STREAMS:
        blk = result_block(calc, lambda s, n=name: stream_of(s) == n)
        if blk["T"]["registered"]:
            out[name] = blk
    return out


def merge_stats(a, b):
    out = empty_stats()
    for src in (a, b):
        if not src:
            continue
        for k in ("registered", "absent", "appeared", "passed", "comp", "fail", "n95", "pct_count", "pi_pos_count"):
            out[k] += src.get(k, 0) or 0
        for k in ("pct_sum", "pi_pos_sum"):
            out[k] += float(src.get(k, 0.0) or 0.0)
        for g in GRADES:
            out["grades"][g] += (src.get("grades") or {}).get(g, 0)
        for b in BANDS:
            out["bands"][b] += (src.get("bands") or {}).get(b, 0)
    return out


def merge_blocks(blocks):
    out = empty_block()
    for blk in blocks:
        if not blk:
            continue
        for k in GENDERS:
            out[k] = merge_stats(out[k], blk.get(k))
    return out


def figures(st):
    """Derived figures for one stats dict."""
    st = st or empty_stats()
    entries = sum(st["grades"].values())
    nxw = sum(GRADE_POINTS[g] * n for g, n in st["grades"].items())
    app = st["appeared"]
    return {
        "registered": st["registered"], "absent": st["absent"], "appeared": app,
        "passed": st["passed"], "comp": st["comp"], "fail": st["fail"],
        "pass_pct": pct(st["passed"], app),
        "pass_incl_comp_pct": pct(st["passed"] + st["comp"], app),
        "comp_rate": pct(st["comp"], app), "fail_rate": pct(st["fail"], app),
        "not_cleared_rate": pct(st["comp"] + st["fail"], app),
        "entries": entries, "nxw": nxw,
        "pi": round(nxw / (entries * 8) * 100, 2) if entries else 0.0,
        "grades": dict(st["grades"]), "bands": dict(st["bands"]),
        "n90": st["bands"]["90+"], "p90": pct(st["bands"]["90+"], app),
        "n95": st["n95"], "p95": pct(st["n95"], app),
        "n60": sum(st["bands"][b] for b in ("60-74.9", "75-89.9", "90+")),
        "avg_pct": round(st["pct_sum"] / st["pct_count"], 2) if st["pct_count"] else 0.0,
    }


def block_figures(blk):
    return {k: figures((blk or {}).get(k)) for k in GENDERS}


# ---------------------------------------------------------------------------
# Subject blocks — additive (reuses the single-year subject aggregation)
# ---------------------------------------------------------------------------

def empty_subject_stats():
    return {"registered": 0, "absent": 0, "appeared": 0, "passed": 0, "fail": 0,
            "grades": {g: 0 for g in GRADES}, "nxw": 0.0, "entries": 0,
            "marks_sum": 0, "max_marks": 0, "n90": 0}


def _subject_stats(t):
    return {"registered": t["registered"], "absent": t["absent"], "appeared": t["appeared"],
            "passed": t["passed"], "fail": t.get("fail", 0),
            "grades": {g: t["grades"].get(g, 0) for g in GRADES},
            "nxw": round(float(t["nxw"]), 6), "entries": t.get("pi_count", 0),
            "marks_sum": t["total_marks_sum"], "max_marks": t["max_marks"],
            "n90": t["buckets"].get("90-100", 0)}


def subject_name(code, raw_name):
    return raw_name if raw_name and raw_name != "UNKNOWN" else f"Subject {code}"


def subject_blocks(calc, class_level):
    out = {}
    for code, data in aggregate_subject_wise(calc, class_level).items():
        gb = data["gender_breakdown"]
        out[code] = {"code": code, "subject": subject_name(code, data.get("subject_name")),
                     "B": _subject_stats(gb["M"]), "G": _subject_stats(gb["F"]), "T": _subject_stats(gb["Total"])}
    return out


def merge_subject_stats(a, b):
    out = empty_subject_stats()
    for src in (a, b):
        if not src:
            continue
        for k in ("registered", "absent", "appeared", "passed", "fail", "entries", "marks_sum", "n90"):
            out[k] += src.get(k, 0) or 0
        out["nxw"] += float(src.get("nxw", 0.0) or 0.0)
        out["max_marks"] = max(out["max_marks"], src.get("max_marks", 0) or 0)
        for g in GRADES:
            out["grades"][g] += (src.get("grades") or {}).get(g, 0)
    return out


def subject_figures(st):
    st = st or empty_subject_stats()
    app, ent = st["appeared"], st["entries"]
    return {
        "registered": st["registered"], "absent": st["absent"], "appeared": app,
        "passed": st["passed"], "fail": st["fail"], "pass_pct": pct(st["passed"], app),
        "fail_rate": pct(st["fail"], app), "grades": dict(st["grades"]),
        "entries": ent, "nxw": round(st["nxw"], 2),
        "pi": round(st["nxw"] / (ent * 8) * 100, 2) if ent else 0.0,
        "avg_marks": round(st["marks_sum"] / app, 2) if app else 0.0,
        "max_marks": st["max_marks"], "a1": st["grades"]["A1"], "n90": st["n90"],
        "p90": pct(st["n90"], app),
    }


# ---------------------------------------------------------------------------
# Honours list (the only named data a Regional Office profile may contain)
# ---------------------------------------------------------------------------

HONOUR_FIELDS = {"name", "roll_no", "gender", "stream", "total", "pct", "marks"}


def _person(s, class_level):
    out = {"name": str(s.get("name") or "").strip(), "roll_no": str(s.get("roll_no") or "").strip(),
           "gender": gender_key(s) or ""}
    if class_level == "CLASS_XII":
        out["stream"] = stream_of(s)
    return out


def honours(calc, class_level):
    """
    Students who qualify for a named list in the regional reports:
      ninety      passed, main-5 percentage ≥ 90 (the "toppers (≥90% only)" list)
      all_a1      A1 grade in all subjects (same rule as the All-A1 page)
      subject_top highest marks in each subject (all students sharing the top mark)
    """
    ninety = []
    for s in calc:
        p = float(s.get("percentage", 0.0) or 0.0)
        if result_status(s) == "PASS" and p >= 90:
            ninety.append(dict(_person(s, class_level), total=int(s.get("total_marks", 0) or 0), pct=round(p, 2)))
    ninety.sort(key=lambda x: (-x["total"], x["name"]))

    by_roll = {str(s.get("roll_no")): s for s in calc}
    all_a1 = []
    for a in get_all_a1_students(calc, class_level):
        s = by_roll.get(str(a.get("roll_no")), {})
        all_a1.append(dict(_person(s or a, class_level), total=int(a.get("total_marks", 0) or 0),
                           pct=round(float(a.get("percentage", 0.0) or 0.0), 2)))

    subject_top = {}
    for t in get_subject_toppers(calc, class_level):
        if t["marks"] <= 0:
            continue
        s = by_roll.get(str(t.get("roll_no")), {"name": t.get("student_name"), "roll_no": t.get("roll_no")})
        entry = subject_top.setdefault(t["subject_code"], {"marks": t["marks"], "students": []})
        entry["students"].append(_person(s, class_level))
    return {"ninety": ninety, "all_a1": all_a1, "subject_top": subject_top}


def competition_rank(rows, key):
    """Standard competition ranking (1, 2, 2, 4) on rows already sorted by key descending."""
    prev, rank = object(), 0
    for i, r in enumerate(rows, start=1):
        if r[key] != prev:
            rank, prev = i, r[key]
        r["position"] = rank
    return rows
