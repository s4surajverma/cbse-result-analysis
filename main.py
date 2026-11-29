"""
KVS CBSE Result Analyser - Web Application
FastAPI backend with Jinja2 HTML templates and Bootstrap frontend.
"""

import json
import os
import sys
import tempfile
import copy
import uuid
from typing import Optional

import jinja2
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask
from starlette.middleware.sessions import SessionMiddleware

from core.aggregation import (
    aggregate_kv_data,
    aggregate_section_data,
    aggregate_section_by_shift,
    aggregate_subject_by_shift_section,
    aggregate_shift_data,
    aggregate_stream_wise,
    aggregate_subject_wise,
    get_90plus_main_students, get_90plus_best5_students,
    get_a1_best5_students,
    get_a1_main_students,
    get_all_a1_students,
    get_failure_analysis,
    get_overall_toppers,
    get_subject_toppers,
    get_subject_failures,
)
from core.calculation import calculate_batch_pi
from core.excel_export import export_combined_report, export_to_excel
from core.subject_master import detect_class_level, get_subject_name
from core.template_generator import (
    generate_mapping_template,
    generate_student_template,
)
from core.teacher_aggregation import aggregate_teacher_data
from database import Base, engine, get_db, init_db, safe_execute
from models import SchoolInfo, Student, Teacher, SubjectTeacherMapping, UploadLog, ContactMessage, MaintenanceSettings, MaintenanceAuditLog
from sqlalchemy import desc
from datetime import datetime, timedelta
import time as _time

try:
    from core.parser import parse_cbse_file_content
except ModuleNotFoundError:
    from parser import parse_cbse_file_content

# ---------------------------------------------------------------------------
# App Setup
# ---------------------------------------------------------------------------

app = FastAPI(title="KVS CBSE Result Analyser", version="1.4.1")

user_data = {}  # {session_id: {CLASS_X: [...], CLASS_XII: [...], 'meta': {school_name, exam_year}}}

# ---------------------------------------------------------------------------
# Maintenance Mode — In-Memory Cache
# ---------------------------------------------------------------------------
_maint_cache = {"data": None, "ts": 0}
_MAINT_CACHE_TTL = 10  # seconds

# Mapping of URL path prefixes -> stable page_keys
_ROUTE_PAGE_KEY_MAP = {
    "/upload": "upload",
    "/export": "export",
    "/contact": "contact_us",
    "/advanced-analysis": "advanced_analysis",
    "/analysis/CLASS_X": "class_x",
    "/analysis/CLASS_XII": "class_xii",
    "/": "dashboard",
}

def _get_page_key(path: str) -> str:
    """Map a URL path to a stable page_key."""
    for prefix, key in _ROUTE_PAGE_KEY_MAP.items():
        if prefix == "/":
            continue  # dashboard is exact match only
        if path.startswith(prefix):
            return key
    if path == "/":
        return "dashboard"
    return ""

def _load_maint_settings():
    """Load maintenance settings with TTL cache."""
    now = _time.time()
    if _maint_cache["data"] is not None and (now - _maint_cache["ts"]) < _MAINT_CACHE_TTL:
        return _maint_cache["data"]
    db = next(get_db())
    try:
        rows = db.query(MaintenanceSettings).all()
        result = {}
        ist_now = datetime.utcnow() + timedelta(hours=5, minutes=30)
        for r in rows:
            is_active = r.is_enabled
            # Scheduled override: activate only within scheduled window
            if r.scheduled_start and r.scheduled_end:
                is_active = r.scheduled_start <= ist_now <= r.scheduled_end
            elif r.scheduled_start and not r.scheduled_end:
                is_active = ist_now >= r.scheduled_start
            result[r.page_key] = {
                "is_enabled": is_active,
                "message": r.message or "",
                "banner_enabled": r.banner_enabled,
                "banner_message": r.banner_message or "",
                "scheduled_end": r.scheduled_end,
            }
        _maint_cache["data"] = result
        _maint_cache["ts"] = now
        return result
    finally:
        db.close()

def _invalidate_maint_cache():
    _maint_cache["data"] = None
    _maint_cache["ts"] = 0


@app.middleware("http")
async def maintenance_middleware(request: Request, call_next):
    """Check maintenance status before serving pages. Superuser bypasses."""
    path = request.url.path

    # Always allow: static files, superuser routes, favicon
    if path.startswith("/static") or path.startswith("/superuser") or path.startswith("/api/superuser") or path == "/favicon.ico":
        return await call_next(request)

    # Superuser session bypass
    if request.session.get("is_superuser"):
        response = await call_next(request)
        return response

    try:
        settings = _load_maint_settings()
    except Exception:
        return await call_next(request)

    if not settings:
        return await call_next(request)

    # Check global maintenance first
    g = settings.get("global", {})
    is_global = g.get("is_enabled", False)

    # Check page-specific maintenance
    page_key = _get_page_key(path)
    page_setting = settings.get(page_key, {})
    is_page = page_setting.get("is_enabled", False) if page_key else False

    if is_global or is_page:
        message = g.get("message") if is_global else page_setting.get("message", "")
        sched_end = g.get("scheduled_end") if is_global else page_setting.get("scheduled_end")

        # API routes get JSON 503
        if path.startswith("/api/"):
            return JSONResponse(
                {"error": "Service under maintenance", "message": message or "Please try again later."},
                status_code=503,
            )

        # HTML maintenance page
        _tpl = templates.env.get_template("maintenance.html")
        html = _tpl.render({"message": message, "scheduled_end": sched_end, "request": request})
        return HTMLResponse(html, status_code=503)

    response = await call_next(request)
    return response


@app.middleware("http")
async def ensure_session_id(request: Request, call_next):
    if "session_id" not in request.session:
        request.session["session_id"] = str(uuid.uuid4())
    response = await call_next(request)
    return response

# Use JWT_SECRET_KEY from environment for signing session cookies
session_secret = os.getenv("JWT_SECRET_KEY", "kvs-kendra-vidyalaya-secret-key-1234")
app.add_middleware(SessionMiddleware, secret_key=session_secret)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
app.mount("/static", StaticFiles(directory=os.path.join(BASE_DIR, "static")), name="static")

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

_jinja_env = jinja2.Environment(
    loader=jinja2.FileSystemLoader(os.path.join(BASE_DIR, "templates")),
    autoescape=jinja2.select_autoescape(),
    cache_size=0,
)
_jinja_env.filters['format_number'] = format_number
_jinja_env.filters['tojson'] = lambda v: json.dumps(v, default=str)
_jinja_env.globals['user_data'] = user_data
_jinja_env.globals['get_subject_name'] = get_subject_name

def _get_maint_banner():
    """Return banner message if enabled, else empty string."""
    try:
        settings = _load_maint_settings()
        g = settings.get("global", {})
        if g.get("banner_enabled") and g.get("banner_message"):
            return g["banner_message"]
    except Exception:
        pass
    return ""

_jinja_env.globals['maintenance_banner'] = _get_maint_banner
templates = Jinja2Templates(env=_jinja_env)


@app.on_event("startup")
def on_startup():
    init_db()


# ---------------------------------------------------------------------------
# Helper - Enriched results from DB
# ---------------------------------------------------------------------------

def _get_calculated(request: Request, db: Session, class_level: str, calc_mode: str = "main_5"):
    session_id = request.session.get("session_id")
    if not session_id or session_id not in user_data:
        return None
    raw_data = user_data[session_id].get(class_level)
    if not raw_data:
        return None

    data = copy.deepcopy(raw_data)
    session_students = user_data[session_id].get("students", {})
    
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


def _get_meta(request: Request):
    """Return metadata dict {school_name, exam_year} from session user_data."""
    session_id = request.session.get("session_id")
    if not session_id or session_id not in user_data:
        return {}
    return user_data[session_id].get('meta', {})


# PAGE ROUTES (HTML)


