"""
Local analysis engine.

This module runs INSIDE THE USER'S BROWSER (Pyodide, in a Web Worker). It
contains the page and API logic that used to live in ``main.py`` route
handlers, ported unchanged except that it reads from a local *workspace*
(the user's own data held in the browser's IndexedDB) instead of the
server's in-memory session store.

No function in this module performs network I/O. The browser passes the
workspace in, and receives HTML, JSON, or file bytes back.

Workspace shape (identical to the former ``user_data[session_id]``):
    {
      "CLASS_X": [parsed student records], "CLASS_XII": [...],
      "meta": {school_name, exam_year, school_code, format_version},
      "students": {roll_no: {...student master...}},
      "teachers": {teacher_id: {...}}, "mappings": [...], "teacher_seq_id": int,
    }
"""
import base64
import copy
import io
import json
import os
import re
import tempfile

import jinja2

from core.aggregation import (
    aggregate_kv_data,
    aggregate_section_by_shift,
    aggregate_section_data,
    aggregate_shift_data,
    aggregate_stream_wise,
    aggregate_subject_by_shift_section,
    aggregate_subject_wise,
    get_90plus_best5_students,
    get_90plus_main_students,
    get_a1_best5_students,
    get_a1_main_students,
    get_all_a1_students,
    get_failure_analysis,
    get_overall_toppers,
    get_subject_failures,
    get_subject_toppers,
)
from core.calculation import calculate_batch_pi
from core.gazette import decode_bytes, detect_class_from_text, inspect_gazette, looks_binary
from core.subject_master import get_subject_name
from core.teacher_aggregation import aggregate_teacher_data, shared_classes, teachers_by_class

CLASSES = ("CLASS_X", "CLASS_XII")


class NotFound(Exception):
    pass


# ---------------------------------------------------------------------------
# Template environment (same configuration as the original server)
# ---------------------------------------------------------------------------

def format_number(value):
    if value is None or value == "":
        return ""
    try:
        f_val = float(value)
        if f_val == int(f_val):
            return str(int(f_val))
        return f"{f_val:.2f}"
    except (ValueError, TypeError):
        return value


_ENV = None


def get_env(templates_dir=None):
    global _ENV
    if _ENV is None or templates_dir:
        if templates_dir is None:
            templates_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "templates")
        env = jinja2.Environment(
            loader=jinja2.FileSystemLoader(templates_dir),
            autoescape=jinja2.select_autoescape(),
        )
        env.filters["format_number"] = format_number
        env.filters["tojson"] = lambda v: json.dumps(v, default=str)
        env.filters["attr_or_none"] = lambda obj, key: obj.get(key) if isinstance(obj, dict) else None
        env.globals["get_subject_name"] = get_subject_name
        from core import charts
        env.globals["line_chart"] = charts.line_chart
        env.globals["hbar"] = charts.hbar
        env.globals["scatter"] = charts.scatter
        env.globals["deviation_columns"] = charts.deviation_columns
        _ENV = env
    return _ENV


def render_blocks(template_name, context):
    """Render the page blocks of a child template (no base layout)."""
    tpl = get_env().get_template(template_name)
    out = {}
    for block in ("title", "content", "extra_scripts", "extra_head"):
        fn = tpl.blocks.get(block)
        if fn is None:
            out[block] = ""
            continue
        ctx = tpl.new_context(dict(context))
        out[block] = "".join(fn(ctx))
    return out


def render_fragment(template_name, context):
    """Render a standalone (non-page) template such as templates/local/*.html."""
    return get_env().get_template(template_name).render(**context)


# ---------------------------------------------------------------------------
# Workspace helpers
# ---------------------------------------------------------------------------

def normalize_workspace(ws):
    """Repair types lost in JSON / IndexedDB storage (teacher ids are ints)."""
    ws = ws or {}
    teachers = ws.get("teachers")
    if isinstance(teachers, dict):
        fixed = {}
        for k, v in teachers.items():
            try:
                kk = int(k)
            except (TypeError, ValueError):
                kk = k
            if isinstance(v, dict) and "id" in v:
                try:
                    v["id"] = int(v["id"])
                except (TypeError, ValueError):
                    pass
            fixed[kk] = v
        ws["teachers"] = fixed
    for m in ws.get("mappings", []) or []:
        try:
            m["teacher_id"] = int(m.get("teacher_id"))
        except (TypeError, ValueError):
            pass
        if m.get("shift") is not None:
            try:
                m["shift"] = int(m["shift"])
            except (TypeError, ValueError):
                pass
    return ws


def _get_calculated(ws, class_level, calc_mode="main_5"):
    raw_data = ws.get(class_level)
    if not raw_data:
        return None
    data = copy.deepcopy(raw_data)
    session_students = ws.get("students", {})
    if session_students:
        for s in data:
            roll = s.get("roll_no")
            if roll in session_students:
                m = session_students[roll]
                if m.get("section"): s["section"] = m.get("section")
                if m.get("shift"): s["shift"] = m.get("shift")
                if m.get("stream"): s["stream"] = m.get("stream")
                if m.get("gender"): s["gender"] = m.get("gender")
                if m.get("name"): s["name"] = m.get("name")
    return calculate_batch_pi(data, class_level, calc_mode)


def _get_meta(ws):
    return ws.get("meta", {}) or {}


def _get_extra_subjects(ws, class_level):
    raw_data = ws.get(class_level)
    if not raw_data:
        return []
    extra = set()
    for s in raw_data:
        subjects_list = s.get("subjects", [])
        main_count = 0
        for sub in subjects_list:
            code_str = str(sub.get("subject_code", "")).strip().zfill(3)
            try:
                code_int = int(code_str)
            except Exception:
                code_int = 0
            is_main = True
            if class_level == "CLASS_X":
                if code_int >= 400: is_main = False
            else:
                if code_str == "048" or code_int >= 500: is_main = False
            if main_count >= 5:
                is_main = False
            if is_main:
                main_count += 1
            else:
                extra.add((code_str, get_subject_name(class_level, code_str) or code_str))
    return sorted(list(extra), key=lambda x: x[0])


def _class_label(class_level):
    return "Class X" if class_level == "CLASS_X" else "Class XII"


# ---------------------------------------------------------------------------
# Page contexts (one per former HTML route)
# ---------------------------------------------------------------------------

