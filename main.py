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
    aggregate_shift_data,
    aggregate_stream_wise,
    aggregate_subject_wise,
    get_90_plus_students,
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
from database import Base, engine, get_db, init_db, safe_execute
from models import SchoolInfo, Student, UploadLog, ContactMessage
from sqlalchemy import desc
from datetime import datetime, timedelta

try:
    from core.parser import parse_cbse_file_content
except ModuleNotFoundError:
    from parser import parse_cbse_file_content

# ---------------------------------------------------------------------------
# App Setup
# ---------------------------------------------------------------------------

app = FastAPI(title="KVS CBSE Result Analyser", version="2.0.0")

user_data = {}  # {session_id: {CLASS_X: [...], CLASS_XII: [...], 'meta': {school_name, exam_year}}}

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
    master_rows = safe_execute(db, lambda: db.query(Student).filter(Student.class_level == class_level).all())
    if master_rows:
        master_map = {s.roll_no: s for s in master_rows}
        for s in data:
            roll = s.get("roll_no")
            if roll in master_map:
                m = master_map[roll]
                if m.section: s["section"] = m.section
                if m.shift: s["shift"] = m.shift
                if m.stream: s["stream"] = m.stream
                if m.gender: s["gender"] = m.gender
                if m.name: s["name"] = m.name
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
    student_count = safe_execute(db, lambda: db.query(Student).count())
    meta = _get_meta(request)
    return templates.TemplateResponse(
        request,
        "index.html",
        {
            "school": school,
            "has_x": has_x,
            "has_xii": has_xii,
            "student_count": student_count,
            "school_name": meta.get('school_name', ''),
            "exam_year": meta.get('exam_year', ''),
        },
    )




@app.get("/upload", response_class=HTMLResponse)
async def upload_page(request: Request, db: Session = Depends(get_db)):
    session_id = request.session.get("session_id")
    user_session_data = user_data.get(session_id, {})
    has_x = "CLASS_X" in user_session_data
    has_xii = "CLASS_XII" in user_session_data
    return templates.TemplateResponse(request, "upload.html", {"has_x": has_x, "has_xii": has_xii})


# Combined Analysis (both classes on one page) — must be before {class_level} routes