@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request, db: Session = Depends(get_db)):
    school = safe_execute(db, lambda: db.query(SchoolInfo).filter(SchoolInfo.id == 1).first())
    session_id = request.session.get("session_id")
    user_session_data = user_data.get(session_id, {})
    has_x = "CLASS_X" in user_session_data
    has_xii = "CLASS_XII" in user_session_data
    
    # Dashboard stats should only come from CBSE gazette file
    cbse_student_count = len(user_session_data.get("CLASS_X", [])) + len(user_session_data.get("CLASS_XII", []))
    
    meta = _get_meta(request)
    return templates.TemplateResponse(
        request,
        "index.html",
        {
            "school": school,
            "has_x": has_x,
            "has_xii": has_xii,
            "student_count": cbse_student_count,
            "meta": meta,
            "school_name": meta.get('school_name', ''),
            "exam_year": meta.get('exam_year', ''),
            "format_version": meta.get('format_version', '2025'),
        },
    )




@app.get("/upload", response_class=HTMLResponse)
async def upload_page(request: Request, db: Session = Depends(get_db)):
    session_id = request.session.get("session_id")
    user_session_data = user_data.get(session_id, {})
    has_x = "CLASS_X" in user_session_data
    has_xii = "CLASS_XII" in user_session_data
    return templates.TemplateResponse(request, "upload.html", {"has_x": has_x, "has_xii": has_xii})





def _get_extra_subjects(request: Request, class_level: str):
    session_id = request.session.get("session_id")
    if not session_id or session_id not in user_data: return []
    raw_data = user_data[session_id].get(class_level)
    if not raw_data: return []

    extra = set()
    for s in raw_data:
        subjects_list = s.get('subjects', [])
        main_count = 0
        
        for sub in subjects_list:
            code_str = str(sub.get('subject_code', '')).strip().zfill(3)
            try: code_int = int(code_str)
            except: code_int = 0
            
            is_main = True
            if class_level == "CLASS_X":
                if code_int >= 400: is_main = False
            else:
                if code_str == '048' or code_int >= 500: is_main = False
                
            if main_count >= 5:
                is_main = False
                
            if is_main:
                main_count += 1
            else:
                extra.add((code_str, get_subject_name(class_level, code_str) or code_str))
    
    return sorted(list(extra), key=lambda x: x[0])


# Analysis - KV summary

@app.get("/analysis/{class_level}", response_class=HTMLResponse)
async def analysis_page(request: Request, class_level: str, db: Session = Depends(get_db)):
    if class_level not in ("CLASS_X", "CLASS_XII"):
        raise HTTPException(404, "Invalid class level")
    try:
        calc_mode = request.query_params.get("mode", "main_5")
        calculated = _get_calculated(request, db, class_level, calc_mode)
        extra_subs = _get_extra_subjects(request, class_level)
        
        if not calculated:
            return templates.TemplateResponse(
                request,
                "analysis.html",
                {
                    "class_level": class_level,
                    "no_data": True,
                    "class_label": "Class X" if class_level == "CLASS_X" else "Class XII",
                },
            )

        school = safe_execute(db, lambda: db.query(SchoolInfo).filter(SchoolInfo.id == 1).first())
        school_name = school.kv_name if school else "Unknown KV"
        meta = _get_meta(request)
        actual_school_name = meta.get('school_name', school_name)
        kv_agg = aggregate_kv_data(calculated, actual_school_name)
        section_agg = aggregate_section_data(calculated)
        toppers_dict = get_overall_toppers(calculated, limit=10)
        stream_agg = aggregate_stream_wise(calculated) if class_level == "CLASS_XII" else {}
        
        context = {
            "class_level": class_level,
            "class_label": "Class X" if class_level == "CLASS_X" else "Class XII",
            "no_data": False,
            "summary": kv_agg["school_summary"],
            "grade_dist": kv_agg["grade_distribution"],
            "gender": kv_agg["gender_breakdown"],
            "calc_mode": calc_mode,
            "extra_subs": extra_subs,
            "sections": section_agg,
            "toppers_main5": toppers_dict.get('main_5', []),
            "toppers_best5": toppers_dict.get('best_5', []),
            "total_students": len(calculated),
            "streams": stream_agg,
            "school_name": actual_school_name,
            "exam_year": meta.get('exam_year', ''),
            "format_version": meta.get('format_version', '2025'),
        }
    except Exception as e:
        import traceback
        return HTMLResponse(f"<pre>Error BEFORE Template Rendering:\n{traceback.format_exc()}</pre>", status_code=500)


    try:
        context['request'] = request
        _tpl = templates.env.get_template('analysis.html')
        _rendered = _tpl.render(context)
        return HTMLResponse(_rendered)
    except Exception as e:
        import traceback
        return HTMLResponse(f"<pre>{traceback.format_exc()}</pre>", status_code=500)


# Subject-wise analysis

@app.get("/analysis/{class_level}/subjects", response_class=HTMLResponse)
async def subjects_page(request: Request, class_level: str, db: Session = Depends(get_db)):
    if class_level not in ("CLASS_X", "CLASS_XII"):
        raise HTTPException(404)
    calculated = _get_calculated(request, db, class_level)
    subject_agg = aggregate_subject_wise(calculated, class_level) if calculated else {}
    return templates.TemplateResponse(
        request,
        "subjects.html",
        {
            "class_level": class_level,
            "class_label": "Class X" if class_level == "CLASS_X" else "Class XII",
            "subjects": subject_agg,
            "no_data": not calculated,
            "format_version": _get_meta(request).get('format_version', '2025'),
        },
    )

@app.get("/api/analysis/{class_level}/subjects/{subject_code}/students")
async def subject_students_api(request: Request, class_level: str, subject_code: str, db: Session = Depends(get_db)):
    calculated = _get_calculated(request, db, class_level)
    if not calculated:
        return JSONResponse({"error": "No data available"}, status_code=404)
    
    results = []
    for student in calculated:
        for sub in student.get('subjects', []):
            if str(sub.get('subject_code')) == subject_code:
                grade = str(sub.get('grade', '')).strip().upper()
                marks_str = str(sub.get('marks', '0')).strip()
                sub_marks = int(marks_str) if marks_str.isdigit() else 0
                
                # Derive subject-level status
                if grade in ('AB', 'ABSENT', 'ABST') or str(student.get('result_status', '')).strip().upper() in ('ABSENT', 'AB', 'ABST'):
                    sub_status = 'ABSENT'
                elif grade == 'E' or (marks_str.isdigit() and sub_marks < 33):
                    sub_status = 'FAIL'
                elif grade in ('COMP',) or 'COMP' in grade:
                    sub_status = 'COMP'
                else:
                    sub_status = 'PASS'
                
                results.append({
                    "roll_no": student.get("roll_no"),
                    "name": student.get("name"),
                    "category": "Boys" if str(student.get("gender", "")).upper() in ("M", "BOY", "MALE") else "Girls",
                    "marks": sub.get("marks", ""),
                    "grade": sub.get("grade", ""),
                    "status": sub_status,
                    "section": student.get("section") or "A",
                })
                break
                
    return JSONResponse(results)


@app.get("/api/analysis/{class_level}/subjects/{subject_code}/failed")
async def subject_failed_students_api(request: Request, class_level: str, subject_code: str, db: Session = Depends(get_db)):
    """Return only failed students for a specific subject."""
    calculated = _get_calculated(request, db, class_level)
    if not calculated:
        return JSONResponse({"error": "No data available"}, status_code=404)
    
    results = []
    for student in calculated:
        for sub in student.get('subjects', []):
            if str(sub.get('subject_code')) == subject_code:
                grade = str(sub.get('grade', '')).strip().upper()
                marks_str = str(sub.get('marks', '0')).strip()
                sub_marks = int(marks_str) if marks_str.isdigit() else 0
                
                # Subject-level fail: grade E OR marks < 33
                is_fail = (grade == 'E') or (marks_str.isdigit() and sub_marks < 33)
                
                if is_fail:
                    results.append({
                        "roll_no": student.get("roll_no"),
                        "name": student.get("name"),
                        "category": "Boys" if str(student.get("gender", "")).upper() in ("M", "BOY", "MALE") else "Girls",
                        "marks": sub.get("marks", ""),
                        "grade": sub.get("grade", ""),
                        "section": student.get("section") or "A",
                        "overall_status": student.get("result_status", ""),
                    })
                break
                
    return JSONResponse(results)