def _ctx_dashboard(ws, q):
    has_x = "CLASS_X" in ws
    has_xii = "CLASS_XII" in ws
    cnt = len(ws.get("CLASS_X", [])) + len(ws.get("CLASS_XII", []))
    meta = _get_meta(ws)
    return "index.html", {
        "school": None, "has_x": has_x, "has_xii": has_xii, "student_count": cnt,
        "meta": meta, "school_name": meta.get("school_name", ""),
        "exam_year": meta.get("exam_year", ""),
        "format_version": meta.get("format_version", "2025"),
        "workspace_data": ws,
    }


def _ctx_upload(ws, q):
    return "upload.html", {"has_x": "CLASS_X" in ws, "has_xii": "CLASS_XII" in ws}


def _ctx_export(ws, q):
    from core.report_settings import SHEET_GROUPS, clean_settings
    return "export.html", {"sheet_groups": [(key, name) for key, name, _ in SHEET_GROUPS], "school": None, "has_x": "CLASS_X" in ws, "has_xii": "CLASS_XII" in ws,
                           "print_settings": clean_settings(ws.get("report_settings"))}


def _ctx_analysis(ws, q, class_level):
    calc_mode = q.get("mode", "main_5")
    calculated = _get_calculated(ws, class_level, calc_mode)
    extra_subs = _get_extra_subjects(ws, class_level)
    if not calculated:
        return "analysis.html", {"class_level": class_level, "no_data": True,
                                 "class_label": _class_label(class_level)}
    meta = _get_meta(ws)
    actual_school_name = meta.get("school_name", "Unknown KV")
    kv_agg = aggregate_kv_data(calculated, actual_school_name)
    section_agg = aggregate_section_data(calculated)
    toppers_dict = get_overall_toppers(calculated, limit=10)
    stream_agg = aggregate_stream_wise(calculated) if class_level == "CLASS_XII" else {}
    return "analysis.html", {
        "class_level": class_level, "class_label": _class_label(class_level), "no_data": False,
        "summary": kv_agg["school_summary"], "grade_dist": kv_agg["grade_distribution"],
        "gender": kv_agg["gender_breakdown"], "calc_mode": calc_mode, "extra_subs": extra_subs,
        "sections": section_agg, "toppers_main5": toppers_dict.get("main_5", []),
        "toppers_best5": toppers_dict.get("best_5", []), "total_students": len(calculated),
        "streams": stream_agg, "school_name": actual_school_name,
        "exam_year": meta.get("exam_year", ""), "format_version": meta.get("format_version", "2025"),
    }


def _ctx_subjects(ws, q, cl):
    calculated = _get_calculated(ws, cl)
    return "subjects.html", {
        "class_level": cl, "class_label": _class_label(cl),
        "subjects": aggregate_subject_wise(calculated, cl) if calculated else {},
        "no_data": not calculated, "format_version": _get_meta(ws).get("format_version", "2025"),
    }


def _ctx_shifts(ws, q, cl):
    calculated = _get_calculated(ws, cl)
    return "shifts.html", {
        "class_level": cl, "class_label": _class_label(cl),
        "shifts": aggregate_shift_data(calculated) if calculated else {},
        "no_data": not calculated, "format_version": _get_meta(ws).get("format_version", "2025"),
    }


def _ctx_sections(ws, q, cl):
    calculated = _get_calculated(ws, cl)
    meta = _get_meta(ws)
    return "sections.html", {
        "class_level": cl, "class_label": _class_label(cl),
        "section_by_shift": aggregate_section_by_shift(calculated) if calculated else {},
        "subject_shift_agg": aggregate_subject_by_shift_section(calculated, cl) if calculated else {},
        "no_data": not calculated, "format_version": meta.get("format_version", "2025"),
        "exam_year": meta.get("exam_year", ""),
    }


def _ctx_streams(ws, q, cl):
    calculated = _get_calculated(ws, cl)
    return "streams.html", {
        "class_level": cl, "class_label": _class_label(cl),
        "streams": aggregate_stream_wise(calculated) if calculated else {},
        "no_data": not calculated, "format_version": _get_meta(ws).get("format_version", "2025"),
    }


def _ctx_failures(ws, q, cl):
    calculated = _get_calculated(ws, cl)
    return "failures.html", {
        "class_level": cl, "class_label": _class_label(cl),
        "failures": get_failure_analysis(calculated, cl) if calculated else [],
        "subject_failures": get_subject_failures(calculated, cl) if calculated else {},
        "no_data": not calculated,
    }


def _ctx_subject_toppers(ws, q, cl):
    calculated = _get_calculated(ws, cl)
    return "subject_toppers.html", {
        "class_level": cl, "class_label": _class_label(cl),
        "toppers": get_subject_toppers(calculated, cl) if calculated else [],
        "no_data": not calculated,
    }


def _ctx_ninety(ws, q, cl):
    calculated = _get_calculated(ws, cl)
    return "ninety_plus.html", {
        "class_level": cl, "class_label": _class_label(cl),
        "main_90": get_90plus_main_students(calculated, cl) if calculated else [],
        "best5_90": get_90plus_best5_students(calculated, cl) if calculated else [],
        "no_data": not calculated,
    }


def _ctx_a1(ws, q, cl):
    calculated = _get_calculated(ws, cl)
    return "a1_students.html", {
        "class_level": cl, "class_label": _class_label(cl),
        "all_a1": get_all_a1_students(calculated, cl) if calculated else [],
        "main_a1": get_a1_main_students(calculated, cl) if calculated else [],
        "best5_a1": get_a1_best5_students(calculated, cl) if calculated else [],
        "no_data": not calculated,
    }


def _ctx_students(ws, q, cl):
    calc_mode = q.get("mode", "main_5")
    calculated = _get_calculated(ws, cl, calc_mode)
    return "student_list.html", {
        "class_level": cl, "class_label": _class_label(cl), "students": calculated or [],
        "calc_mode": calc_mode, "extra_subs": _get_extra_subjects(ws, cl),
        "no_data": not calculated, "format_version": _get_meta(ws).get("format_version", "2025"),
    }


def _ctx_teachers(ws, q, cl):
    calculated = _get_calculated(ws, cl)
    teacher_agg = {}
    if calculated:
        teacher_agg = aggregate_teacher_data(calculated, cl, ws.get("mappings", []), ws.get("teachers", {}))
    return "teacher_analysis.html", {
        "class_level": cl, "class_label": _class_label(cl), "teacher_data": teacher_agg,
        "shared_classes": shared_classes(ws.get("mappings", []), ws.get("teachers", {}) or {}, cl),
        "no_data": not calculated, "format_version": _get_meta(ws).get("format_version", "2025"),
    }


