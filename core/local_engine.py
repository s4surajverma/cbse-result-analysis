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
from core.gazette import decode_bytes, detect_class_from_text, looks_binary
from core.parser import parse_cbse_file_content
from core.subject_master import get_subject_name
from core.teacher_aggregation import aggregate_teacher_data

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
    return "export.html", {"school": None, "has_x": "CLASS_X" in ws, "has_xii": "CLASS_XII" in ws}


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


def _mapping_dict(ws, class_level):
    d = {}
    for m in ws.get("mappings", []) or []:
        if m.get("class_level") == class_level:
            d[(m.get("section") or "A", m.get("shift") or 1, m.get("subject_code", ""))] = m.get("teacher_id")
    return d


def api_teacher_subject(ws, class_level, teacher_id, subject_code, filter_type):
    calculated = _get_calculated(ws, class_level)
    if not calculated:
        return 200, []
    mapping_dict = _mapping_dict(ws, class_level)
    results = []
    for student in calculated:
        section = str(student.get("section", "A")).strip().upper()
        try:
            shift = int(student.get("shift") or 1)
        except (ValueError, TypeError):
            shift = 1
        tid = mapping_dict.get((section, shift, subject_code))
        if str(tid) != str(teacher_id):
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
                })
                break
    return 200, results


def api_teacher_section(ws, class_level, teacher_id, section, filter_type):
    calculated = _get_calculated(ws, class_level)
    if not calculated:
        return 200, []
    mapping_dict = _mapping_dict(ws, class_level)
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
            tid = mapping_dict.get((stu_section, shift, subject_code))
            if str(tid) != str(teacher_id):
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

def upload_result(ws, raw_bytes, class_level=None, filename=""):
    """Local replacement for POST /api/upload/result. Returns (status, body, new_ws|None)."""
    text = decode_bytes(raw_bytes)
    if looks_binary(text):
        return 400, {"error": "This does not appear to be a plain-text CBSE gazette file."}, None
    detected_class_level = detect_class_from_text(text)
    effective_class_level = class_level or detected_class_level
    if effective_class_level not in CLASSES:
        return 400, {"error": "Invalid class level. Provide class_level or upload a detectable CBSE result text file.",
                     "detected_class_level": detected_class_level}, None
    students, metadata = parse_cbse_file_content(text)
    if not students:
        return 400, {"error": "No students parsed from the file."}, None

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

    ws[effective_class_level] = students
    ws["meta"] = {
        "school_name": metadata.get("school_name", ""), "exam_year": metadata.get("exam_year", ""),
        "school_code": metadata.get("school_code", ""), "format_version": metadata.get("format_version", "2025"),
    }
    return 200, {"success": True, "message": f"Parsed {len(students)} students for {effective_class_level}.",
                 "metadata": metadata, "class_level": effective_class_level}, ws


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
    imported = skipped = 0
    for sheet_name, class_level in {"CLASS X": "CLASS_X", "CLASS XII": "CLASS_XII"}.items():
        if sheet_name not in wb.sheetnames:
            continue
        sh = wb[sheet_name]
        for row_idx in range(5, sh.max_row + 1):
            roll_no = sh.cell(row=row_idx, column=1).value
            if not roll_no:
                continue
            roll_no = str(roll_no).strip()
            ws.setdefault("students", {})
            if roll_no in ws["students"]:
                skipped += 1
                continue
            name = str(sh.cell(row=row_idx, column=2).value or "").strip()
            gender_raw = str(sh.cell(row=row_idx, column=3).value or "").strip()
            gender = "M" if gender_raw.lower() in ("boy", "m", "male") else "F" if gender_raw.lower() in ("girl", "f", "female") else ""
            section = str(sh.cell(row=row_idx, column=4).value or "A").strip().upper()
            if class_level == "CLASS_XII":
                stream = str(sh.cell(row=row_idx, column=5).value or "").strip()
                shift_val = sh.cell(row=row_idx, column=6).value
            else:
                stream = ""
                shift_val = sh.cell(row=row_idx, column=5).value
            try:
                shift = int(shift_val) if shift_val else 1
            except (ValueError, TypeError):
                shift = 1
            ws["students"][roll_no] = {"roll_no": roll_no, "class_level": class_level, "name": name,
                                       "gender": gender, "section": section, "shift": shift, "stream": stream}
            imported += 1
    return 200, {"success": True, "message": f"Imported {imported} students. Skipped {skipped} duplicates."}, ws