@app.get("/api/analysis/{class_level}/subjects/{subject_code}/absent")
async def subject_absent_students_api(request: Request, class_level: str, subject_code: str, db: Session = Depends(get_db)):
    """Return only absent students for a specific subject."""
    calculated = _get_calculated(request, db, class_level)
    if not calculated:
        return JSONResponse({"error": "No data available"}, status_code=404)
    
    results = []
    for student in calculated:
        for sub in student.get('subjects', []):
            if str(sub.get('subject_code')) == subject_code:
                grade = str(sub.get('grade', '')).strip().upper()
                student_status = str(student.get('result_status', '')).strip().upper()
                
                is_absent = grade in ('AB', 'ABSENT', 'ABST') or student_status in ('ABSENT', 'AB', 'ABST')
                
                if is_absent:
                    results.append({
                        "roll_no": student.get("roll_no"),
                        "name": student.get("name"),
                        "category": "Boys" if str(student.get("gender", "")).upper() in ("M", "BOY", "MALE") else "Girls",
                        "section": student.get("section") or "A",
                        "overall_status": student.get("result_status", ""),
                    })
                break
                
    return JSONResponse(results)


# Shift-wise analysis

@app.get("/analysis/{class_level}/shifts", response_class=HTMLResponse)
async def shifts_page(request: Request, class_level: str, db: Session = Depends(get_db)):
    if class_level not in ("CLASS_X", "CLASS_XII"):
        raise HTTPException(404)
    calculated = _get_calculated(request, db, class_level)
    shift_agg = aggregate_shift_data(calculated) if calculated else {}
    return templates.TemplateResponse(
        request,
        "shifts.html",
        {
            "class_level": class_level,
            "class_label": "Class X" if class_level == "CLASS_X" else "Class XII",
            "shifts": shift_agg,
            "no_data": not calculated,
            "format_version": _get_meta(request).get('format_version', '2025'),
        },
    )


# Section-wise analysis

@app.get("/analysis/{class_level}/sections", response_class=HTMLResponse)
async def sections_page(request: Request, class_level: str, db: Session = Depends(get_db)):
    if class_level not in ("CLASS_X", "CLASS_XII"):
        raise HTTPException(404)
    calculated = _get_calculated(request, db, class_level)
    section_by_shift = aggregate_section_by_shift(calculated) if calculated else {}
    subject_shift_agg = aggregate_subject_by_shift_section(calculated, class_level) if calculated else {}
    meta = _get_meta(request)
    return templates.TemplateResponse(
        request,
        "sections.html",
        {
            "class_level": class_level,
            "class_label": "Class X" if class_level == "CLASS_X" else "Class XII",
            "section_by_shift": section_by_shift,
            "subject_shift_agg": subject_shift_agg,
            "no_data": not calculated,
            "format_version": meta.get('format_version', '2025'),
            "exam_year": meta.get('exam_year', ''),
        },
    )


# Stream-wise analysis (XII)

@app.get("/analysis/{class_level}/streams", response_class=HTMLResponse)
async def streams_page(request: Request, class_level: str, db: Session = Depends(get_db)):
    if class_level not in ("CLASS_X", "CLASS_XII"):
        raise HTTPException(404)
    calculated = _get_calculated(request, db, class_level)
    stream_agg = aggregate_stream_wise(calculated) if calculated else {}
    return templates.TemplateResponse(
        request,
        "streams.html",
        {
            "class_level": class_level,
            "class_label": "Class X" if class_level == "CLASS_X" else "Class XII",
            "streams": stream_agg,
            "no_data": not calculated,
            "format_version": _get_meta(request).get('format_version', '2025'),
        },
    )


# Failure analysis

@app.get("/analysis/{class_level}/failures", response_class=HTMLResponse)
async def failures_page(request: Request, class_level: str, db: Session = Depends(get_db)):
    if class_level not in ("CLASS_X", "CLASS_XII"):
        raise HTTPException(404)
    calculated = _get_calculated(request, db, class_level)
    
    # Get overall fail classification
    failures = get_failure_analysis(calculated, class_level) if calculated else []
    
    # Get subject-level fails across all students
    subject_failures_sorted = get_subject_failures(calculated, class_level) if calculated else {}

    return templates.TemplateResponse(
        request,
        "failures.html",
        {
            "class_level": class_level,
            "class_label": "Class X" if class_level == "CLASS_X" else "Class XII",
            "failures": failures,
            "subject_failures": subject_failures_sorted,
            "no_data": not calculated,
        },
    )


# Subject toppers

@app.get("/analysis/{class_level}/toppers/subjects", response_class=HTMLResponse)
async def subject_toppers_page(request: Request, class_level: str, db: Session = Depends(get_db)):
    if class_level not in ("CLASS_X", "CLASS_XII"):
        raise HTTPException(404)
    calculated = _get_calculated(request, db, class_level)
    toppers = get_subject_toppers(calculated, class_level) if calculated else []
    return templates.TemplateResponse(
        request,
        "subject_toppers.html",
        {
            "class_level": class_level,
            "class_label": "Class X" if class_level == "CLASS_X" else "Class XII",
            "toppers": toppers,
            "no_data": not calculated,
        },
    )


# 90%+ Students

@app.get("/analysis/{class_level}/toppers/ninety", response_class=HTMLResponse)
async def ninety_plus_page(request: Request, class_level: str, db: Session = Depends(get_db)):
    if class_level not in ("CLASS_X", "CLASS_XII"):
        raise HTTPException(404)
    calculated = _get_calculated(request, db, class_level)
    main_90 = get_90plus_main_students(calculated, class_level) if calculated else []
    best5_90 = get_90plus_best5_students(calculated, class_level) if calculated else []
    return templates.TemplateResponse(
        request,
        "ninety_plus.html",
        {
            "class_level": class_level,
            "class_label": "Class X" if class_level == "CLASS_X" else "Class XII",
            "main_90": main_90,
            "best5_90": best5_90,
            "no_data": not calculated,
        },
    )


# A1 Students

@app.get("/analysis/{class_level}/toppers/a1", response_class=HTMLResponse)
async def a1_students_page(request: Request, class_level: str, db: Session = Depends(get_db)):
    if class_level not in ("CLASS_X", "CLASS_XII"):
        raise HTTPException(404)
    calculated = _get_calculated(request, db, class_level)
    all_a1 = get_all_a1_students(calculated, class_level) if calculated else []
    main_a1 = get_a1_main_students(calculated, class_level) if calculated else []
    best5_a1 = get_a1_best5_students(calculated, class_level) if calculated else []
    return templates.TemplateResponse(
        request,
        "a1_students.html",
        {
            "class_level": class_level,
            "class_label": "Class X" if class_level == "CLASS_X" else "Class XII",
            "all_a1": all_a1,
            "main_a1": main_a1,
            "best5_a1": best5_a1,
            "no_data": not calculated,
        },
    )


# Student-wise List