def _ctx_advanced(ws, q):
    session_students = ws.get("students", {}) or {}
    session_teachers = ws.get("teachers", {}) or {}
    session_mappings = ws.get("mappings", []) or []
    students_list = sorted(list(session_students.values()),
                           key=lambda x: (x.get("class_level", ""), x.get("roll_no", "")))
    mappings_list = []
    for m in session_mappings:
        t_id = m.get("teacher_id")
        t_name = session_teachers.get(t_id, {}).get("name", f"ID:{t_id}")
        mappings_list.append({
            "class_level": m.get("class_level"), "section": m.get("section"), "shift": m.get("shift"),
            "subject_code": m.get("subject_code"), "teacher_id": t_id, "teacher_name": t_name,
        })
    mappings_list.sort(key=lambda x: (x["class_level"] or "", x["section"] or "", x["shift"] or 0,
                                      x["subject_code"] or ""))
    return "advanced_analysis.html", {
        "student_count": len(session_students),
        "student_x_count": sum(1 for s in session_students.values() if s.get("class_level") == "CLASS_X"),
        "student_xii_count": sum(1 for s in session_students.values() if s.get("class_level") == "CLASS_XII"),
        "teacher_count": len(session_teachers), "mapping_count": len(session_mappings),
        "students_list": students_list, "mappings_list": mappings_list,
    }


_CLASS_ROUTES = {
    "": _ctx_analysis, "/subjects": _ctx_subjects, "/shifts": _ctx_shifts,
    "/sections": _ctx_sections, "/streams": _ctx_streams, "/failures": _ctx_failures,
    "/toppers/subjects": _ctx_subject_toppers, "/toppers/ninety": _ctx_ninety,
    "/toppers/a1": _ctx_a1, "/students": _ctx_students, "/teachers": _ctx_teachers,
}
_SIMPLE_ROUTES = {"/": _ctx_dashboard, "/upload": _ctx_upload, "/export": _ctx_export,
                  "/advanced-analysis": _ctx_advanced}
_CLASS_RE = re.compile(r"^/analysis/(CLASS_X|CLASS_XII)(/.*)?$")


def page_context(path, query, ws):
    path = (path.rstrip("/") or "/")
    if path in _SIMPLE_ROUTES:
        return _SIMPLE_ROUTES[path](ws, query)
    m = _CLASS_RE.match(path)
    if m:
        fn = _CLASS_ROUTES.get(m.group(2) or "")
        if fn:
            return fn(ws, query, m.group(1))
    raise NotFound(path)


def render_page(path, query, ws):
    ws = normalize_workspace(ws)
    template, ctx = page_context(path, query or {}, ws)
    return render_blocks(template, ctx)


# ---------------------------------------------------------------------------
# JSON APIs (formerly served by the server from the session store)
# ---------------------------------------------------------------------------

def _gender_label(student):
    return "Boys" if str(student.get("gender", "")).upper() in ("M", "BOY", "MALE") else "Girls"


def api_subject_students(ws, class_level, subject_code, kind):
    calculated = _get_calculated(ws, class_level)
    if not calculated:
        return 404, {"error": "No data available"}
    results = []
    for student in calculated:
        for sub in student.get("subjects", []):
            if str(sub.get("subject_code")) != subject_code:
                continue
            grade = str(sub.get("grade", "")).strip().upper()
            marks_str = str(sub.get("marks", "0")).strip()
            sub_marks = int(marks_str) if marks_str.isdigit() else 0
            status_u = str(student.get("result_status", "")).strip().upper()
            if kind == "students":
                if grade in ("AB", "ABSENT", "ABST") or status_u in ("ABSENT", "AB", "ABST"):
                    sub_status = "ABSENT"
                elif grade == "E" or (marks_str.isdigit() and sub_marks < 33):
                    sub_status = "FAIL"
                elif grade in ("COMP",) or "COMP" in grade:
                    sub_status = "COMP"
                else:
                    sub_status = "PASS"
                results.append({
                    "roll_no": student.get("roll_no"), "name": student.get("name"),
                    "category": _gender_label(student), "marks": sub.get("marks", ""),
                    "grade": sub.get("grade", ""), "status": sub_status,
                    "section": student.get("section") or "A",
                })
            elif kind == "failed":
                if (grade == "E") or (marks_str.isdigit() and sub_marks < 33):
                    results.append({
                        "roll_no": student.get("roll_no"), "name": student.get("name"),
                        "category": _gender_label(student), "marks": sub.get("marks", ""),
                        "grade": sub.get("grade", ""), "section": student.get("section") or "A",
                        "overall_status": student.get("result_status", ""),
                    })
            elif kind == "absent":
                if grade in ("AB", "ABSENT", "ABST") or status_u in ("ABSENT", "AB", "ABST"):
                    results.append({
                        "roll_no": student.get("roll_no"), "name": student.get("name"),
                        "category": _gender_label(student), "section": student.get("section") or "A",
                        "overall_status": student.get("result_status", ""),
                    })
            break
    return 200, results


def api_analysis_summary(ws, class_level):
    calculated = _get_calculated(ws, class_level)
    if not calculated:
        return 404, {"error": "No data"}
    kv_agg = aggregate_kv_data(calculated, "Unknown KV")
    toppers_dict = get_overall_toppers(calculated, limit=10)
    return 200, {
        "summary": kv_agg["school_summary"], "grade_distribution": kv_agg["grade_distribution"],
        "gender_breakdown": kv_agg["gender_breakdown"], "sections": aggregate_section_data(calculated),
        "toppers_main5": toppers_dict.get("main_5", []), "toppers_best5": toppers_dict.get("best_5", []),
    }


def _teaches(mapping, key, teacher_id):
    return any(str(t) == str(teacher_id) for t in mapping.get(key, ()))


def api_teacher_subject(ws, class_level, teacher_id, subject_code, filter_type):
    calculated = _get_calculated(ws, class_level)
    if not calculated:
        return 200, []
    mapping = teachers_by_class(ws.get("mappings"), class_level)
    results = []
    for student in calculated:
        section = str(student.get("section", "A")).strip().upper()
        try:
            shift = int(student.get("shift") or 1)
        except (ValueError, TypeError):
            shift = 1
        if not _teaches(mapping, (section, shift, subject_code), teacher_id):
            continue
        for sub in student.get("subjects", []):
            if str(sub.get("subject_code")) == subject_code:
                grade = str(sub.get("grade", "")).strip().upper()
                marks_str = str(sub.get("marks", "0")).strip()
                sub_marks = int(marks_str) if marks_str.isdigit() else 0
                result_status = str(student.get("result_status", "")).strip().upper()
                is_absent = grade in ("AB", "ABSENT", "ABST") or result_status in ("ABSENT", "AB", "ABST")
                is_fail = (grade == "E") or (marks_str.isdigit() and sub_marks < 33)
                if filter_type == "failed" and not is_fail:
                    break
                elif filter_type == "absent" and not is_absent:
                    break
                results.append({
                    "roll_no": student.get("roll_no"), "name": student.get("name"),
                    "category": _gender_label(student), "section": student.get("section") or "A",
                    "marks": sub.get("marks", ""), "grade": sub.get("grade", ""),
                    "overall_status": student.get("result_status", ""),
                    "subject_code": f"{get_subject_name(class_level, subject_code)} ({subject_code})",
                })
                break
    return 200, results


