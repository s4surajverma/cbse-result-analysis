"""
Institutional (KV-level) profile for Regional Office analysis.

Runs on the RO user's device. A parsed gazette for one KV is reduced to
additive aggregate counts (core/result_figures.py) plus a
small HONOURS LIST — the only named data a profile may hold:

  * students who passed with a main-5 percentage of 90% or more,
  * students with an A1 grade in all subjects,
  * the top scorer(s) of each subject,

each with name, roll number, gender (and stream for Class XII) and marks.
These are exactly the names printed in the toppers / all-A1 /
subject-topper lists of the regional reports. No other student record, mark or identifier is
kept; ``assert_aggregate_only`` enforces that before a profile leaves this
module.
"""
import copy

from core import result_figures as RF
from core.aggregation import (
    get_90plus_best5_students,
    get_a1_main_students,
    get_all_a1_students,
    get_overall_toppers,
)
from core.calculation import calculate_batch_pi
from core.historical import count_high_achievers_best5, failure_concentration

PROFILE_VERSION = 2
GRADE_KEYS = RF.GRADES
BUCKET_KEYS = ["90-100", "75-89.9", "60-74.9", "45-59.9", "33-44.9", "< 33"]

_FORBIDDEN_KEYS = {"name", "roll_no", "student_name", "students", "min_marks_student", "admission_no",
                   "pi_subjects", "marks", "subjects_list", "toppers"}
_HONOURS_STRUCT_KEYS = {"ninety", "all_a1", "subject_top", "students", "marks"}


class PrivacyViolation(Exception):
    pass


def _pct(n, d):
    return round(n * 100.0 / d, 2) if d else 0.0


def _legacy_subjects(sblocks):
    """Per-subject totals in the shape used by core/regional.py."""
    out = {}
    for code, s in sblocks.items():
        t = s["T"]
        f = RF.subject_figures(t)
        out[code] = {
            "code": code, "subject": s["subject"],
            "registered": t["registered"], "absent": t["absent"], "appeared": t["appeared"],
            "passed": t["passed"], "fail": t["fail"], "nxw": t["nxw"], "pi_count": t["entries"],
            "marks_sum": t["marks_sum"], "max_marks": t["max_marks"], "grades": dict(t["grades"]),
            "n90": t["n90"], "pi": f["pi"], "pass_pct": f["pass_pct"], "fail_rate": f["fail_rate"],
            "avg_marks": f["avg_marks"],
        }
    return out


def build_profile(students, class_level, meta=None):
    meta = meta or {}
    calc = calculate_batch_pi(copy.deepcopy(students), class_level, "main_5")
    overall = RF.result_block(calc)
    fig = RF.figures(overall["T"])
    sblocks = RF.subject_blocks(calc, class_level)
    streams = RF.stream_blocks(calc) if class_level == "CLASS_XII" else {}

    toppers = get_overall_toppers(calc, limit=10)
    main5 = toppers.get("main_5", [])
    pis = [float(x.get("pi_value", 0) or 0) for x in calc if float(x.get("pi_value", 0) or 0) > 0]
    ufm = sum(1 for x in calc if str(x.get("result_status", "")).upper() == "UFM")
    T = overall["T"]

    totals = dict(fig)
    totals.pop("grades")
    totals.pop("bands")
    totals.update({
        "er": fig["fail"], "ufm": ufm, "clear_pass_pct": fig["pass_pct"],
        "er_rate": fig["fail_rate"],
        "pct_sum": round(T["pct_sum"], 6), "pct_count": T["pct_count"],
        "pi_pos_sum": round(T["pi_pos_sum"], 6), "pi_pos_count": T["pi_pos_count"],
        "n90_best5": len(get_90plus_best5_students(calc, class_level)),
        "n95_best5": count_high_achievers_best5(calc, 475),
        "all_a1": len(get_all_a1_students(calc, class_level)),
        "a1_main": len(get_a1_main_students(calc, class_level)),
        "top_pct_main5": round(main5[0]["percentage"], 2) if main5 else 0.0,
        "top10_avg_main5": round(sum(t["percentage"] for t in main5[:10]) / len(main5[:10]), 2) if main5 else 0.0,
        "highest_pi": round(max(pis), 2) if pis else 0.0, "lowest_pi": round(min(pis), 2) if pis else 0.0,
    })

    gender = {}
    for cat, key in (("M", "B"), ("F", "G")):
        f = RF.figures(overall[key])
        if f["registered"]:
            gender[cat] = {"registered": f["registered"], "absent": f["absent"], "appeared": f["appeared"],
                           "passed": f["passed"], "comp": f["comp"], "fail": f["fail"],
                           "pass_pct": f["pass_pct"], "pi": f["pi"]}

    profile = {
        "profile_version": PROFILE_VERSION, "class_level": class_level,
        "exam_year": str(meta.get("exam_year") or ""), "format_version": meta.get("format_version") or "",
        "totals": totals,
        "grades": dict(T["grades"]),
        "bands": dict(T["bands"]),
        "gender": gender,
        "overall": overall,                         # B/G/T result block
        "streams": streams,                         # {stream: B/G/T block} — Class XII
        "subject_blocks": sblocks,                  # {code: {code, subject, B, G, T}}
        "subjects": _legacy_subjects(sblocks),
        "failure_concentration": failure_concentration(calc),
        "honours": RF.honours(calc, class_level),
    }
    assert_aggregate_only(profile, students)
    return profile


def _walk(obj, path=""):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield path + "/" + str(k), k, v
            yield from _walk(v, path + "/" + str(k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield path + f"[{i}]", None, v
            yield from _walk(v, path + f"[{i}]")


def _check_honours(h):
    if not isinstance(h, dict) or set(h) - {"ninety", "all_a1", "subject_top"}:
        raise PrivacyViolation("Unexpected structure in the honours list")
    people = list(h.get("ninety", [])) + list(h.get("all_a1", []))
    for entry in (h.get("subject_top") or {}).values():
        if set(entry) - {"marks", "students"}:
            raise PrivacyViolation("Unexpected field in a subject-topper entry")
        people += list(entry.get("students", []))
    for p in people:
        if not isinstance(p, dict) or set(p) - RF.HONOUR_FIELDS:
            raise PrivacyViolation("Only name, roll number, gender, stream and marks may be listed for an honours student")
    for p in h.get("ninety", []):
        if float(p.get("pct", 0)) < 90:
            raise PrivacyViolation("A student below 90% was placed on the ≥90% list")


def assert_aggregate_only(profile, students=()):
    """
    Raise PrivacyViolation if student-identifying data appears anywhere except
    the honours list, or if the honours list holds anything beyond its fields.
    """
    names = {str(s.get("name", "")).strip().upper() for s in students if s.get("name")}
    rolls = {str(s.get("roll_no", "")).strip() for s in students if s.get("roll_no")}
    rest = {k: v for k, v in profile.items() if k != "honours"}
    for path, key, value in _walk(rest):
        if key in _FORBIDDEN_KEYS:
            raise PrivacyViolation(f"Student-level field '{key}' found at {path}")
        if isinstance(value, str):
            v = value.strip()
            if v and (v.upper() in names or v in rolls):
                raise PrivacyViolation(f"Student identifier found at {path}")
        if isinstance(value, list) and len(value) > 50 and all(isinstance(x, dict) for x in value):
            raise PrivacyViolation(f"Record-level list found at {path}")
    if "honours" in profile:
        _check_honours(profile["honours"])
    return True