@app.get("/analysis/{class_level}/students", response_class=HTMLResponse)
async def students_page(request: Request, class_level: str, db: Session = Depends(get_db)):
    if class_level not in ("CLASS_X", "CLASS_XII"):
        raise HTTPException(404)
    try:
        calc_mode = request.query_params.get("mode", "main_5")
        calculated = _get_calculated(request, db, class_level, calc_mode)
        extra_subs = _get_extra_subjects(request, class_level)
        
        return templates.TemplateResponse(
            request,
            "student_list.html",
            {
                "class_level": class_level,
                "class_label": "Class X" if class_level == "CLASS_X" else "Class XII",
                "students": calculated or [],
                "calc_mode": calc_mode,
                "extra_subs": extra_subs,
                "no_data": not calculated,
                "format_version": _get_meta(request).get('format_version', '2025'),
            },
        )
    except Exception as e:
        import traceback
        return HTMLResponse(f"<pre>{traceback.format_exc()}</pre>", status_code=500)


# --- Upload CBSE Result File ---

# Repeat uploads of the same school/year/class within this window are not re-logged.
UPLOAD_LOG_DEDUPE_MINUTES = 30

@app.post("/api/upload/result")
async def upload_result(
    request: Request,
    file: UploadFile = File(...),
    class_level: Optional[str] = Form(None),
    db: Session = Depends(get_db),
):
    content = await file.read()
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        text = content.decode("latin-1")

    def _detect_from_text(raw_text: str) -> Optional[str]:
        upper_text = raw_text.upper()
        if "SECONDARY SCHOOL EXAMINATION" in upper_text or "AISSE" in upper_text:
            return "CLASS_X"
        if "SENIOR SCHOOL CERTIFICATE" in upper_text or "AISSCE" in upper_text:
            return "CLASS_XII"
        return None

    detected_class_level = _detect_from_text(text)
    effective_class_level = class_level or detected_class_level
    if effective_class_level not in ("CLASS_X", "CLASS_XII"):
        return JSONResponse(
            {
                "error": "Invalid class level. Provide class_level or upload a detectable CBSE result text file.",
                "detected_class_level": detected_class_level,
            },
            status_code=400,
        )

    students, metadata = parse_cbse_file_content(text)
    if not students:
        return JSONResponse({"error": "No students parsed from the file."}, status_code=400)
    calculated = calculate_batch_pi(students, effective_class_level)
    session_id = request.session.get("session_id")
    if session_id not in user_data:
        user_data[session_id] = {}
        
    existing_meta = user_data[session_id].get('meta', {})
    existing_school_code = existing_meta.get('school_code')
    new_school_code = metadata.get('school_code')
    existing_exam_year = existing_meta.get('exam_year')
    new_exam_year = metadata.get('exam_year')
    has_class_data = "CLASS_X" in user_data[session_id] or "CLASS_XII" in user_data[session_id]
    
    if has_class_data:
        if existing_school_code and new_school_code and str(existing_school_code).strip() != str(new_school_code).strip():
            existing_school_name = existing_meta.get('school_name', 'Unknown KV')
            new_school_name = metadata.get('school_name', 'Unknown KV')
            error_msg = f"School mismatch! Uploaded file belongs to '{new_school_name}' (Code: {new_school_code}), " \
                        f"but session contains data for '{existing_school_name}' (Code: {existing_school_code}). " \
                        f"Either upload files of the same school or delete existing data first."
            return JSONResponse({"error": error_msg}, status_code=400)
            
        if existing_exam_year and new_exam_year and str(existing_exam_year).strip() != str(new_exam_year).strip():
            error_msg = f"Exam year mismatch! Uploaded file is for year '{new_exam_year}', " \
                        f"but session contains data for year '{existing_exam_year}'. " \
                        f"Either upload files of the same exam year or delete existing data first."
            return JSONResponse({"error": error_msg}, status_code=400)

    user_data[session_id][effective_class_level] = calculated
    # Store metadata (school_name, exam_year) in session
    user_data[session_id]['meta'] = {
        'school_name': metadata.get('school_name', ''),
        'exam_year': metadata.get('exam_year', ''),
        'school_code': metadata.get('school_code', ''),
        'format_version': metadata.get('format_version', '2025'),
    }

    try:
        ist_time = datetime.utcnow() + timedelta(hours=5, minutes=30)
        log_school = metadata.get('school_name') or 'Unknown'
        log_year = metadata.get('exam_year') or 'Unknown'
        # Skip duplicate log entries: the same school/year/class re-uploaded within
        # the dedupe window (double submits, re-uploads after delete, refreshes).
        recent_duplicate = db.query(UploadLog.id).filter(
            UploadLog.school_name == log_school,
            UploadLog.exam_year == log_year,
            UploadLog.class_level == effective_class_level,
            UploadLog.uploaded_at >= ist_time - timedelta(minutes=UPLOAD_LOG_DEDUPE_MINUTES),
        ).first()
        if not recent_duplicate:
            db.add(UploadLog(
                school_name=log_school,
                exam_year=log_year,
                class_level=effective_class_level,
                uploaded_at=ist_time
            ))
            db.commit()
    except Exception as e:
        db.rollback()
        print(f"Failed to save upload log: {e}")

    return JSONResponse(
        {
            "success": True,
            "message": f"Parsed {len(students)} students for {effective_class_level}.",
            "metadata": metadata,
            "class_level": effective_class_level,
        }
    )


# --- Delete Data ---

@app.post("/api/delete/results/{class_level}")
async def delete_results(request: Request, class_level: str, db: Session = Depends(get_db)):
    session_id = request.session.get("session_id")
    if session_id in user_data and class_level in user_data[session_id]:
        del user_data[session_id][class_level]
        
        # If no class data remains, clear the metadata (school name, exam year)
        if "CLASS_X" not in user_data[session_id] and "CLASS_XII" not in user_data[session_id]:
            if "meta" in user_data[session_id]:
                del user_data[session_id]["meta"]
                
    return JSONResponse({"success": True})




# --- Analysis API (JSON) ---

@app.get("/api/analysis/{class_level}")
async def analysis_api(request: Request, class_level: str, db: Session = Depends(get_db)):
    calculated = _get_calculated(request, db, class_level)
    if not calculated:
        return JSONResponse({"error": "No data"}, status_code=404)
    school = safe_execute(db, lambda: db.query(SchoolInfo).filter(SchoolInfo.id == 1).first())
    school_name = school.kv_name if school else "Unknown KV"
    kv_agg = aggregate_kv_data(calculated, school_name)
    section_agg = aggregate_section_data(calculated)
    toppers_dict = get_overall_toppers(calculated, limit=10)
    return JSONResponse(
        {
            "summary": kv_agg["school_summary"],
            "grade_distribution": kv_agg["grade_distribution"],
            "gender_breakdown": kv_agg["gender_breakdown"],
            "sections": section_agg,
            "toppers_main5": toppers_dict.get('main_5', []),
            "toppers_best5": toppers_dict.get('best_5', []),
        }
    )


# --- Export Page ---

@app.get("/export", response_class=HTMLResponse)
async def export_page(request: Request, db: Session = Depends(get_db)):
    school = safe_execute(db, lambda: db.query(SchoolInfo).filter(SchoolInfo.id == 1).first())
    session_id = request.session.get("session_id")
    user_session_data = user_data.get(session_id, {})
    has_x = "CLASS_X" in user_session_data
    has_xii = "CLASS_XII" in user_session_data
    return templates.TemplateResponse(
        request,
        "export.html",
        {"request": request, "school": school, "has_x": has_x, "has_xii": has_xii},
    )


# --- Export APIs ---