def api_teacher_section(ws, class_level, teacher_id, section, filter_type):
    calculated = _get_calculated(ws, class_level)
    if not calculated:
        return 200, []
    mapping = teachers_by_class(ws.get("mappings"), class_level)
    results = []
    for student in calculated:
        stu_section = str(student.get("section", "A")).strip().upper()
        if stu_section != section.upper():
            continue
        try:
            shift = int(student.get("shift") or 1)
        except (ValueError, TypeError):
            shift = 1
        for sub in student.get("subjects", []):
            subject_code = str(sub.get("subject_code"))
            if not _teaches(mapping, (stu_section, shift, subject_code), teacher_id):
                continue
            grade = str(sub.get("grade", "")).strip().upper()
            marks_str = str(sub.get("marks", "0")).strip()
            sub_marks = int(marks_str) if marks_str.isdigit() else 0
            result_status = str(student.get("result_status", "")).strip().upper()
            is_absent = grade in ("AB", "ABSENT", "ABST") or result_status in ("ABSENT", "AB", "ABST")
            is_fail = (grade == "E") or (marks_str.isdigit() and sub_marks < 33)
            if filter_type == "failed" and not is_fail:
                continue
            elif filter_type == "absent" and not is_absent:
                continue
            results.append({
                "roll_no": student.get("roll_no"), "name": student.get("name"),
                "category": _gender_label(student), "section": student.get("section") or "A",
                "marks": sub.get("marks", ""), "grade": sub.get("grade", ""),
                "overall_status": student.get("result_status", ""),
                "subject_code": f"{get_subject_name(class_level, subject_code) or subject_code} ({subject_code})",
            })
    return 200, results


# ---------------------------------------------------------------------------
# Mutating operations (return the updated workspace for local persistence)
# ---------------------------------------------------------------------------

def upload_result(ws, raw_bytes, class_level=None, filename="", confirmed=False):
    """
    Local replacement for POST /api/upload/result. Returns (status, body, new_ws|None).

    The file gets the same checks as the Results Library (core/gazette.py). A file with
    several schools is refused; if the file looks incomplete, status 409 with the warnings
    is returned and nothing is stored until the user confirms (confirmed=True).
    """
    text = decode_bytes(raw_bytes)
    if looks_binary(text):
        return 400, {"error": "This does not appear to be a plain-text CBSE gazette file."}, None
    detected_class_level = detect_class_from_text(text)
    effective_class_level = class_level or detected_class_level
    if effective_class_level not in CLASSES:
        return 400, {"error": "Invalid class level. Provide class_level or upload a detectable CBSE result text file.",
                     "detected_class_level": detected_class_level}, None
    found = inspect_gazette(text)
    students = found["students"]
    if not students:
        return 400, {"error": "No students parsed from the file."}, None
    schools = [s for s in found["schools"] if s["school_code"]]
    if len(schools) > 1:
        names = ", ".join(f"{s['school_name'] or 'Unknown'} ({s['school_code']})" for s in schools[:3])
        more = f" and {len(schools) - 3} more" if len(schools) > 3 else ""
        return 400, {"error": f"This file contains results of {len(schools)} schools: {names}{more}. "
                              f"Single-year analysis works on one school at a time. Please upload the file of your own school."}, None
    metadata = {"exam_year": found["exam_year"], "school_code": schools[0]["school_code"] if schools else None,
                "school_name": schools[0]["school_name"] if schools else None,
                "format_version": found["format_version"]}

    ws = copy.deepcopy(ws or {})
    existing_meta = ws.get("meta", {}) or {}
    existing_school_code = existing_meta.get("school_code")
    new_school_code = metadata.get("school_code")
    existing_exam_year = existing_meta.get("exam_year")
    new_exam_year = metadata.get("exam_year")
    has_class_data = "CLASS_X" in ws or "CLASS_XII" in ws
    if has_class_data:
        if existing_school_code and new_school_code and str(existing_school_code).strip() != str(new_school_code).strip():
            existing_school_name = existing_meta.get("school_name", "Unknown KV")
            new_school_name = metadata.get("school_name", "Unknown KV")
            return 400, {"error": f"School mismatch! Uploaded file belongs to '{new_school_name}' (Code: {new_school_code}), "
                                  f"but session contains data for '{existing_school_name}' (Code: {existing_school_code}). "
                                  f"Either upload files of the same school or delete existing data first."}, None
        if existing_exam_year and new_exam_year and str(existing_exam_year).strip() != str(new_exam_year).strip():
            return 400, {"error": f"Exam year mismatch! Uploaded file is for year '{new_exam_year}', "
                                  f"but session contains data for year '{existing_exam_year}'. "
                                  f"Either upload files of the same exam year or delete existing data first."}, None

    warnings = [w for w in found["warnings"] if not w.startswith("Examination year")]
    if not found["exam_year"]:
        warnings.append("Examination year was not found in the file header, so the reports will not show it.")
    if warnings and not confirmed:
        return 409, {"needs_confirmation": True, "warnings": warnings, "student_count": len(students),
                     "class_level": effective_class_level,
                     "error": "Please check this file before it is used: " + " ".join(warnings)}, None

    ws[effective_class_level] = students
    ws["meta"] = {
        "school_name": metadata.get("school_name", ""), "exam_year": metadata.get("exam_year", ""),
        "school_code": metadata.get("school_code", ""), "format_version": metadata.get("format_version", "2025"),
    }
    return 200, {"success": True, "message": f"Parsed {len(students)} students for {effective_class_level}.",
                 "metadata": metadata, "class_level": effective_class_level}, ws


def save_report_settings(ws, form):
    """Address line and signatories printed on the Excel reports."""
    from core.report_settings import clean_settings
    ws = copy.deepcopy(ws or {})
    ws["report_settings"] = clean_settings({"address": form.get("address"),
                                            "signatories": [form.get("signatory1"), form.get("signatory2")]
                                            if form.get("signatory1") or form.get("signatory2") else []})
    return 200, {"success": True, "message": "Saved. Used for every report you download from this browser."}, ws