def delete_students_master(ws):
    ws = copy.deepcopy(ws or {})
    count = len(ws.get("students", {}) or {})
    if "students" in ws:
        ws["students"] = {}
    return 200, {"success": True, "message": f"Deleted {count} student records."}, ws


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
    imported = skipped = 0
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
    ws.setdefault("teachers", {})
    ws.setdefault("mappings", [])
    ws.setdefault("teacher_seq_id", 1)
    by_code = {t["emp_code"]: t["id"] for t in ws["teachers"].values() if t.get("emp_code")}
    by_name = {t["name"]: t["id"] for t in ws["teachers"].values() if t.get("name")}
    teachers_created = 0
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
            teacher_ref = sh.cell(row=row_idx, column=col_idx).value
            if not teacher_ref:
                continue
            teacher_ref = str(teacher_ref).strip()
            teacher_id = by_code.get(teacher_ref) or by_name.get(teacher_ref)
            if not teacher_id:
                teacher_id = ws["teacher_seq_id"]
                ws["teacher_seq_id"] += 1
                ws["teachers"][teacher_id] = {"id": teacher_id, "emp_code": teacher_ref, "name": teacher_ref,
                                              "designation": "", "assigned_shift": shift}
                by_code[teacher_ref] = teacher_id
                by_name[teacher_ref] = teacher_id
                teachers_created += 1
            exists = any(m["class_level"] == class_level and m["section"] == section and m["shift"] == shift
                         and m["subject_code"] == sub_code and m["teacher_id"] == teacher_id
                         for m in ws["mappings"])
            if exists:
                skipped += 1
                continue
            ws["mappings"].append({"class_level": class_level, "section": section, "shift": shift,
                                   "subject_code": sub_code, "teacher_id": teacher_id})
            imported += 1
    msg = f"Imported {imported} mappings. Skipped {skipped} duplicates."
    if teachers_created:
        msg += f" Auto-created {teachers_created} new teacher(s)."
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
        "subject_toppers": get_subject_toppers(calc, class_level, {}, {}),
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


def _read_and_remove(path):
    with open(path, "rb") as fh:
        data = fh.read()
    try:
        os.remove(path)
    except OSError:
        pass
    return data


def export_class(ws, class_level):
    from core.excel_export import export_to_excel
    data = _get_export_data(ws, class_level)
    if not data:
        return 400, {"error": f"No data for {class_level}"}, None
    meta = _get_meta(ws)
    path = _tmp_xlsx()
    export_to_excel(
        students=data["students"], kv_summary=data["kv_summary"], subject_summary=data["subject_summary"],
        output_path=path, main_class=data["main_class"], stream_data=data["stream_summary"],
        toppers_data_main5=data.get("toppers_data_main5"), toppers_data_best5=data.get("toppers_data_best5"),
        sub_toppers_data=data["subject_toppers"], students_90_main=data.get("students_90_main"),
        students_90_best5=data.get("students_90_best5"), students_a1=data["students_a1"],
        students_a1_main=data["students_a1_main"], students_a1_best5=data["students_a1_best5"],
        failure_analysis_data=data["failure_analysis_data"], shift_label=None,
        teacher_data=data["teacher_data"], section_data=data.get("section_data"),
        shift_data=data.get("shift_data"), subject_shift_agg=data.get("subject_shift_agg"),
        format_version=data.get("format_version", "2025"), exam_year=meta.get("exam_year", ""),
        school_name=meta.get("school_name", ""), kv_summary_rows=data.get("kv_summary_rows", []),
    )
    return 200, _read_and_remove(path), f"Result_Analysis_{class_level}.xlsx"


def export_combined(ws):
    from core.excel_export import export_combined_report
    data_x = _get_export_data(ws, "CLASS_X")
    data_xii = _get_export_data(ws, "CLASS_XII")
    if not data_x and not data_xii:
        return 400, {"error": "No data found for any class"}, None
    meta = _get_meta(ws)
    path = _tmp_xlsx()
    export_combined_report(path, data_x, data_xii, shift_label=None, exam_year=meta.get("exam_year", ""),
                           school_name=meta.get("school_name", ""))
    return 200, _read_and_remove(path), "Result_Analysis_Combined.xlsx"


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
    sections = set()
    for s in ws.get(class_level, []) or []:
        sec = s.get("section", "A")
        if sec:
            sections.add(sec.upper())
        for sub in s.get("subjects", []):
            code = str(sub.get("subject_code", "")).strip()
            if code and code not in subjects:
                subjects[code] = get_subject_name(class_level, code) or code
    if not sections:
        sections = {"A", "B", "C", "D"}
    if not subjects:
        subjects = {"000": "No subjects found — upload result data first"}
    path = _tmp_xlsx()
    ok, msg = generate_mapping_template(path, class_level, subjects, sorted(sections))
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
    ("POST", re.compile(r"^/api/delete/results/([^/]+)$"), "delete_results"),
    ("POST", re.compile(r"^/api/advanced-analysis/students/upload$"), "students_upload"),
    ("POST", re.compile(r"^/api/advanced-analysis/students/delete$"), "students_delete"),
    ("POST", re.compile(r"^/api/advanced-analysis/mapping/upload$"), "mapping_upload"),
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
            if name == "export_class":
                status, payload, fname = export_class(ws, g[0])
            elif name == "export_combined":
                status, payload, fname = export_combined(ws)
            elif name == "student_template":
                status, payload, fname = student_template(ws)
            else:
                status, payload, fname = mapping_template(ws, g[0])
            if status != 200:
                return {"status": status, "json": payload}
            return {"status": 200, "file_b64": base64.b64encode(payload).decode("ascii"), "filename": fname}
        elif name == "upload_result":
            raw = _file_bytes(form)
            status, body, new_ws = upload_result(ws, raw, form.get("class_level") or None, form.get("filename", ""))
        elif name == "delete_results":
            status, body, new_ws = delete_results(ws, g[0])
        elif name == "students_upload":
            status, body, new_ws = upload_students_master(ws, _file_bytes(form))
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