def _get_export_data(request: Request, db: Session, class_level: str):
    # default calc for all the detailed sheets (main_5 is traditional)
    calc = _get_calculated(request, db, class_level, "main_5")
    if not calc:
        return None

    school_info = safe_execute(db, lambda: db.query(SchoolInfo).first())
    school_name = school_info.kv_name if school_info else ""

    extra_subs = _get_extra_subjects(request, class_level)
    modes = [("main_5", "Main 5 Subjects"), ("best_5", "Best 5 Subjects")]
    for code, name in extra_subs:
        modes.append((f"best_5_excl_{code}", f"Best 5 (Excl {name})"))

    kv_summary_rows = []
    for m_code, m_label in modes:
        c_tmp = _get_calculated(request, db, class_level, m_code)
        kv_sum = aggregate_kv_data(c_tmp, school_name)
        
        # Calculate ranks for this specific mode based on total_marks
        c_tmp.sort(key=lambda x: x.get('total_marks', 0), reverse=True)
        current_rank = 1
        previous_marks = -1
        rank_step = 1
        for s in c_tmp:
            marks = s.get('total_marks', 0)
            if marks != previous_marks:
                current_rank = rank_step
                previous_marks = marks
            s['rank_for_mode'] = current_rank
            rank_step += 1
        
        # Inject metrics into base calc dynamically
        for base_stu in calc:
             matching = next((s for s in c_tmp if s['roll_no'] == base_stu['roll_no']), None)
             if matching:
                 if 'export_modes' not in base_stu: base_stu['export_modes'] = {}
                 base_stu['export_modes'][m_label] = {
                     'total': matching.get('total_marks', 0),
                     'pct': matching.get('percentage', 0),
                     'rank': matching.get('rank_for_mode', '')
                 }
        
        # We inject the mode label so the Excel builder knows how to group it.
        kv_summary_rows.append({
            "mode_label": m_label,
            "kv_summary": kv_sum
        })

    # The traditional single kv_summary goes back to default for compatibility with legacy getters
    kv_summary = aggregate_kv_data(calc, school_name)
    
    subject_summary = aggregate_subject_wise(calc, class_level)
    stream_summary = aggregate_stream_wise(calc) if class_level == "CLASS_XII" else {}
    toppers_summary = get_overall_toppers(calc)
    toppers_data_main5 = toppers_summary.get('main_5', [])
    toppers_data_best5 = toppers_summary.get('best_5', [])

    subject_toppers = get_subject_toppers(calc, class_level, {}, {})
    students_90_main = get_90plus_main_students(calc, class_level)
    students_90_best5 = get_90plus_best5_students(calc, class_level)
    students_a1 = get_all_a1_students(calc, class_level)
    students_a1_main = get_a1_main_students(calc, class_level)
    students_a1_best5 = get_a1_best5_students(calc, class_level)
    failure_analysis_data = get_failure_analysis(calc, class_level)

    # Aggregate teacher data from session mappings (Excel import is mapping only — not calculation source)
    session_id = request.session.get("session_id")
    session_mappings = user_data.get(session_id, {}).get("mappings", [])
    session_teachers  = user_data.get(session_id, {}).get("teachers", {})
    teacher_data = aggregate_teacher_data(calc, class_level, session_mappings, session_teachers) if session_mappings else {}

    # Section-wise and Shift-wise aggregation for Excel export
    section_data = aggregate_section_data(calc)
    shift_data = aggregate_shift_data(calc)
    subject_shift_agg = aggregate_subject_by_shift_section(calc, class_level)

    return {
        "students": calc,
        "kv_summary": kv_summary,
        "kv_summary_rows": kv_summary_rows,
        "subject_summary": {class_level: subject_summary},
        "stream_summary": stream_summary,
        "toppers_data_main5": toppers_data_main5,
        "toppers_data_best5": toppers_data_best5,
        "subject_toppers": subject_toppers,
        "students_90_main": students_90_main,
        "students_90_best5": students_90_best5,
        "students_a1": students_a1,
        "students_a1_main": students_a1_main,
        "students_a1_best5": students_a1_best5,
        "failure_analysis_data": failure_analysis_data,
        "teacher_data": teacher_data,
        "section_data": section_data,
        "shift_data": shift_data,
        "subject_shift_agg": subject_shift_agg,
        "main_class": class_level,
        "format_version": _get_meta(request).get('format_version', '2025'),
    }


@app.get("/api/export/{class_level}")
async def export_class_results(request: Request, class_level: str, db: Session = Depends(get_db)):
    if class_level not in ("CLASS_X", "CLASS_XII"):
        return JSONResponse({"error": "Invalid class"}, status_code=400)

    data = _get_export_data(request, db, class_level)
    if not data:
        return JSONResponse({"error": f"No data for {class_level}"}, status_code=400)

    meta = _get_meta(request)
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".xlsx")
    tmp.close()

    export_to_excel(
        students=data["students"],
        kv_summary=data["kv_summary"],
        subject_summary=data["subject_summary"],
        output_path=tmp.name,
        main_class=data["main_class"],
        stream_data=data["stream_summary"],
        toppers_data_main5=data.get("toppers_data_main5"),
        toppers_data_best5=data.get("toppers_data_best5"),
        sub_toppers_data=data["subject_toppers"],
        students_90_main=data.get("students_90_main"),
        students_90_best5=data.get("students_90_best5"),
        students_a1=data["students_a1"],
        students_a1_main=data["students_a1_main"],
        students_a1_best5=data["students_a1_best5"],
        failure_analysis_data=data["failure_analysis_data"],
        shift_label=None,
        teacher_data=data["teacher_data"],
        section_data=data.get("section_data"),
        shift_data=data.get("shift_data"),
        subject_shift_agg=data.get("subject_shift_agg"),
        format_version=data.get("format_version", "2025"),
        exam_year=meta.get('exam_year', ''), school_name=meta.get('school_name', ''),
        kv_summary_rows=data.get("kv_summary_rows", [])
    )

    return FileResponse(
        tmp.name,
        filename=f"Result_Analysis_{class_level}.xlsx",
        background=BackgroundTask(os.remove, tmp.name),
    )


@app.get("/api/export_combined")
async def export_combined_results(request: Request, db: Session = Depends(get_db)):
    data_x = _get_export_data(request, db, "CLASS_X")
    data_xii = _get_export_data(request, db, "CLASS_XII")

    if not data_x and not data_xii:
        return JSONResponse({"error": "No data found for any class"}, status_code=400)

    meta = _get_meta(request)
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".xlsx")
    tmp.close()

    export_combined_report(tmp.name, data_x, data_xii, shift_label=None, exam_year=meta.get('exam_year', ''), school_name=meta.get('school_name', ''))

    return FileResponse(
        tmp.name,
        filename="Result_Analysis_Combined.xlsx",
        background=BackgroundTask(os.remove, tmp.name),
    )

# ---------------------------------------------------------------------------
# Manage Data — Students, Teachers, Subject-Teacher Mapping
# ---------------------------------------------------------------------------

@app.get("/advanced-analysis", response_class=HTMLResponse)
async def manage_page(request: Request, db: Session = Depends(get_db)):
    session_id = request.session.get("session_id")
    session_students = user_data.get(session_id, {}).get("students", {})
    session_teachers = user_data.get(session_id, {}).get("teachers", {})
    session_mappings = user_data.get(session_id, {}).get("mappings", [])

    student_count = len(session_students)
    student_x_count = sum(1 for s in session_students.values() if s.get("class_level") == "CLASS_X")
    student_xii_count = sum(1 for s in session_students.values() if s.get("class_level") == "CLASS_XII")
    teacher_count = len(session_teachers)
    mapping_count = len(session_mappings)

    students_list = sorted(list(session_students.values()), key=lambda x: (x.get("class_level", ""), x.get("roll_no", "")))

    # Build mapping list with teacher names
    mappings_list = []
    for m in session_mappings:
        t_id = m.get("teacher_id")
        t_name = session_teachers.get(t_id, {}).get("name", f"ID:{t_id}")
        mappings_list.append({
            "class_level": m.get("class_level"),
            "section": m.get("section"),
            "shift": m.get("shift"),
            "subject_code": m.get("subject_code"),
            "teacher_id": t_id,
            "teacher_name": t_name,
        })
        
    # Sort mappings for UI presentation
    mappings_list.sort(key=lambda x: (x["class_level"] or "", x["section"] or "", x["shift"] or 0, x["subject_code"] or ""))

    return templates.TemplateResponse(request, "advanced_analysis.html", {
        "student_count": student_count,
        "student_x_count": student_x_count,
        "student_xii_count": student_xii_count,
        "teacher_count": teacher_count,
        "mapping_count": mapping_count,
        "students_list": students_list,
        "mappings_list": mappings_list,
    })