def delete_results(ws, class_level):
    ws = copy.deepcopy(ws or {})
    if class_level in ws:
        del ws[class_level]
        if "CLASS_X" not in ws and "CLASS_XII" not in ws and "meta" in ws:
            del ws["meta"]
    return 200, {"success": True}, ws


def upload_students_master(ws, raw_bytes):
    import openpyxl
    try:
        wb = openpyxl.load_workbook(io.BytesIO(raw_bytes))
    except Exception as e:
        return 400, {"error": f"Cannot read Excel file: {str(e)}"}, None
    ws = copy.deepcopy(ws or {})
    imported = updated = unchanged = 0
    for sheet_name, class_level in {"CLASS X": "CLASS_X", "CLASS XII": "CLASS_XII"}.items():
        if sheet_name not in wb.sheetnames:
            continue
        sh = wb[sheet_name]
        for row_idx in range(5, sh.max_row + 1):
            roll_no = sh.cell(row=row_idx, column=1).value
            if not roll_no:
                continue
            roll_no = str(roll_no).strip()
            name = str(sh.cell(row=row_idx, column=2).value or "").strip()
            gender_raw = str(sh.cell(row=row_idx, column=3).value or "").strip()
            gender = "M" if gender_raw.lower() in ("boy", "m", "male") else "F" if gender_raw.lower() in ("girl", "f", "female") else ""
            section = str(sh.cell(row=row_idx, column=4).value or "").strip().upper()
            if class_level == "CLASS_XII":
                stream = str(sh.cell(row=row_idx, column=5).value or "").strip()
                shift_val = sh.cell(row=row_idx, column=6).value
            else:
                stream = ""
                shift_val = sh.cell(row=row_idx, column=5).value
            try:
                shift = int(shift_val) if shift_val else None
            except (ValueError, TypeError):
                shift = None
            # A roll number already stored is corrected from the new file; a blank cell keeps the stored value.
            students = ws.setdefault("students", {})
            old = students.get(roll_no)
            base = old or {"name": "", "gender": "", "section": "A", "shift": 1, "stream": ""}
            new = {"roll_no": roll_no, "class_level": class_level, "name": name or base.get("name", ""),
                   "gender": gender or base.get("gender", ""), "section": section or base.get("section") or "A",
                   "shift": shift or base.get("shift") or 1, "stream": stream or base.get("stream", "")}
            if old is None:
                imported += 1
            elif new != old:
                updated += 1
            else:
                unchanged += 1
            students[roll_no] = new
    msg = f"Imported {imported} new students."
    if updated or unchanged:
        msg += f" Updated {updated}, {unchanged} unchanged."
    return 200, {"success": True, "message": msg}, ws


def delete_students_master(ws):
    ws = copy.deepcopy(ws or {})
    count = len(ws.get("students", {}) or {})
    if "students" in ws:
        ws["students"] = {}
    return 200, {"success": True, "message": f"Deleted {count} student records."}, ws


STREAMS = ("Science", "Commerce", "Humanities", "Vocational")


def _json_rows(form, key):
    try:
        rows = json.loads(form.get(key) or "[]")
    except (TypeError, ValueError):
        return []
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def _clean_text(value, limit):
    """Text typed on the setup page: one line, no markup characters."""
    return " ".join(re.sub(r"[<>|]", "", str(value if value is not None else "")).split())[:limit].strip()


def edit_students(ws, class_level, rows):
    """
    Sections, shifts and streams typed on the setup page. rows: [{roll_no, section, shift, stream}].
    A blank section keeps what is stored, as in the Excel file; a blank stream means "from the subjects".
    """
    if class_level not in CLASSES:
        return 400, {"error": "Invalid class level"}, None
    ws = copy.deepcopy(ws or {})
    students = ws.setdefault("students", {})
    results = {str(s.get("roll_no")): s for s in ws.get(class_level, []) or []}
    changed = 0
    for row in rows:
        roll = str(row.get("roll_no") or "").strip()
        old = students.get(roll)
        source = old or results.get(roll)
        if old and old.get("class_level") != class_level:
            return 400, {"error": f"Roll number {roll} is stored as a student of {_class_label(old.get('class_level'))}. "
                                  "Correct it in the students file (Advanced Analysis)."}, None
        if not source:
            return 400, {"error": f"Roll number {_clean_text(roll, 20)} is not in the {_class_label(class_level)} result."}, None
        section = _clean_text(row.get("section"), 10).upper() or (old or {}).get("section")
        if not section:
            continue
        try:
            shift = int(row.get("shift") or 1)
        except (TypeError, ValueError):
            shift = 0
        if shift not in (1, 2):
            return 400, {"error": f"Shift of roll number {roll} must be 1 or 2."}, None
        stream = str(row.get("stream") or "").strip() if class_level == "CLASS_XII" else ""
        if stream and stream not in STREAMS and stream != (old or {}).get("stream"):
            return 400, {"error": f"Stream of roll number {roll} must be one of: {', '.join(STREAMS)}."}, None
        new = {"roll_no": roll, "class_level": class_level, "name": source.get("name") or "",
               "gender": source.get("gender") or "", "section": section, "shift": shift, "stream": stream}
        if new != old:
            students[roll] = new
            changed += 1
    missing = sum(1 for r in results if r not in students)
    msg = f"Saved {changed} student{'' if changed == 1 else 's'}."
    if missing:
        msg += f" {missing} still without a section; they are counted in Section A, Shift 1 until you enter one."
    return 200, {"success": True, "message": msg, "changed": changed, "missing": missing}, ws


def _teacher_finder(ws, any_case=False):
    """find(name or employee code, shift) -> teacher id; unknown teachers are added. find.created counts them."""
    ws.setdefault("teachers", {})
    ws.setdefault("teacher_seq_id", 1)
    key = (lambda s: str(s).casefold()) if any_case else str
    known = {key(t["name"]): t["id"] for t in ws["teachers"].values() if t.get("name")}
    known.update({key(t["emp_code"]): t["id"] for t in ws["teachers"].values() if t.get("emp_code")})

    def find(ref, shift):
        teacher_id = known.get(key(ref))
        if not teacher_id:
            # The stored counter can be behind the list in a restored or older workspace
            teacher_id = max([int(ws["teacher_seq_id"] or 1)] + [t + 1 for t in ws["teachers"] if isinstance(t, int)])
            ws["teacher_seq_id"] = teacher_id + 1
            ws["teachers"][teacher_id] = {"id": teacher_id, "emp_code": ref, "name": ref,
                                          "designation": "", "assigned_shift": shift}
            known[key(ref)] = teacher_id
            find.created += 1
        return teacher_id
    find.created = 0
    return find