@app.get('/analysis/combined', response_class=HTMLResponse)
async def combined_analysis_page(request: Request, db: Session = Depends(get_db)):
    school = safe_execute(db, lambda: db.query(SchoolInfo).filter(SchoolInfo.id == 1).first())
    school_name = school.kv_name if school else 'Unknown KV'

    result = {'no_data': True, 'school_name': school_name}
    meta = _get_meta(request)
    result['exam_year'] = meta.get('exam_year', '')
    result['school_name'] = meta.get('school_name', school_name)

    for cls in ('CLASS_X', 'CLASS_XII'):
        calculated = _get_calculated(request, db, cls)
        if calculated:
            result['no_data'] = False
            kv_agg = aggregate_kv_data(calculated, result['school_name'])
            key = 'x' if cls == 'CLASS_X' else 'xii'
            result[f'{key}_summary'] = kv_agg['school_summary']
            result[f'{key}_grade_dist'] = kv_agg['grade_distribution']
            result[f'{key}_gender'] = kv_agg['gender_breakdown']
            result[f'{key}_has_ai'] = kv_agg.get('has_ai', False)
            if cls == 'CLASS_XII':
                result['xii_streams'] = aggregate_stream_wise(calculated)

    try:
        _tpl = templates.env.get_template('combined.html')
        # templates.TemplateResponse does lots of Starlette magical context injection
        # so we inject request into context explicitly to test rendering.
        result['request'] = request
        _rendered = _tpl.render(result)
        return HTMLResponse(_rendered)
    except Exception as e:
        import traceback
        return HTMLResponse(f"<pre>{traceback.format_exc()}</pre>", status_code=500)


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
        toppers = get_overall_toppers(calculated, limit=10)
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
            "toppers": toppers,
            "total_students": len(calculated),
            "streams": stream_agg,
            "school_name": actual_school_name,
            "exam_year": meta.get('exam_year', ''),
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
                results.append({
                    "roll_no": student.get("roll_no"),
                    "name": student.get("name"),
                    "category": "Boys" if str(student.get("gender", "")).upper() in ("M", "BOY", "MALE") else "Girls",
                    "marks": sub.get("marks", ""),
                    "grade": sub.get("grade", ""),
                    "status": student.get("result_status", "")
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
    students_90 = get_90_plus_students(calculated) if calculated else []
    return templates.TemplateResponse(
        request,
        "ninety_plus.html",
        {
            "class_level": class_level,
            "class_label": "Class X" if class_level == "CLASS_X" else "Class XII",
            "students": students_90,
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
            },
        )
    except Exception as e:
        import traceback
        return HTMLResponse(f"<pre>{traceback.format_exc()}</pre>", status_code=500)


# --- Upload CBSE Result File ---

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
    has_class_data = "CLASS_X" in user_data[session_id] or "CLASS_XII" in user_data[session_id]
    
    if has_class_data and existing_school_code and new_school_code:
        if str(existing_school_code).strip() != str(new_school_code).strip():
            existing_school_name = existing_meta.get('school_name', 'Unknown KV')
            new_school_name = metadata.get('school_name', 'Unknown KV')
            error_msg = f"School mismatch! Uploaded file belongs to '{new_school_name}' (Code: {new_school_code}), " \
                        f"but session contains data for '{existing_school_name}' (Code: {existing_school_code}). " \
                        f"Either upload files of the same school or delete existing data first."
            return JSONResponse({"error": error_msg}, status_code=400)

    user_data[session_id][effective_class_level] = calculated
    # Store metadata (school_name, exam_year) in session
    user_data[session_id]['meta'] = {
        'school_name': metadata.get('school_name', ''),
        'exam_year': metadata.get('exam_year', ''),
        'school_code': metadata.get('school_code', ''),
    }

    try:
        ist_time = datetime.utcnow() + timedelta(hours=5, minutes=30)
        new_log = UploadLog(
            school_name=metadata.get('school_name', 'Unknown'),
            exam_year=metadata.get('exam_year', 'Unknown'),
            class_level=effective_class_level,
            uploaded_at=ist_time
        )
        db.add(new_log)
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
    toppers = get_overall_toppers(calculated, limit=10)
    return JSONResponse(
        {
            "summary": kv_agg["school_summary"],
            "grade_distribution": kv_agg["grade_distribution"],
            "gender_breakdown": kv_agg["gender_breakdown"],
            "sections": section_agg,
            "toppers": toppers,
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
        
        # Inject metrics into base calc dynamically
        for base_stu in calc:
             matching = next((s for s in c_tmp if s['roll_no'] == base_stu['roll_no']), None)
             if matching:
                 if 'export_modes' not in base_stu: base_stu['export_modes'] = {}
                 base_stu['export_modes'][m_label] = {
                     'total': matching.get('total_marks', 0),
                     'pct': matching.get('percentage', 0),
                     'pi': matching.get('pi_value', 0)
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

    subject_toppers = get_subject_toppers(calc, class_level, {}, {})
    students_90 = get_90_plus_students(calc)
    students_a1 = get_all_a1_students(calc, class_level)
    students_a1_main = get_a1_main_students(calc, class_level)
    students_a1_best5 = get_a1_best5_students(calc, class_level)
    failure_analysis_data = get_failure_analysis(calc, class_level)
    teacher_data = {}

    return {
        "students": calc,
        "kv_summary": kv_summary,
        "kv_summary_rows": kv_summary_rows,
        "subject_summary": {class_level: subject_summary},
        "stream_summary": stream_summary,
        "toppers_summary": toppers_summary,
        "subject_toppers": subject_toppers,
        "students_90": students_90,
        "students_a1": students_a1,
        "students_a1_main": students_a1_main,
        "students_a1_best5": students_a1_best5,
        "failure_analysis_data": failure_analysis_data,
        "teacher_data": teacher_data,
        "main_class": class_level,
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
        toppers_data=data["toppers_summary"],
        sub_toppers_data=data["subject_toppers"],
        students_90=data["students_90"],
        students_a1=data["students_a1"],
        students_a1_main=data["students_a1_main"],
        students_a1_best5=data["students_a1_best5"],
        failure_analysis_data=data["failure_analysis_data"],
        shift_label=None,
        teacher_data=data["teacher_data"],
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

# --- About & Contact ---

@app.get("/contact", response_class=HTMLResponse)
async def contact_page(request: Request):
    return templates.TemplateResponse(request, "contact.html", {})

@app.post("/contact", response_class=HTMLResponse)
async def submit_contact(
    request: Request,
    name: str = Form(...),
    email: str = Form(...),
    message: str = Form(...),
    phone: Optional[str] = Form(None),
    db: Session = Depends(get_db)
):
    try:
        new_msg = ContactMessage(
            name=name,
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

@app.get('/report/{class_level}', response_class=HTMLResponse)
async def full_report_page(request: Request, class_level: str, db: Session = Depends(get_db)):
    if class_level not in ('CLASS_X', 'CLASS_XII'):
        raise HTTPException(404)
    data = _get_export_data(request, db, class_level)
    if not data:
        return templates.TemplateResponse(request, 'report.html', {'no_data': True, 'class_level': class_level, 'class_label': 'Class X' if class_level == 'CLASS_X' else 'Class XII'})

    calculated = data['students']
    subject_toppers = data.get('subject_toppers', [])
    meta = _get_meta(request)

    return templates.TemplateResponse(request, 'report.html', {
        'class_level': class_level,
        'class_label': 'Class X' if class_level == 'CLASS_X' else 'Class XII',
        'no_data': False,
        'school_name': meta.get('school_name', 'Unknown KV'),
        'summary': data.get('kv_summary', {}).get('school_summary', {}),
        'grade_dist': data.get('kv_summary', {}).get('grade_distribution', {}),
        'gender': data.get('kv_summary', {}).get('gender_breakdown', {}),
        'subject_summary': data.get('subject_summary', {}).get(class_level, {}),
        'toppers': data.get('toppers_summary', []),
        'subject_toppers': subject_toppers,
        'failures': data.get('failure_analysis_data', []),
        'students_90': data.get('students_90', []),
        'students_a1': data.get('students_a1', []),
        'streams': data.get('stream_summary', {}),
        'exam_year': meta.get('exam_year', ''),
    })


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
async def superuser_dashboard(request: Request, db: Session = Depends(get_db)):
    if not request.session.get("is_superuser"):
        return RedirectResponse(url="/superuser/login", status_code=303)
    logs = safe_execute(db, lambda: db.query(UploadLog).order_by(desc(UploadLog.uploaded_at)).all())
    return templates.TemplateResponse(request, "superuser.html", {"logs": logs})

@app.get("/superuser/contact_submissions", response_class=HTMLResponse)
async def superuser_contact_submissions(request: Request, db: Session = Depends(get_db)):
    if not request.session.get("is_superuser"):
        return RedirectResponse(url="/superuser/login", status_code=303)
    messages = safe_execute(db, lambda: db.query(ContactMessage).order_by(desc(ContactMessage.submitted_at)).all())
    return templates.TemplateResponse(request, "superuser_contacts.html", {"messages": messages})

@app.get("/superuser/logout")
async def superuser_logout(request: Request):
    request.session.pop("is_superuser", None)
    return RedirectResponse(url="/superuser/login", status_code=303)