# --- Student Template Download ---
@app.get("/api/advanced-analysis/students/template")
async def download_student_template(request: Request, db: Session = Depends(get_db)):
    session_id = request.session.get("session_id")
    prefill_data = None
    if session_id and session_id in user_data:
        prefill_data = {}
        for cls in ("CLASS_X", "CLASS_XII"):
            raw = user_data[session_id].get(cls)
            if raw:
                prefill_data[cls] = [
                    {"roll_no": s.get("roll_no"), "name": s.get("name"), "gender": s.get("gender", "")}
                    for s in raw
                ]

    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".xlsx")
    tmp.close()
    meta = _get_meta(request)
    session_str = meta.get("exam_year", "")
    success, msg = generate_student_template(tmp.name, session_str=session_str, prefill_data=prefill_data)
    if not success:
        return JSONResponse({"error": msg}, status_code=500)
    return FileResponse(tmp.name, filename="Student_Master_Template.xlsx",
                        background=BackgroundTask(os.remove, tmp.name))


# --- Student Upload & Import ---
@app.post("/api/advanced-analysis/students/upload")
async def upload_students(request: Request, file: UploadFile = File(...), db: Session = Depends(get_db)):
    import openpyxl
    content = await file.read()

    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".xlsx")
    tmp.write(content)
    tmp.close()

    try:
        wb = openpyxl.load_workbook(tmp.name)
    except Exception as e:
        os.remove(tmp.name)
        return JSONResponse({"error": f"Cannot read Excel file: {str(e)}"}, status_code=400)

    imported = 0
    skipped = 0
    errors = []

    sheet_map = {"CLASS X": "CLASS_X", "CLASS XII": "CLASS_XII"}

    for sheet_name, class_level in sheet_map.items():
        if sheet_name not in wb.sheetnames:
            continue
        ws = wb[sheet_name]
        for row_idx in range(5, ws.max_row + 1):  # Data starts at row 5
            roll_no = ws.cell(row=row_idx, column=1).value
            if not roll_no:
                continue
            roll_no = str(roll_no).strip()

            session_id = request.session.get("session_id")
            if session_id not in user_data:
                user_data[session_id] = {}
            if "students" not in user_data[session_id]:
                user_data[session_id]["students"] = {}

            # Check if already exists — skip duplicates
            if roll_no in user_data[session_id]["students"]:
                skipped += 1
                continue

            name = str(ws.cell(row=row_idx, column=2).value or "").strip()
            gender_raw = str(ws.cell(row=row_idx, column=3).value or "").strip()
            gender = "M" if gender_raw.lower() in ("boy", "m", "male") else "F" if gender_raw.lower() in ("girl", "f", "female") else ""
            section = str(ws.cell(row=row_idx, column=4).value or "A").strip().upper()

            if class_level == "CLASS_XII":
                stream = str(ws.cell(row=row_idx, column=5).value or "").strip()
                shift_val = ws.cell(row=row_idx, column=6).value
            else:
                stream = ""
                shift_val = ws.cell(row=row_idx, column=5).value

            try:
                shift = int(shift_val) if shift_val else 1
            except (ValueError, TypeError):
                shift = 1

            user_data[session_id]["students"][roll_no] = {
                "roll_no": roll_no,
                "class_level": class_level,
                "name": name,
                "gender": gender,
                "section": section,
                "shift": shift,
                "stream": stream,
            }
            imported += 1

    os.remove(tmp.name)
    return JSONResponse({
        "success": True,
        "message": f"Imported {imported} students. Skipped {skipped} duplicates.",
    })


# --- Student Delete ---
@app.post("/api/advanced-analysis/students/delete")
async def delete_all_students(request: Request, db: Session = Depends(get_db)):
    try:
        session_id = request.session.get("session_id")
        count = 0
        if session_id in user_data and "students" in user_data[session_id]:
            count = len(user_data[session_id]["students"])
            user_data[session_id]["students"] = {}
        return JSONResponse({"success": True, "message": f"Deleted {count} student records."})
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


# --- Mapping Template Download ---
@app.get("/api/advanced-analysis/mapping/template/{class_level}")
async def download_mapping_template(request: Request, class_level: str, db: Session = Depends(get_db)):
    if class_level not in ("CLASS_X", "CLASS_XII"):
        return JSONResponse({"error": "Invalid class level"}, status_code=400)

    # Gather subjects from parsed result data
    session_id = request.session.get("session_id")
    subjects = {}
    sections = set()

    if session_id and session_id in user_data:
        raw = user_data[session_id].get(class_level, [])
        for s in raw:
            sec = s.get("section", "A")
            if sec:
                sections.add(sec.upper())
            for sub in s.get("subjects", []):
                code = str(sub.get("subject_code", "")).strip()
                if code and code not in subjects:
                    name = get_subject_name(class_level, code) or code
                    subjects[code] = name

    if not sections:
        sections = {"A", "B", "C", "D"}
    if not subjects:
        subjects = {"000": "No subjects found — upload result data first"}

    sections_sorted = sorted(sections)

    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".xlsx")
    tmp.close()
    success, msg = generate_mapping_template(tmp.name, class_level, subjects, sections_sorted)
    if not success:
        return JSONResponse({"error": msg}, status_code=500)

    class_label = "Class_X" if class_level == "CLASS_X" else "Class_XII"
    return FileResponse(tmp.name, filename=f"Mapping_Template_{class_label}.xlsx",
                        background=BackgroundTask(os.remove, tmp.name))