def _store_mapping(ws, class_level, wanted):
    """
    Replace the teachers of the given cells. wanted: {(section, shift, subject): [teacher ids]}; an empty
    list clears the cell. Cells not named keep what is stored. Returns (changed cells, stored before).
    """
    ws.setdefault("mappings", [])
    stored = teachers_by_class(ws["mappings"], class_level)
    changed = {k: ids for k, ids in wanted.items() if set(stored.get(k, ())) != set(ids)}
    ws["mappings"] = [m for m in ws["mappings"] if m.get("class_level") != class_level or
                      (str(m.get("section") or "A").strip().upper(), m.get("shift") or 1,
                       str(m.get("subject_code") or "")) not in changed]
    ws["mappings"] += [{"class_level": class_level, "section": sec, "shift": shift, "subject_code": code, "teacher_id": t}
                       for (sec, shift, code), ids in changed.items() for t in ids]
    # Teachers who lost their last section through this correction
    before = {t for k in changed for t in stored.get(k, ())}
    for t in before - {m["teacher_id"] for m in ws["mappings"]}:
        ws["teachers"].pop(t, None)
    return changed, stored


def edit_mapping(ws, class_level, cells):
    """Teachers typed on the setup page. cells: [{section, shift, subject_code, teachers: "Name; Name"}]; blank clears."""
    if class_level not in CLASSES:
        return 400, {"error": "Invalid class level"}, None
    ws = normalize_workspace(copy.deepcopy(ws or {}))
    find, wanted = _teacher_finder(ws, any_case=True), {}
    for cell in cells:
        section, code = _clean_text(cell.get("section"), 10).upper(), _clean_text(cell.get("subject_code"), 10)
        try:
            shift = int(cell.get("shift") or 1)
        except (TypeError, ValueError):
            shift = 0
        if not section or not code or shift < 1:
            return 400, {"error": "A teacher must belong to a section, shift and subject."}, None
        names = [_clean_text(n, 80) for n in str(cell.get("teachers") or "").split(";")]
        wanted[(section, shift, code)] = list(dict.fromkeys(find(n, shift) for n in names if n))
    changed, _ = _store_mapping(ws, class_level, wanted)
    n = len(changed)
    return 200, {"success": True, "message": f"Saved {n} change{'' if n == 1 else 's'}.", "changed": n}, ws


def upload_mapping(ws, raw_bytes, class_level):
    import openpyxl
    if class_level not in CLASSES:
        return 400, {"error": "Invalid class level"}, None
    try:
        wb = openpyxl.load_workbook(io.BytesIO(raw_bytes))
    except Exception as e:
        return 400, {"error": f"Cannot read Excel file: {str(e)}"}, None
    sh = wb.active
    ws = normalize_workspace(copy.deepcopy(ws or {}))
    subject_cols = {}
    for col_idx in range(3, sh.max_column + 1):
        header_val = str(sh.cell(row=3, column=col_idx).value or "").strip()
        if not header_val:
            continue
        if "(" in header_val and ")" in header_val:
            code = header_val.split("(")[-1].replace(")", "").strip()
        else:
            code = header_val
        subject_cols[col_idx] = code
    find = _teacher_finder(ws)
    # {(section, shift, subject): [teacher ids]} of THIS file; repeated rows or names
    # separated by ";" mean that the teachers share the section
    in_file = {}
    for row_idx in range(4, sh.max_row + 1):
        section = sh.cell(row=row_idx, column=1).value
        shift_val = sh.cell(row=row_idx, column=2).value
        if not section:
            continue
        section = str(section).strip().upper()
        try:
            shift = int(shift_val) if shift_val else 1
        except (ValueError, TypeError):
            shift = 1
        for col_idx, sub_code in subject_cols.items():
            for teacher_ref in str(sh.cell(row=row_idx, column=col_idx).value or "").split(";"):
                teacher_ref = teacher_ref.strip()
                if not teacher_ref:
                    continue
                teacher_id = find(teacher_ref, shift)
                ids = in_file.setdefault((section, shift, sub_code), [])
                if teacher_id not in ids:
                    ids.append(teacher_id)

    # A filled cell replaces what was stored for that section and subject; blank cells keep it.
    changed, stored = _store_mapping(ws, class_level, in_file)
    imported = sum(len(ids) for k, ids in changed.items() if k not in stored)
    replaced = sum(1 for k in changed if k in stored)
    unchanged = len(in_file) - len(changed)

    msg = f"Imported {imported} mappings."
    if replaced or unchanged:
        msg += f" Replaced {replaced}, {unchanged} unchanged."
    if find.created:
        msg += f" Auto-created {find.created} new teacher(s)."
    shared = sum(1 for ids in in_file.values() if len(ids) > 1)
    if shared:
        msg += f" {shared} section-subject(s) are shared by more than one teacher; the full section is counted for each of them."
    return 200, {"success": True, "message": msg}, ws


def delete_mapping(ws):
    ws = copy.deepcopy(ws or {})
    mc = len(ws.get("mappings", []) or [])
    tc = len(ws.get("teachers", {}) or {})
    ws["mappings"] = []
    ws["teachers"] = {}
    return 200, {"success": True, "message": f"Deleted {mc} mapping(s) and {tc} teacher(s)."}, ws


# ---------------------------------------------------------------------------
# File generation (Excel export and templates) — produced on the device
# ---------------------------------------------------------------------------

def _get_export_data(ws, class_level):
    calc = _get_calculated(ws, class_level, "main_5")
    if not calc:
        return None
    school_name = ""
    extra_subs = _get_extra_subjects(ws, class_level)
    modes = [("main_5", "Main 5 Subjects"), ("best_5", "Best 5 Subjects")]
    for code, name in extra_subs:
        modes.append((f"best_5_excl_{code}", f"Best 5 (Excl {name})"))
    kv_summary_rows = []
    for m_code, m_label in modes:
        c_tmp = _get_calculated(ws, class_level, m_code)
        kv_sum = aggregate_kv_data(c_tmp, school_name)
        c_tmp.sort(key=lambda x: x.get("total_marks", 0), reverse=True)
        current_rank = 1
        previous_marks = -1
        rank_step = 1
        for s in c_tmp:
            marks = s.get("total_marks", 0)
            if marks != previous_marks:
                current_rank = rank_step
                previous_marks = marks
            s["rank_for_mode"] = current_rank
            rank_step += 1
        by_roll = {}
        for s in c_tmp:
            by_roll.setdefault(s["roll_no"], s)
        for base_stu in calc:
            matching = by_roll.get(base_stu["roll_no"])
            if matching:
                base_stu.setdefault("export_modes", {})
                base_stu["export_modes"][m_label] = {"total": matching.get("total_marks", 0),
                                                     "pct": matching.get("percentage", 0),
                                                     "rank": matching.get("rank_for_mode", "")}
        kv_summary_rows.append({"mode_label": m_label, "kv_summary": kv_sum})
    kv_summary = aggregate_kv_data(calc, school_name)
    toppers_summary = get_overall_toppers(calc)
    teacher_data = {}
    if ws.get("mappings"):
        teacher_data = aggregate_teacher_data(calc, class_level, ws.get("mappings", []), ws.get("teachers", {}))
    return {
        "students": calc, "kv_summary": kv_summary, "kv_summary_rows": kv_summary_rows,
        "subject_summary": {class_level: aggregate_subject_wise(calc, class_level)},
        "stream_summary": aggregate_stream_wise(calc) if class_level == "CLASS_XII" else {},
        "toppers_data_main5": toppers_summary.get("main_5", []),
        "toppers_data_best5": toppers_summary.get("best_5", []),
        "sub_toppers_data": get_subject_toppers(calc, class_level, {}, {}),
        "students_90_main": get_90plus_main_students(calc, class_level),
        "students_90_best5": get_90plus_best5_students(calc, class_level),
        "students_a1": get_all_a1_students(calc, class_level),
        "students_a1_main": get_a1_main_students(calc, class_level),
        "students_a1_best5": get_a1_best5_students(calc, class_level),
        "failure_analysis_data": get_failure_analysis(calc, class_level),
        "teacher_data": teacher_data, "section_data": aggregate_section_data(calc),
        "shift_data": aggregate_shift_data(calc),
        "subject_shift_agg": aggregate_subject_by_shift_section(calc, class_level),
        "main_class": class_level, "format_version": _get_meta(ws).get("format_version", "2025"),
    }


def _tmp_xlsx():
    f = tempfile.NamedTemporaryFile(delete=False, suffix=".xlsx")
    f.close()
    return f.name


def _export_name(base, sheets, fmt):
    """Result_Analysis_CLASS_X.xlsx, …_teachers.xlsx for one part, …_selected.xlsx for several; .pdf for a PDF."""
    return base + (f"_{sheets[0]}" if len(sheets) == 1 else "_selected" if sheets else "") + "." + fmt


def _read_and_remove(path):
    with open(path, "rb") as fh:
        data = fh.read()
    try:
        os.remove(path)
    except OSError:
        pass
    return data


def export_class(ws, class_level, sheets=(), fmt="xlsx"):
    from core.excel_export import export_to_excel
    from core.report_settings import NothingToExport
    data = _get_export_data(ws, class_level)
    if not data:
        return 400, {"error": f"No data for {class_level}"}, None
    meta = _get_meta(ws)
    path = _tmp_xlsx() if fmt == "xlsx" else None
    try:
        pdf = export_to_excel(
            students=data["students"], kv_summary=data["kv_summary"], subject_summary=data["subject_summary"],
            output_path=path, main_class=data["main_class"], stream_data=data["stream_summary"],
            toppers_data_main5=data.get("toppers_data_main5"), toppers_data_best5=data.get("toppers_data_best5"),
            sub_toppers_data=data["sub_toppers_data"], students_90_main=data.get("students_90_main"),
            students_90_best5=data.get("students_90_best5"), students_a1=data["students_a1"],
            students_a1_main=data["students_a1_main"], students_a1_best5=data["students_a1_best5"],
            failure_analysis_data=data["failure_analysis_data"], shift_label=None,
            teacher_data=data["teacher_data"], section_data=data.get("section_data"),
            shift_data=data.get("shift_data"), subject_shift_agg=data.get("subject_shift_agg"),
            format_version=data.get("format_version", "2025"), exam_year=meta.get("exam_year", ""),
            school_name=meta.get("school_name", ""), kv_summary_rows=data.get("kv_summary_rows", []),
            report_settings=ws.get("report_settings"), sheets=sheets,
        )
    except NothingToExport as e:
        if path:
            _read_and_remove(path)
        return 400, {"error": str(e)}, None
    return 200, _read_and_remove(path) if path else pdf, _export_name(f"Result_Analysis_{class_level}", sheets, fmt)


def export_combined(ws, sheets=(), fmt="xlsx"):
    from core.excel_export import export_combined_report
    from core.report_settings import NothingToExport
    data_x = _get_export_data(ws, "CLASS_X")
    data_xii = _get_export_data(ws, "CLASS_XII")
    if not data_x and not data_xii:
        return 400, {"error": "No data found for any class"}, None
    meta = _get_meta(ws)
    path = _tmp_xlsx() if fmt == "xlsx" else None
    try:
        pdf = export_combined_report(path, data_x, data_xii, shift_label=None, exam_year=meta.get("exam_year", ""),
                               school_name=meta.get("school_name", ""), report_settings=ws.get("report_settings"),
                               sheets=sheets)
    except NothingToExport as e:
        if path:
            _read_and_remove(path)
        return 400, {"error": str(e)}, None
    return 200, _read_and_remove(path) if path else pdf, _export_name("Result_Analysis_Combined", sheets, fmt)


def student_template(ws):
    from core.template_generator import generate_student_template
    prefill = {}
    for cls in CLASSES:
        raw = ws.get(cls)
        if raw:
            prefill[cls] = [{"roll_no": s.get("roll_no"), "name": s.get("name"), "gender": s.get("gender", "")}
                            for s in raw]
    path = _tmp_xlsx()
    ok, msg = generate_student_template(path, session_str=_get_meta(ws).get("exam_year", ""),
                                        prefill_data=prefill)
    if not ok:
        return 500, {"error": msg}, None
    return 200, _read_and_remove(path), "Student_Master_Template.xlsx"