# --- Mapping Upload & Import ---
@app.post("/api/advanced-analysis/mapping/upload")
async def upload_mapping(
    request: Request,
    file: UploadFile = File(...),
    class_level: str = Form("CLASS_X"),
    db: Session = Depends(get_db),
):
    import openpyxl
    if class_level not in ("CLASS_X", "CLASS_XII"):
        return JSONResponse({"error": "Invalid class level"}, status_code=400)

    content = await file.read()
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".xlsx")
    tmp.write(content)
    tmp.close()

    try:
        wb = openpyxl.load_workbook(tmp.name)
    except Exception as e:
        os.remove(tmp.name)
        return JSONResponse({"error": f"Cannot read Excel file: {str(e)}"}, status_code=400)

    ws = wb.active
    imported = 0
    skipped = 0
    errors = []

    # Read subject codes from header row (row 3, starting col 3)
    subject_cols = {}
    for col_idx in range(3, ws.max_column + 1):
        header_val = str(ws.cell(row=3, column=col_idx).value or "").strip()
        if not header_val:
            continue
        # Extract subject code from header like "Math\n(041)"
        if "(" in header_val and ")" in header_val:
            code = header_val.split("(")[-1].replace(")", "").strip()
        else:
            code = header_val
        subject_cols[col_idx] = code

    session_id = request.session.get("session_id")
    if session_id not in user_data:
        user_data[session_id] = {}
        
    if "teachers" not in user_data[session_id]:
        user_data[session_id]["teachers"] = {}
    if "mappings" not in user_data[session_id]:
        user_data[session_id]["mappings"] = []
    if "teacher_seq_id" not in user_data[session_id]:
        user_data[session_id]["teacher_seq_id"] = 1

    # Build teacher lookup by emp_code and name
    all_teachers_by_code = {t["emp_code"]: t["id"] for t in user_data[session_id]["teachers"].values() if getattr(t, "emp_code", None) or t.get("emp_code")}
    all_teachers_by_name = {t["name"]: t["id"] for t in user_data[session_id]["teachers"].values() if getattr(t, "name", None) or t.get("name")}
    teachers_created = 0

    for row_idx in range(4, ws.max_row + 1):
        section = ws.cell(row=row_idx, column=1).value
        shift_val = ws.cell(row=row_idx, column=2).value
        if not section:
            continue
        section = str(section).strip().upper()
        try:
            shift = int(shift_val) if shift_val else 1
        except (ValueError, TypeError):
            shift = 1

        for col_idx, sub_code in subject_cols.items():
            teacher_ref = ws.cell(row=row_idx, column=col_idx).value
            if not teacher_ref:
                continue
            teacher_ref = str(teacher_ref).strip()

            # Resolve teacher_id: try emp_code first, then name
            teacher_id = all_teachers_by_code.get(teacher_ref) or all_teachers_by_name.get(teacher_ref)

            # Auto-create teacher if not found
            if not teacher_id:
                teacher_id = user_data[session_id]["teacher_seq_id"]
                user_data[session_id]["teacher_seq_id"] += 1
                
                new_teacher = {
                    "id": teacher_id,
                    "emp_code": teacher_ref,
                    "name": teacher_ref,
                    "designation": "",
                    "assigned_shift": shift,
                }
                user_data[session_id]["teachers"][teacher_id] = new_teacher
                all_teachers_by_code[teacher_ref] = teacher_id
                all_teachers_by_name[teacher_ref] = teacher_id
                teachers_created += 1

            # Check if mapping already exists
            existing = any(
                m["class_level"] == class_level and 
                m["section"] == section and 
                m["shift"] == shift and 
                m["subject_code"] == sub_code and 
                m["teacher_id"] == teacher_id 
                for m in user_data[session_id]["mappings"]
            )
            if existing:
                skipped += 1
                continue

            new_mapping = {
                "class_level": class_level,
                "section": section,
                "shift": shift,
                "subject_code": sub_code,
                "teacher_id": teacher_id,
            }
            user_data[session_id]["mappings"].append(new_mapping)
            imported += 1

    os.remove(tmp.name)
    msg = f"Imported {imported} mappings. Skipped {skipped} duplicates."
    if teachers_created:
        msg += f" Auto-created {teachers_created} new teacher(s)."
    if errors:
        msg += f" Warnings: {'; '.join(errors[:5])}"
        if len(errors) > 5:
            msg += f" ... and {len(errors) - 5} more."
    return JSONResponse({"success": True, "message": msg})


# --- Mapping Delete ---
@app.post("/api/advanced-analysis/mapping/delete")
async def delete_all_mappings(request: Request, db: Session = Depends(get_db)):
    try:
        session_id = request.session.get("session_id")
        mapping_count = 0
        teacher_count = 0
        
        if session_id in user_data:
            mapping_count = len(user_data[session_id].get("mappings", []))
            teacher_count = len(user_data[session_id].get("teachers", {}))
            user_data[session_id]["mappings"] = []
            user_data[session_id]["teachers"] = {}
            
        return JSONResponse({"success": True, "message": f"Deleted {mapping_count} mapping(s) and {teacher_count} teacher(s)."})
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


# ---------------------------------------------------------------------------
# Teacher-wise Analysis
# ---------------------------------------------------------------------------

@app.get("/analysis/{class_level}/teachers", response_class=HTMLResponse)
async def teacher_analysis_page(request: Request, class_level: str, db: Session = Depends(get_db)):
    if class_level not in ("CLASS_X", "CLASS_XII"):
        raise HTTPException(404, "Invalid class level")
    calculated = _get_calculated(request, db, class_level)
    teacher_agg = {}
    if calculated:
        session_id = request.session.get("session_id")
        session_mappings = user_data.get(session_id, {}).get("mappings", [])
        session_teachers = user_data.get(session_id, {}).get("teachers", {})
        teacher_agg = aggregate_teacher_data(calculated, class_level, session_mappings, session_teachers)
    return templates.TemplateResponse(
        request,
        "teacher_analysis.html",
        {
            "class_level": class_level,
            "class_label": "Class X" if class_level == "CLASS_X" else "Class XII",
            "teacher_data": teacher_agg,
            "no_data": not calculated,
            "format_version": _get_meta(request).get('format_version', '2025'),
        },
    )


def _get_teacher_subject_students(request, db, class_level, teacher_id, subject_code, filter_type="all"):
    """Helper: get students for a specific teacher + subject, optionally filtered by fail/absent."""
    calculated = _get_calculated(request, db, class_level)
    if not calculated:
        return []
    
    session_id = request.session.get("session_id")
    session_mappings = user_data.get(session_id, {}).get("mappings", [])
    
    # Build mapping dict: (section, shift, subject_code) -> teacher_id
    mapping_dict = {}
    for m in session_mappings:
        if m.get("class_level") == class_level:
            key = (m.get("section") or "A", m.get("shift") or 1, m.get("subject_code", ""))
            mapping_dict[key] = m.get("teacher_id")
    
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
                
                entry = {
                    "roll_no": student.get("roll_no"),
                    "name": student.get("name"),
                    "category": "Boys" if str(student.get("gender", "")).upper() in ("M", "BOY", "MALE") else "Girls",
                    "section": student.get("section") or "A",
                    "marks": sub.get("marks", ""),
                    "grade": sub.get("grade", ""),
                    "overall_status": student.get("result_status", ""),
                }
                results.append(entry)
                break
    return results


@app.get("/api/analysis/{class_level}/teachers/{teacher_id}/subjects/{subject_code}/failed")
async def teacher_subject_failed_api(request: Request, class_level: str, teacher_id: str, subject_code: str, db: Session = Depends(get_db)):
    results = _get_teacher_subject_students(request, db, class_level, teacher_id, subject_code, "failed")
    return JSONResponse(results)


@app.get("/api/analysis/{class_level}/teachers/{teacher_id}/subjects/{subject_code}/absent")
async def teacher_subject_absent_api(request: Request, class_level: str, teacher_id: str, subject_code: str, db: Session = Depends(get_db)):
    results = _get_teacher_subject_students(request, db, class_level, teacher_id, subject_code, "absent")
    return JSONResponse(results)

def _get_teacher_section_students(request, db, class_level, teacher_id, section, filter_type="all"):
    """Helper: get students for a specific teacher + section, optionally filtered by fail/absent."""
    calculated = _get_calculated(request, db, class_level)
    if not calculated:
        return []
    
    session_id = request.session.get("session_id")
    session_mappings = user_data.get(session_id, {}).get("mappings", [])
    
    mapping_dict = {}
    for m in session_mappings:
        if m.get("class_level") == class_level:
            key = (m.get("section") or "A", m.get("shift") or 1, m.get("subject_code", ""))
            mapping_dict[key] = m.get("teacher_id")
    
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
            
            entry = {
                "roll_no": student.get("roll_no"),
                "name": student.get("name"),
                "category": "Boys" if str(student.get("gender", "")).upper() in ("M", "BOY", "MALE") else "Girls",
                "section": student.get("section") or "A",
                "marks": sub.get("marks", ""),
                "grade": sub.get("grade", ""),
                "overall_status": student.get("result_status", ""),
                "subject_code": f"{get_subject_name(class_level, subject_code) or subject_code} ({subject_code})",
            }
            results.append(entry)
            
    return results

@app.get("/api/analysis/{class_level}/teachers/{teacher_id}/sections/{section}/failed")
async def teacher_section_failed_api(request: Request, class_level: str, teacher_id: str, section: str, db: Session = Depends(get_db)):
    results = _get_teacher_section_students(request, db, class_level, teacher_id, section, "failed")
    return JSONResponse(results)

@app.get("/api/analysis/{class_level}/teachers/{teacher_id}/sections/{section}/absent")
async def teacher_section_absent_api(request: Request, class_level: str, teacher_id: str, section: str, db: Session = Depends(get_db)):
    results = _get_teacher_section_students(request, db, class_level, teacher_id, section, "absent")
    return JSONResponse(results)


# --- About & Contact ---


@app.get("/contact", response_class=HTMLResponse)
async def contact_page(request: Request):
    return templates.TemplateResponse(request, "contact.html", {})

@app.post("/contact", response_class=HTMLResponse)
async def submit_contact(
    request: Request,
    name: str = Form(...),
    designation: str = Form(...),
    vidyalaya_name: str = Form(...),
    email: str = Form(...),
    message: str = Form(...),
    phone: Optional[str] = Form(None),
    db: Session = Depends(get_db)
):
    try:
        new_msg = ContactMessage(
            name=name,
            designation=designation,
            vidyalaya_name=vidyalaya_name,
            email=email,
            phone=phone,
            message=message
        )
        db.add(new_msg)
        db.commit()
        return templates.TemplateResponse(request, "contact.html", {"success": True})
    except Exception as e:
        db.rollback()
        return templates.TemplateResponse(request, "contact.html", {"error": "Failed to submit message."})

@app.get("/about", response_class=HTMLResponse)
async def about_page(request: Request):
    return templates.TemplateResponse(request, "about.html", {})

@app.get("/whats-new", response_class=HTMLResponse)
async def whats_new_page(request: Request):
    return templates.TemplateResponse(request, "whats_new.html", {})

# --- Superuser Dashboard ---

@app.get("/superuser/login", response_class=HTMLResponse)
async def superuser_login_page(request: Request):
    return templates.TemplateResponse(request, "superuser_login.html", {"error": None})


@app.post("/superuser/login", response_class=HTMLResponse)
async def superuser_login_post(
    request: Request,
    username: str = Form(...),
    password: str = Form(...)
):
    expected_password = os.getenv("SUPERADMIN_PASSWORD")
    
    # Ensure SUPERADMIN_PASSWORD is set in environment and matches
    if expected_password and username == "admin" and password == expected_password:
        request.session["is_superuser"] = True
        return RedirectResponse(url="/superuser", status_code=303)
    return templates.TemplateResponse(
        request, "superuser_login.html", {"error": "Invalid credentials"}
    )


@app.get("/superuser", response_class=HTMLResponse)
async def superuser_dashboard(
    request: Request,
    db: Session = Depends(get_db),
    page: int = 1,
    per_page: int = 25,
    unique: bool = False,
):
    if not request.session.get("is_superuser"):
        return RedirectResponse(url="/superuser/login", status_code=303)

    all_logs = safe_execute(db, lambda: db.query(UploadLog).order_by(desc(UploadLog.uploaded_at)).all()) or []

    if unique:
        # Keep only the latest entry per (school_name, exam_year, class_level) combination
        seen = {}
        for log in all_logs:
            key = (log.school_name, log.exam_year, log.class_level)
            if key not in seen:
                seen[key] = log
        all_logs = list(seen.values())
        # Re-sort after dedup (order was preserved from DB query, so already newest-first)
        all_logs.sort(key=lambda l: l.uploaded_at or 0, reverse=True)

    total_records = len(all_logs)

    if per_page == 0:
        # Show all records
        logs = all_logs
        total_pages = 1
        page = 1
    else:
        total_pages = max(1, (total_records + per_page - 1) // per_page)
        page = max(1, min(page, total_pages))
        offset = (page - 1) * per_page
        logs = all_logs[offset: offset + per_page]

    return templates.TemplateResponse(request, "superuser.html", {
        "logs": logs,
        "page": page,
        "per_page": per_page,
        "total_pages": total_pages,
        "total_records": total_records,
        "unique": unique,
    })

@app.get("/superuser/contact_submissions", response_class=HTMLResponse)
async def superuser_contact_submissions(request: Request, db: Session = Depends(get_db)):
    if not request.session.get("is_superuser"):
        return RedirectResponse(url="/superuser/login", status_code=303)
    messages = safe_execute(db, lambda: db.query(ContactMessage).order_by(desc(ContactMessage.submitted_at)).all())
    return templates.TemplateResponse(request, "superuser_contacts.html", {"messages": messages})

@app.get("/superuser/maintenance", response_class=HTMLResponse)
async def superuser_maintenance(request: Request):
    if not request.session.get("is_superuser"):
        return RedirectResponse(url="/superuser/login", status_code=303)
    return templates.TemplateResponse(request, "superuser_maintenance.html", {})

@app.get("/superuser/logout")
async def superuser_logout(request: Request):
    request.session.pop("is_superuser", None)
    return RedirectResponse(url="/superuser/login", status_code=303)


# ---------------------------------------------------------------------------
# Maintenance Mode API (Super Admin only)
# ---------------------------------------------------------------------------

@app.get("/api/superuser/maintenance")
async def get_maintenance_settings(request: Request, db: Session = Depends(get_db)):
    if not request.session.get("is_superuser"):
        return JSONResponse({"error": "Unauthorized"}, status_code=403)
    rows = safe_execute(db, lambda: db.query(MaintenanceSettings).all()) or []
    settings = []
    for r in rows:
        settings.append({
            "page_key": r.page_key,
            "is_enabled": r.is_enabled,
            "message": r.message or "",
            "banner_enabled": r.banner_enabled,
            "banner_message": r.banner_message or "",
            "scheduled_start": r.scheduled_start.isoformat() if r.scheduled_start else None,
            "scheduled_end": r.scheduled_end.isoformat() if r.scheduled_end else None,
            "updated_at": r.updated_at.isoformat() if r.updated_at else None,
            "updated_by": r.updated_by or "",
        })
    audit = safe_execute(db, lambda: db.query(MaintenanceAuditLog).order_by(desc(MaintenanceAuditLog.timestamp)).limit(25).all()) or []
    audit_list = [{
        "page_key": a.page_key,
        "action": a.action,
        "changed_by": a.changed_by or "Super Admin",
        "timestamp": a.timestamp.strftime("%Y-%m-%d %H:%M:%S") if a.timestamp else "",
    } for a in audit]
    return JSONResponse({"settings": settings, "audit_logs": audit_list})


@app.post("/api/superuser/maintenance")
async def update_maintenance_settings(request: Request, db: Session = Depends(get_db)):
    if not request.session.get("is_superuser"):
        return JSONResponse({"error": "Unauthorized"}, status_code=403)
    body = await request.json()
    items = body.get("settings", [])
    ist_now = datetime.utcnow() + timedelta(hours=5, minutes=30)
    for item in items:
        pk = item.get("page_key")
        if not pk:
            continue
        row = db.query(MaintenanceSettings).filter(MaintenanceSettings.page_key == pk).first()
        was_enabled = row.is_enabled if row else False
        if not row:
            row = MaintenanceSettings(page_key=pk)
            db.add(row)
        row.is_enabled = bool(item.get("is_enabled", False))
        row.message = item.get("message", "") or ""
        row.banner_enabled = bool(item.get("banner_enabled", False))
        row.banner_message = item.get("banner_message", "") or ""
        sched_start = item.get("scheduled_start")
        sched_end = item.get("scheduled_end")
        row.scheduled_start = datetime.fromisoformat(sched_start) if sched_start else None
        row.scheduled_end = datetime.fromisoformat(sched_end) if sched_end else None
        row.updated_at = ist_now
        row.updated_by = "Super Admin"
        # Audit log
        new_state = "ENABLED" if row.is_enabled else "DISABLED"
        if was_enabled != row.is_enabled:
            audit = MaintenanceAuditLog(
                page_key=pk,
                action=f"Maintenance {new_state}",
                changed_by="Super Admin",
                timestamp=ist_now,
            )
            db.add(audit)
    try:
        db.commit()
        _invalidate_maint_cache()
        return JSONResponse({"success": True})
    except Exception as e:
        db.rollback()
        return JSONResponse({"error": str(e)}, status_code=500)