def mapping_template(ws, class_level):
    from core.template_generator import generate_mapping_template
    if class_level not in CLASSES:
        return 400, {"error": "Invalid class level"}, None
    subjects = {}
    # Sections and shifts come from the student master; students missing in it are analysed as Section A, Shift 1
    master = {r: m for r, m in (ws.get("students") or {}).items() if m.get("class_level") == class_level}
    results = ws.get(class_level, []) or []
    placed = [master.get(s.get("roll_no"), {}) for s in results] if results else list(master.values())
    classes = {(m.get("shift") or 1, str(m.get("section") or "A").strip().upper()) for m in placed} if master else set()
    for s in results:
        for sub in s.get("subjects", []):
            code = str(sub.get("subject_code", "")).strip()
            if code and code not in subjects:
                subjects[code] = get_subject_name(class_level, code) or code
    if not classes:     # student master not imported yet
        classes = {(shift, sec) for shift in (1, 2) for sec in "ABCD"}
    if not subjects:
        subjects = {"000": "No subjects found — upload result data first"}
    path = _tmp_xlsx()
    ok, msg = generate_mapping_template(path, class_level, subjects, sorted(classes))
    if not ok:
        return 500, {"error": msg}, None
    label = "Class_X" if class_level == "CLASS_X" else "Class_XII"
    return 200, _read_and_remove(path), f"Mapping_Template_{label}.xlsx"


# ---------------------------------------------------------------------------
# Local API router (mirrors the former server URLs so templates stay intact)
# ---------------------------------------------------------------------------

_API_PATTERNS = [
    ("GET", re.compile(r"^/api/analysis/(CLASS_X|CLASS_XII)/subjects/([^/]+)/(students|failed|absent)$"), "subject_students"),
    ("GET", re.compile(r"^/api/analysis/(CLASS_X|CLASS_XII)/teachers/([^/]+)/subjects/([^/]+)/(failed|absent)$"), "teacher_subject"),
    ("GET", re.compile(r"^/api/analysis/(CLASS_X|CLASS_XII)/teachers/([^/]+)/sections/([^/]+)/(failed|absent)$"), "teacher_section"),
    ("GET", re.compile(r"^/api/analysis/(CLASS_X|CLASS_XII)$"), "summary"),
    ("GET", re.compile(r"^/api/export/(CLASS_X|CLASS_XII)$"), "export_class"),
    ("GET", re.compile(r"^/api/export_combined$"), "export_combined"),
    ("GET", re.compile(r"^/api/advanced-analysis/students/template$"), "student_template"),
    ("GET", re.compile(r"^/api/advanced-analysis/mapping/template/(CLASS_X|CLASS_XII)$"), "mapping_template"),
    ("POST", re.compile(r"^/api/upload/result$"), "upload_result"),
    ("POST", re.compile(r"^/api/report-settings$"), "report_settings"),
    ("POST", re.compile(r"^/api/delete/results/([^/]+)$"), "delete_results"),
    ("POST", re.compile(r"^/api/advanced-analysis/students/upload$"), "students_upload"),
    ("POST", re.compile(r"^/api/advanced-analysis/students/delete$"), "students_delete"),
    ("POST", re.compile(r"^/api/advanced-analysis/students/edit$"), "students_edit"),
    ("POST", re.compile(r"^/api/advanced-analysis/mapping/upload$"), "mapping_upload"),
    ("POST", re.compile(r"^/api/advanced-analysis/mapping/edit$"), "mapping_edit"),
    ("POST", re.compile(r"^/api/advanced-analysis/mapping/delete$"), "mapping_delete"),
]


def _file_bytes(form):
    v = form.get("file", b"")
    if isinstance(v, (bytes, bytearray)):
        return bytes(v)
    return base64.b64decode(v or "")


def is_local_api(method, path):
    return any(m == method.upper() and rx.match(path) for m, rx, _ in _API_PATTERNS)


def handle_api(method, path, ws, form=None):
    """
    Dispatch a former server API call locally.

    form: dict of form fields; the uploaded file is under key 'file' (bytes or base64).
    Returns dict: {status, json?|file_b64?, filename?, workspace?}
    """
    ws = normalize_workspace(ws or {})
    form = form or {}
    for m, rx, name in _API_PATTERNS:
        if m != method.upper():
            continue
        mt = rx.match(path)
        if not mt:
            continue
        g = mt.groups()
        new_ws = None
        if name == "subject_students":
            status, body = api_subject_students(ws, g[0], g[1], g[2])
        elif name == "teacher_subject":
            status, body = api_teacher_subject(ws, g[0], g[1], g[2], g[3])
        elif name == "teacher_section":
            status, body = api_teacher_section(ws, g[0], g[1], g[2], g[3])
        elif name == "summary":
            status, body = api_analysis_summary(ws, g[0])
        elif name in ("export_class", "export_combined", "student_template", "mapping_template"):
            from core.report_settings import clean_sheet_groups
            sheets, fmt = clean_sheet_groups(form.get("sheets")), "pdf" if form.get("format") == "pdf" else "xlsx"
            if name == "export_class":
                status, payload, fname = export_class(ws, g[0], sheets, fmt)
            elif name == "export_combined":
                status, payload, fname = export_combined(ws, sheets, fmt)
            elif name == "student_template":
                status, payload, fname = student_template(ws)
            else:
                status, payload, fname = mapping_template(ws, g[0])
            if status != 200:
                return {"status": status, "json": payload}
            return {"status": 200, "file_b64": base64.b64encode(payload).decode("ascii"), "filename": fname}
        elif name == "upload_result":
            raw = _file_bytes(form)
            status, body, new_ws = upload_result(ws, raw, form.get("class_level") or None, form.get("filename", ""),
                                                 confirmed=str(form.get("confirmed") or "") == "1")
        elif name == "report_settings":
            status, body, new_ws = save_report_settings(ws, form)
        elif name == "delete_results":
            status, body, new_ws = delete_results(ws, g[0])
        elif name == "students_upload":
            status, body, new_ws = upload_students_master(ws, _file_bytes(form))
        elif name == "students_edit":
            status, body, new_ws = edit_students(ws, form.get("class_level"), _json_rows(form, "rows"))
        elif name == "mapping_edit":
            status, body, new_ws = edit_mapping(ws, form.get("class_level"), _json_rows(form, "rows"))
        elif name == "students_delete":
            status, body, new_ws = delete_students_master(ws)
        elif name == "mapping_upload":
            status, body, new_ws = upload_mapping(ws, _file_bytes(form),
                                                  form.get("class_level") or "CLASS_X")
        elif name == "mapping_delete":
            status, body, new_ws = delete_mapping(ws)
        else:  # pragma: no cover
            status, body = 404, {"error": "Not found"}
        out = {"status": status, "json": body}
        if new_ws is not None:
            out["workspace"] = new_ws
        return out
    return {"status": 404, "json": {"error": "Not found"}}
