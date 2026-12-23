"""
KVS CBSE Result Analyser - Web Application
FastAPI backend with Jinja2 HTML templates and Bootstrap frontend.

LOCAL PROCESSING ARCHITECTURE
-----------------------------
CBSE result files are processed ON THE USER'S DEVICE. The browser runs the
application's own Python analysis code (``core/``) inside a Web Worker using
Pyodide, renders the analysis pages locally and keeps datasets in IndexedDB.

This server therefore never receives result files, student records or marks.
It serves the application shell and program files, and manages accounts,
approval and the KV / Regional Office master data. Requests that try to
upload files (multipart bodies) are rejected outright, except the
Superadmin's KV master-list CSV import.
"""

import hashlib
import hmac
import json
import os
import re
import secrets
from datetime import datetime, timedelta
from typing import Optional
from urllib.parse import quote, urlparse

import jinja2
import time as _time
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markupsafe import Markup
from sqlalchemy import desc, func, or_
from sqlalchemy.orm import Session
from starlette.middleware.sessions import SessionMiddleware

import auth
from core.subject_master import CBSE_2025_SUBJECTS, get_subject_name
from database import SessionLocal, get_db, init_db, safe_execute
from institutions import (
    CSV_HEADERS, export_kv_csv, import_kv_csv, kv_institution_dict, kv_public_dict, seed_regions,
)
from models import (
    AccountAuditLog, ContactMessage, KendriyaVidyalaya, MaintenanceAuditLog, MaintenanceSettings,
    PasswordReset, Region, UploadLog, User,
)

# ---------------------------------------------------------------------------
# App Setup
# ---------------------------------------------------------------------------

app = FastAPI(title="KVS CBSE Result Analyser", version="2.0.0")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

PYODIDE_VERSION = "0.28.3"
PYODIDE_BASE_URL = os.getenv("PYODIDE_BASE_URL", f"https://cdn.jsdelivr.net/pyodide/v{PYODIDE_VERSION}/full/")

# ---------------------------------------------------------------------------
# Maintenance Mode — In-Memory Cache
# ---------------------------------------------------------------------------
_maint_cache = {"data": None, "ts": 0}
_MAINT_CACHE_TTL = 10  # seconds

# Mapping of URL path prefixes -> stable page_keys
_ROUTE_PAGE_KEY_MAP = {
    "/upload": "upload",
    "/export": "export",
    "/setup": "advanced_analysis",
    "/contact": "contact_us",
    "/advanced-analysis": "advanced_analysis",
    "/analysis/CLASS_X": "class_x",
    "/analysis/CLASS_XII": "class_xii",
    "/kv/": "kv_library",
    "/ro": "regional",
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

    # Always allow: static files, superuser routes, favicon, engine files
    if (path.startswith("/static") or path.startswith("/superuser") or path.startswith("/api/superuser")
            or path == "/favicon.ico" or path.startswith("/engine/")):
        return await call_next(request)

    # Superuser session bypass
    if request.session.get("is_superuser"):
        return await call_next(request)

    try:
        settings = _load_maint_settings()
    except Exception:
        return await call_next(request)

    if not settings:
        return await call_next(request)

    g = settings.get("global", {})
    is_global = g.get("is_enabled", False)
    page_key = _get_page_key(path)
    page_setting = settings.get(page_key, {})
    is_page = page_setting.get("is_enabled", False) if page_key else False

    if is_global or is_page:
        message = g.get("message") if is_global else page_setting.get("message", "")
        sched_end = g.get("scheduled_end") if is_global else page_setting.get("scheduled_end")
        if path.startswith("/api/"):
            return JSONResponse(
                {"error": "Service under maintenance", "message": message or "Please try again later."},
                status_code=503,
            )
        _tpl = templates.env.get_template("maintenance.html")
        html = _tpl.render({"message": message, "scheduled_end": sched_end, "request": request})
        return HTMLResponse(html, status_code=503)

    return await call_next(request)


# ---------------------------------------------------------------------------
# Security & identity middleware
# ---------------------------------------------------------------------------

# The only endpoint that accepts an uploaded file: the Superadmin's KV master CSV.
_MULTIPART_ALLOWED = {"/superuser/institutions/import"}
_MAX_BODY_BYTES = 256 * 1024
_MAX_IMPORT_BYTES = 2 * 1024 * 1024
_UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

_CSP_BASE = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval' https://cdn.jsdelivr.net{extra_script}; "
    "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com; "
    "font-src 'self' data: https://cdn.jsdelivr.net https://fonts.gstatic.com; "
    "img-src 'self' data: blob:; "
    # Pages and the analysis worker may only talk to this site (accounts,
    # engine program files) and the Pyodide CDN (engine runtime download).
    "connect-src 'self' https://cdn.jsdelivr.net; "
    "worker-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'"
)
CSP_PAGE = _CSP_BASE.format(extra_script="")
# Pyodide's runtime needs dynamic code compilation inside the worker only.
CSP_WORKER = _CSP_BASE.format(extra_script=" 'unsafe-eval'")


def _origin_ok(request: Request) -> bool:
    origin = request.headers.get("origin")
    if not origin or origin == "null":
        return origin is None
    return urlparse(origin).netloc == request.headers.get("host", "")


@app.middleware("http")
async def security_middleware(request: Request, call_next):
    path = request.url.path
    method = request.method.upper()

    if method in _UNSAFE_METHODS:
        ctype = request.headers.get("content-type", "").lower()
        try:
            length = int(request.headers.get("content-length") or 0)
        except ValueError:
            length = 0
        if "multipart/form-data" in ctype and path not in _MULTIPART_ALLOWED:
            return JSONResponse({"error": "File uploads are not accepted by the server. "
                                          "Result files are processed on your device."}, status_code=415)
        limit = _MAX_IMPORT_BYTES if path in _MULTIPART_ALLOWED else _MAX_BODY_BYTES
        if length > limit:
            return JSONResponse({"error": "Request too large."}, status_code=413)
        if not _origin_ok(request):
            return JSONResponse({"error": "Cross-site request rejected."}, status_code=403)

    request.state.user = None
    if not path.startswith("/static") and request.session.get("uid"):
        db = SessionLocal()
        try:
            request.state.user = auth.load_current_user(request, db)
            if request.state.user is not None:
                # Detach a lightweight snapshot for templates
                u = request.state.user
                request.state.user = _user_snapshot(u)
        except Exception:
            request.state.user = None
        finally:
            db.close()

    # A temporary password set by the Superadmin must be changed before anything else is opened
    if (request.state.user and request.session.get("must_pw") and method == "GET"
            and not path.startswith(("/api/", "/engine/", "/account", "/logout", "/superuser"))):
        return RedirectResponse("/account", status_code=303)

    response = await call_next(request)
    response.headers["Content-Security-Policy"] = CSP_WORKER if path.endswith(".worker.js") else CSP_PAGE
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if not path.startswith("/static") and not path.startswith("/engine/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


def _user_snapshot(u):
    kv = u.kv
    region = kv.region if (u.role == auth.ROLE_KV and kv) else u.region
    return {
        "id": u.id, "role": u.role, "name": u.name, "designation": u.designation, "email": u.email,
        "scope": auth.user_scope(u),
        "kv": kv_institution_dict(kv) if kv else None,
        "region": {"id": region.id, "code": region.code, "name": region.name} if region else None,
    }


# Session cookie signing secret. Never fall back to a publicly known value:
# without JWT_SECRET_KEY a random per-process secret is used (sessions reset on restart).
session_secret = os.getenv("JWT_SECRET_KEY") or secrets.token_urlsafe(48)
app.add_middleware(
    SessionMiddleware, secret_key=session_secret, same_site="lax",
    https_only=os.getenv("SESSION_HTTPS_ONLY", "0") == "1", max_age=60 * 60 * 12,
)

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


def script_json(value):
    """JSON safe for embedding inside <script> (escapes <, >, &, quotes)."""
    s = json.dumps(value, default=str)
    s = s.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026").replace("'", "\\u0027")
    return Markup(s)


_jinja_env = jinja2.Environment(
    loader=jinja2.FileSystemLoader(os.path.join(BASE_DIR, "templates")),
    autoescape=jinja2.select_autoescape(),
    cache_size=0,
)
_jinja_env.filters['format_number'] = format_number
_jinja_env.filters['tojson'] = lambda v: json.dumps(v, default=str)
_jinja_env.filters['script_json'] = script_json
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


# ---------------------------------------------------------------------------
# Local engine bundle: the application's own Python analysis code and the
# templates it renders, delivered to the browser so analysis runs on-device.
# ---------------------------------------------------------------------------

_ENGINE_TEMPLATES = [
    "index.html", "upload.html", "export.html", "advanced_analysis.html", "analysis.html",
    "subjects.html", "shifts.html", "sections.html", "streams.html", "failures.html",
    "subject_toppers.html", "ninety_plus.html", "a1_students.html", "student_list.html",
    "teacher_analysis.html", "base.html",
]


def _build_engine_bundle():
    files = {}
    core_dir = os.path.join(BASE_DIR, "core")
    for fn in sorted(os.listdir(core_dir)):
        if fn.endswith(".py"):
            with open(os.path.join(core_dir, fn), encoding="utf-8") as fh:
                files[f"core/{fn}"] = fh.read()
    tdir = os.path.join(BASE_DIR, "templates")
    for fn in _ENGINE_TEMPLATES:
        with open(os.path.join(tdir, fn), encoding="utf-8") as fh:
            files[f"templates/{fn}"] = fh.read()
    local_dir = os.path.join(tdir, "local")
    if os.path.isdir(local_dir):
        for fn in sorted(os.listdir(local_dir)):
            if fn.endswith(".html"):
                with open(os.path.join(local_dir, fn), encoding="utf-8") as fh:
                    files[f"templates/local/{fn}"] = fh.read()
    digest = hashlib.sha256()
    for k in sorted(files):
        digest.update(k.encode())
        digest.update(files[k].encode("utf-8"))
    static_digest = hashlib.sha256()
    js_dir = os.path.join(BASE_DIR, "static", "js")
    js_files = sorted(f"js/{fn}" for fn in os.listdir(js_dir) if fn.endswith(".js")) if os.path.isdir(js_dir) else []
    for rel in js_files + ["css/styles.css"]:
        p = os.path.join(BASE_DIR, "static", rel)
        if os.path.exists(p):
            with open(p, "rb") as fh:
                static_digest.update(fh.read())
    version = digest.hexdigest()[:16]
    body = json.dumps({"version": version, "files": files}).encode("utf-8")
    return version, static_digest.hexdigest()[:12], body


ENGINE_VERSION, STATIC_VERSION, _ENGINE_BODY = _build_engine_bundle()


def _client_config(request: Request):
    user = getattr(request.state, "user", None)
    return {
        "scope": user["scope"] if user else "guest",
        "role": user["role"] if user else "GUEST",
        "userName": user["name"] if user else "",
        "kv": user["kv"] if user else None,
        "region": user["region"] if user else None,
        "engineVersion": ENGINE_VERSION,
        "bundleUrl": f"/engine/bundle.json?v={ENGINE_VERSION}",
        "workerUrl": f"/static/js/engine.worker.js?v={STATIC_VERSION}",
        "pyodideBase": PYODIDE_BASE_URL,
        "wheelsBase": "/static/vendor/wheels/",
    }


_jinja_env.globals['client_config'] = _client_config
_jinja_env.globals['static_version'] = STATIC_VERSION
templates = Jinja2Templates(env=_jinja_env)


@app.get("/engine/bundle.json")
async def engine_bundle(v: str = ""):
    headers = {"Cache-Control": "public, max-age=31536000, immutable" if v == ENGINE_VERSION else "no-cache"}
    return Response(_ENGINE_BODY, media_type="application/json", headers=headers)


@app.on_event("startup")
def on_startup():
    init_db()
    db = SessionLocal()
    try:
        seed_regions(db)
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Identity helpers
# ---------------------------------------------------------------------------

def _user(request: Request):
    return getattr(request.state, "user", None)


def _role(request: Request) -> str:
    u = _user(request)
    return u["role"] if u else "GUEST"


def _login_redirect(request: Request, reason: str):
    nxt = request.url.path + (("?" + request.url.query) if request.url.query else "")
    return RedirectResponse(f"/login?next={quote(nxt)}&reason={reason}", status_code=303)


def _forbidden_page(request: Request, title: str, message: str, status_code=403):
    return templates.TemplateResponse(request, "message.html", {
        "page_title": title, "message": message, "icon": "bi-shield-lock",
    }, status_code=status_code)


def _api_forbidden(message="Not authorised for this resource."):
    return JSONResponse({"error": message}, status_code=403)


def _require_role(request: Request, role: str, reason: str):
    """For HTML routes: returns a Response when access must be denied, else None."""
    r = _role(request)
    if r == role:
        return None
    if r == "GUEST":
        return _login_redirect(request, reason)
    label = "Kendriya Vidyalaya" if role == auth.ROLE_KV else "Regional Office"
    return _forbidden_page(request, "Access restricted",
                           f"This section is available only to approved {label} accounts.")


# ---------------------------------------------------------------------------
# PAGE ROUTES — single-year analysis (rendered on the device)
# ---------------------------------------------------------------------------

_LOCAL_TITLES = {
    "/": "Dashboard", "/upload": "Upload Data", "/export": "Export Reports",
    "/advanced-analysis": "Advanced Analysis",
}
_CLASS_SUBPAGES = {
    "": "Analysis", "subjects": "Subject Analysis", "shifts": "Shift Analysis",
    "sections": "Section Analysis", "streams": "Stream Analysis", "failures": "Failure Analysis",
    "toppers/subjects": "Subject Toppers", "toppers/ninety": "90%+ Achievers",
    "toppers/a1": "A1 Students", "students": "Student List", "teachers": "Teacher Analysis",
}


def _single_year_shell(request: Request, title: str):
    # Regional Office accounts work with institutional aggregates only and
    # are not given student-level analysis pages.
    if _role(request) == auth.ROLE_RO:
        return RedirectResponse("/ro?notice=student-level", status_code=303)
    return templates.TemplateResponse(request, "local_page.html", {"page_title": title})


@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request):
    return _single_year_shell(request, _LOCAL_TITLES["/"])


@app.get("/upload", response_class=HTMLResponse)
async def upload_page(request: Request):
    return _single_year_shell(request, _LOCAL_TITLES["/upload"])


@app.get("/export", response_class=HTMLResponse)
async def export_page(request: Request):
    return _single_year_shell(request, _LOCAL_TITLES["/export"])


@app.get("/advanced-analysis", response_class=HTMLResponse)
async def manage_page(request: Request):
    return _single_year_shell(request, _LOCAL_TITLES["/advanced-analysis"])


@app.get("/setup", response_class=HTMLResponse)
async def setup_page(request: Request):
    """Guided setup: result, sections, teachers, reports. Works on the data in the browser (static/js/setup.js)."""
    if _role(request) == auth.ROLE_RO:
        return RedirectResponse("/ro?notice=student-level", status_code=303)
    return templates.TemplateResponse(request, "setup.html", {"page_title": "Guided Setup",
                                                              "subject_names": CBSE_2025_SUBJECTS})


@app.get("/my-data", response_class=HTMLResponse)
async def my_data_page(request: Request):
    """What this browser stores for the user: backup, restore and removal (static/js/my-data.js)."""
    return templates.TemplateResponse(request, "my_data.html", {"page_title": "My Data"})


@app.get("/analysis/{class_level}", response_class=HTMLResponse)
async def analysis_page(request: Request, class_level: str):
    if class_level not in ("CLASS_X", "CLASS_XII"):
        raise HTTPException(404, "Invalid class level")
    label = "Class X" if class_level == "CLASS_X" else "Class XII"
    return _single_year_shell(request, f"{label} Analysis")


@app.get("/analysis/{class_level}/{sub:path}", response_class=HTMLResponse)
async def analysis_subpage(request: Request, class_level: str, sub: str):
    if class_level not in ("CLASS_X", "CLASS_XII") or sub not in _CLASS_SUBPAGES:
        raise HTTPException(404)
    label = "Class X" if class_level == "CLASS_X" else "Class XII"
    return _single_year_shell(request, f"{_CLASS_SUBPAGES[sub]} — {label}")


# Former server-side processing endpoints. Result data is no longer accepted
# by the server; these answer explicitly so stale clients fail safely.
_REMOVED_MSG = ("Result files and student data are processed on your device and are never "
                "uploaded to the server. Please reload the page.")


@app.api_route("/api/upload/result", methods=["POST"])
@app.api_route("/api/analysis/{rest:path}", methods=["GET", "POST"])
@app.api_route("/api/export/{rest:path}", methods=["GET"])
@app.api_route("/api/export_combined", methods=["GET"])
@app.api_route("/api/advanced-analysis/{rest:path}", methods=["GET", "POST"])
@app.api_route("/api/delete/{rest:path}", methods=["POST"])
async def removed_server_processing(request: Request, rest: str = ""):
    return JSONResponse({"error": _REMOVED_MSG}, status_code=410)


# ---------------------------------------------------------------------------
# Usage log (institution-level metadata only: school name, exam year, class)
# ---------------------------------------------------------------------------

UPLOAD_LOG_DEDUPE_MINUTES = 30


@app.post("/api/usage/upload-log")
async def usage_upload_log(request: Request, db: Session = Depends(get_db)):
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid request"}, status_code=400)
    if not isinstance(body, dict) or set(body) - {"school_name", "exam_year", "class_level"}:
        return JSONResponse({"error": "Only school name, exam year and class are accepted."}, status_code=400)
    school = str(body.get("school_name") or "Unknown")[:255]
    year = str(body.get("exam_year") or "Unknown")[:10]
    cls = body.get("class_level")
    if cls not in ("CLASS_X", "CLASS_XII") or not re.fullmatch(r"\d{4}|Unknown", year):
        return JSONResponse({"error": "Invalid values"}, status_code=400)
    try:
        ist_time = datetime.utcnow() + timedelta(hours=5, minutes=30)
        dup = db.query(UploadLog.id).filter(
            UploadLog.school_name == school, UploadLog.exam_year == year, UploadLog.class_level == cls,
            UploadLog.uploaded_at >= ist_time - timedelta(minutes=UPLOAD_LOG_DEDUPE_MINUTES),
        ).first()
        if not dup:
            db.add(UploadLog(school_name=school, exam_year=year, class_level=cls, uploaded_at=ist_time))
            db.commit()
    except Exception:
        db.rollback()
    return JSONResponse({"success": True})


# ---------------------------------------------------------------------------
# Authentication: login, registration, account
# ---------------------------------------------------------------------------

_REASONS = {
    "kv": "Results Library and Historical Comparison are available to approved Kendriya Vidyalaya accounts.",
    "ro": "Regional analysis is available to approved Regional Office accounts.",
}


def _safe_next(nxt: Optional[str]) -> str:
    if nxt and nxt.startswith("/") and not nxt.startswith("//") and "\\" not in nxt:
        return nxt
    return ""


def _home_for(role: str) -> str:
    return "/ro" if role == auth.ROLE_RO else ("/kv/library" if role == auth.ROLE_KV else "/")


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request, next: str = "", reason: str = "", registered: str = ""):
    if _user(request):
        return RedirectResponse(_safe_next(next) or _home_for(_role(request)), status_code=303)
    return templates.TemplateResponse(request, "login.html", {
        "page_title": "Login", "next": _safe_next(next), "reason": _REASONS.get(reason, ""),
        "registered": registered == "1", "error": None, "email": "",
    })


@app.post("/login", response_class=HTMLResponse)
async def login_post(request: Request, email: str = Form(""), password: str = Form(""),
                     next: str = Form(""), db: Session = Depends(get_db)):
    email_n = auth.normalize_email(email)
    ctx = {"page_title": "Login", "next": _safe_next(next), "reason": "", "registered": False,
           "email": email_n, "error": None}
    ip = auth.client_ip(request)
    if auth.login_ip_limiter.is_limited(ip) or auth.login_email_limiter.is_limited(email_n):
        ctx["error"] = "Too many failed login attempts. Please wait 15 minutes and try again."
        return templates.TemplateResponse(request, "login.html", ctx, status_code=429)
    user = db.query(User).filter(User.email == email_n).first() if email_n else None
    if not user:
        auth.burn_password_check(password)
    if not user or not auth.verify_password(password, user.password_hash):
        auth.login_ip_limiter.hit(ip)
        auth.login_email_limiter.hit(email_n)
        ctx["error"] = "Invalid e-mail or password."
        return templates.TemplateResponse(request, "login.html", ctx, status_code=401)
    if user.status != auth.STATUS_APPROVED:
        ctx["error"] = {
            auth.STATUS_PENDING: "Your registration is awaiting approval by the Superadmin. "
                                 "You will be able to log in once it is approved.",
            auth.STATUS_REJECTED: "Your registration was not approved."
                                  + (f" Reason: {user.rejection_reason}" if user.rejection_reason else ""),
            auth.STATUS_SUSPENDED: "This account has been suspended. Please contact the Superadmin.",
        }.get(user.status, "This account cannot log in.")
        return templates.TemplateResponse(request, "login.html", ctx, status_code=403)
    auth.login_email_limiter.reset(email_n)
    user.last_login_at = datetime.utcnow() + timedelta(hours=5, minutes=30)
    _close_requests(db, user.id)        # remembered the password after all
    db.commit()                         # one commit: an open update would lock a SQLite database for the next login
    auth.login_session(request, user)
    if db.query(PasswordReset).filter(PasswordReset.user_id == user.id, PasswordReset.kind == "TEMP",
                                      PasswordReset.used_at.is_(None)).first():
        request.session["must_pw"] = True
        return RedirectResponse("/account", status_code=303)
    return RedirectResponse(ctx["next"] or _home_for(user.role), status_code=303)


@app.api_route("/logout", methods=["GET", "POST"])
async def logout(request: Request):
    auth.logout_session(request)
    return RedirectResponse("/login", status_code=303)


@app.get("/register", response_class=HTMLResponse)
async def register_page(request: Request, tab: str = "kv", db: Session = Depends(get_db)):
    if _user(request):
        return RedirectResponse(_home_for(_role(request)), status_code=303)
    regions = db.query(Region).filter(Region.is_active.is_(True)).order_by(Region.name).all()
    return templates.TemplateResponse(request, "register.html", {
        "page_title": "Register", "regions": regions, "tab": "ro" if tab == "ro" else "kv",
        "errors": {}, "form": {}, "submitted": False,
    })


@app.post("/register", response_class=HTMLResponse)
async def register_post(request: Request, db: Session = Depends(get_db)):
    form = dict(await request.form())
    role = auth.ROLE_RO if form.get("role") == "RO" else (auth.ROLE_KV if form.get("role") == "KV" else "")
    regions = db.query(Region).filter(Region.is_active.is_(True)).order_by(Region.name).all()
    ctx = {"page_title": "Register", "regions": regions, "tab": "ro" if role == auth.ROLE_RO else "kv",
           "errors": {}, "form": {k: v for k, v in form.items() if "password" not in k}, "submitted": False}
    if not auth.register_limiter.hit(f"ip:{auth.client_ip(request)}"):
        ctx["errors"] = {"form": "Too many registrations from this network. Please try again later."}
        return templates.TemplateResponse(request, "register.html", ctx, status_code=429)

    data = {k: (v.strip() if isinstance(v, str) and "password" not in k else v) for k, v in form.items()}
    kv = None
    region = None
    if role == auth.ROLE_KV and data.get("kv_id"):
        try:
            kv = db.query(KendriyaVidyalaya).filter(KendriyaVidyalaya.id == int(data["kv_id"]),
                                                    KendriyaVidyalaya.is_active.is_(True)).first()
        except ValueError:
            kv = None
        if not kv:
            data["kv_id"] = ""
    if data.get("region_id"):
        try:
            region = db.query(Region).filter(Region.id == int(data["region_id"])).first()
        except ValueError:
            region = None
        if not region:
            data["region_id"] = ""
    errors = auth.validate_registration(data, role)
    email = auth.normalize_email(data.get("email", ""))
    if "email" not in errors and db.query(User.id).filter(User.email == email).first():
        errors["email"] = "An account with this e-mail address already exists."
    if errors:
        ctx["errors"] = errors
        return templates.TemplateResponse(request, "register.html", ctx, status_code=400)

    user = User(
        role=role, status=auth.STATUS_PENDING, name=data["name"], designation=data["designation"],
        mobile=auth.normalize_mobile(data["mobile"]), email=email,
        password_hash=auth.hash_password(form.get("password", "")),
    )
    if role == auth.ROLE_KV:
        if kv:
            user.kv_id = kv.id
            user.region_id = kv.region_id
        else:
            user.claimed_kv_name = data.get("claimed_kv_name", "")[:255]
            user.claimed_kv_code = data.get("claimed_kv_code", "")[:20]
            user.region_id = region.id if region else None
    else:
        user.region_id = region.id
    db.add(user)
    db.commit()
    db.add(AccountAuditLog(user_id=user.id, action="REGISTERED", detail=f"{role} registration", actor=email))
    db.commit()
    ctx.update({"submitted": True, "form": {}})
    return templates.TemplateResponse(request, "register.html", ctx)


@app.get("/account", response_class=HTMLResponse)
async def account_page(request: Request):
    if not _user(request):
        return _login_redirect(request, "")
    return templates.TemplateResponse(request, "account.html", {
        "page_title": "My Account", "errors": {}, "changed": request.query_params.get("changed") == "1",
        "home": _home_for(_role(request)), "must_change": bool(request.session.get("must_pw"))})


# ---------------------------------------------------------------------------
# Password change and password help
# ---------------------------------------------------------------------------

def _ist_now():
    return datetime.utcnow() + timedelta(hours=5, minutes=30)


def _close_requests(db, user_id) -> int:
    return db.query(PasswordReset).filter(PasswordReset.user_id == user_id, PasswordReset.kind == "REQUEST",
                                          PasswordReset.used_at.is_(None)).update({"used_at": _ist_now()}, synchronize_session=False)


def _set_password(db, user, password, action, actor):
    """Store a new password, end every session and close all open password help."""
    user.password_hash = auth.hash_password(password)
    user.auth_version += 1
    db.query(PasswordReset).filter(PasswordReset.user_id == user.id, PasswordReset.used_at.is_(None)).update(
        {"used_at": _ist_now()}, synchronize_session=False)
    db.add(AccountAuditLog(user_id=user.id, action=action, detail=user.email, actor=actor[:100]))


def _new_password_errors(password, confirm) -> dict:
    errors = {}
    if auth.password_error(password):
        errors["password"] = auth.password_error(password)
    elif password != confirm:
        errors["password_confirm"] = "Passwords do not match."
    return errors


@app.post("/account/password", response_class=HTMLResponse)
async def account_password(request: Request, current_password: str = Form(""), password: str = Form(""),
                           password_confirm: str = Form(""), db: Session = Depends(get_db)):
    u = _user(request)
    if not u:
        return _login_redirect(request, "")
    user = db.query(User).filter(User.id == u["id"]).first()
    status, errors, key = 400, {}, f"uid:{user.id}"
    must_change = bool(request.session.get("must_pw"))      # has just logged in with a temporary password: not asked for it again
    if not must_change and auth.password_limiter.is_limited(key):
        status, errors = 429, {"current_password": "Too many wrong attempts. Please wait 15 minutes and try again."}
    elif not must_change and not auth.verify_password(current_password, user.password_hash):
        auth.password_limiter.hit(key)
        errors = {"current_password": "Current password is not correct."}
    else:
        errors = _new_password_errors(password, password_confirm)
        if not errors and auth.verify_password(password, user.password_hash):
            errors = {"password": "Choose a password that is different from the current one."}
    if errors:
        return templates.TemplateResponse(request, "account.html", {
            "page_title": "My Account", "errors": errors, "changed": False, "must_change": must_change}, status_code=status)
    _set_password(db, user, password, "PASSWORD_CHANGED", user.email)
    db.commit()
    auth.password_limiter.reset(key)
    request.session.pop("must_pw", None)
    auth.login_session(request, user)       # this browser stays logged in; other sessions end
    return RedirectResponse("/account?changed=1", status_code=303)


@app.get("/forgot-password", response_class=HTMLResponse)
async def forgot_password_page(request: Request):
    return templates.TemplateResponse(request, "forgot_password.html", {
        "page_title": "Forgot Password", "sent": False, "error": None})


@app.post("/forgot-password", response_class=HTMLResponse)
async def forgot_password_post(request: Request, email: str = Form(""), db: Session = Depends(get_db)):
    """Puts the account on the Superadmin's list. Nothing changes until the Superadmin gives a temporary password."""
    ctx = {"page_title": "Forgot Password", "sent": True, "error": None}
    email_n = auth.normalize_email(email)
    if not auth.valid_email(email_n):
        ctx.update(sent=False, error="Enter the e-mail address of your account.")
        return templates.TemplateResponse(request, "forgot_password.html", ctx, status_code=400)
    if not auth.reset_ip_limiter.hit(auth.client_ip(request)):
        ctx.update(sent=False, error="Too many requests from this network. Please try again after an hour.")
        return templates.TemplateResponse(request, "forgot_password.html", ctx, status_code=429)
    # The answer is always the same, so it does not reveal which addresses have an account.
    if auth.reset_email_limiter.hit(email_n):
        user = db.query(User).filter(User.email == email_n, User.status == auth.STATUS_APPROVED).first()
        if user and all(u.id != user.id for u, _ in _reset_requests(db)):
            db.add(PasswordReset(user_id=user.id, kind="REQUEST"))
            db.commit()
    return templates.TemplateResponse(request, "forgot_password.html", ctx)


@app.get("/features", response_class=HTMLResponse)
async def features_page(request: Request):
    return templates.TemplateResponse(request, "features.html", {"page_title": "KV & Regional Features"})


@app.get("/api/me")
async def api_me(request: Request):
    u = _user(request)
    if not u:
        return JSONResponse({"authenticated": False, "role": "GUEST", "scope": "guest"})
    return JSONResponse({"authenticated": True, **u})


@app.get("/api/public/regions")
async def api_public_regions(db: Session = Depends(get_db)):
    rows = db.query(Region).filter(Region.is_active.is_(True)).order_by(Region.name).all()
    return JSONResponse([{"id": r.id, "code": r.code, "name": r.name} for r in rows])


@app.get("/api/public/kvs")
async def api_public_kvs(region_id: int = 0, q: str = "", db: Session = Depends(get_db)):
    query = db.query(KendriyaVidyalaya).filter(KendriyaVidyalaya.is_active.is_(True))
    if region_id:
        query = query.filter(KendriyaVidyalaya.region_id == region_id)
    if q:
        like = f"%{q.strip()[:60]}%"
        query = query.filter(or_(KendriyaVidyalaya.name.ilike(like), KendriyaVidyalaya.kv_code.ilike(like)))
    rows = query.order_by(KendriyaVidyalaya.name).limit(2000).all()
    return JSONResponse([kv_public_dict(k) for k in rows])


# ---------------------------------------------------------------------------
# KV user area (data stays in the browser; the server only authorises)
# ---------------------------------------------------------------------------

@app.get("/kv/library", response_class=HTMLResponse)
async def kv_library_page(request: Request):
    denied = _require_role(request, auth.ROLE_KV, "kv")
    if denied:
        return denied
    return templates.TemplateResponse(request, "kv_library.html", {"page_title": "Results Library"})


@app.get("/kv/compare", response_class=HTMLResponse)
async def kv_compare_page(request: Request):
    denied = _require_role(request, auth.ROLE_KV, "kv")
    if denied:
        return denied
    return templates.TemplateResponse(request, "kv_compare.html", {"page_title": "Historical Comparison"})


@app.get("/api/kv/profile")
async def api_kv_profile(request: Request):
    u = _user(request)
    if not u or u["role"] != auth.ROLE_KV:
        return _api_forbidden()
    return JSONResponse({"kv": u["kv"], "region": u["region"]})


# ---------------------------------------------------------------------------
# Regional Office area
# ---------------------------------------------------------------------------

@app.get("/ro", response_class=HTMLResponse)
async def ro_dashboard_page(request: Request, notice: str = ""):
    denied = _require_role(request, auth.ROLE_RO, "ro")
    if denied:
        return denied
    return templates.TemplateResponse(request, "ro_dashboard.html", {
        "page_title": "Regional Analysis",
        "notice": "Student-level single-year analysis is not available to Regional Office accounts. "
                  "Regional analysis shows institutional aggregates only." if notice == "student-level" else "",
    })


@app.get("/ro/data", response_class=HTMLResponse)
async def ro_data_page(request: Request):
    denied = _require_role(request, auth.ROLE_RO, "ro")
    if denied:
        return denied
    return templates.TemplateResponse(request, "ro_data.html", {"page_title": "Regional Data"})


@app.get("/ro/reports", response_class=HTMLResponse)
async def ro_reports_page(request: Request):
    denied = _require_role(request, auth.ROLE_RO, "ro")
    if denied:
        return denied
    return templates.TemplateResponse(request, "ro_reports.html", {"page_title": "Result Reports"})


@app.get("/ro/history", response_class=HTMLResponse)
async def ro_history_page(request: Request):
    denied = _require_role(request, auth.ROLE_RO, "ro")
    if denied:
        return denied
    return templates.TemplateResponse(request, "ro_history.html", {"page_title": "Historical Comparison"})


@app.get("/api/ro/institutions")
async def api_ro_institutions(request: Request, db: Session = Depends(get_db)):
    """The KV master list of the authenticated RO's own region (authorisation source)."""
    u = _user(request)
    if not u or u["role"] != auth.ROLE_RO or not u.get("region"):
        return _api_forbidden()
    kvs = (db.query(KendriyaVidyalaya)
           .filter(KendriyaVidyalaya.region_id == u["region"]["id"], KendriyaVidyalaya.is_active.is_(True))
           .order_by(KendriyaVidyalaya.name).all())
    return JSONResponse({"region": u["region"], "kvs": [kv_institution_dict(k) for k in kvs]})


@app.get("/api/ro/school-code-directory")
async def api_ro_school_code_directory(request: Request, db: Session = Depends(get_db)):
    """CBSE school codes mapped to KVs in OTHER regions, so a misdirected file can be flagged."""
    u = _user(request)
    if not u or u["role"] != auth.ROLE_RO or not u.get("region"):
        return _api_forbidden()
    rows = (db.query(KendriyaVidyalaya.cbse_school_code, Region.name)
            .join(Region, Region.id == KendriyaVidyalaya.region_id)
            .filter(KendriyaVidyalaya.cbse_school_code.isnot(None),
                    KendriyaVidyalaya.region_id != u["region"]["id"]).all())
    return JSONResponse({code: region for code, region in rows})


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
            name=name[:255], designation=designation[:255], vidyalaya_name=vidyalaya_name[:255],
            email=email[:255], phone=(phone or "")[:50], message=message[:5000],
        )
        db.add(new_msg)
        db.commit()
        return templates.TemplateResponse(request, "contact.html", {"success": True})
    except Exception:
        db.rollback()
        return templates.TemplateResponse(request, "contact.html", {"error": "Failed to submit message."})


@app.get("/about", response_class=HTMLResponse)
async def about_page(request: Request):
    return templates.TemplateResponse(request, "about.html", {})


@app.get("/whats-new", response_class=HTMLResponse)
async def whats_new_page(request: Request):
    return templates.TemplateResponse(request, "whats_new.html", {})


# --- Superuser Dashboard ---

_superuser_limiter = auth.RateLimiter(max_events=10, window_seconds=15 * 60)


def _is_superuser(request: Request) -> bool:
    return bool(request.session.get("is_superuser"))


@app.get("/superuser/login", response_class=HTMLResponse)
async def superuser_login_page(request: Request):
    return templates.TemplateResponse(request, "superuser_login.html", {"error": None})


@app.post("/superuser/login", response_class=HTMLResponse)
async def superuser_login_post(
    request: Request,
    username: str = Form(...),
    password: str = Form(...)
):
    ip = auth.client_ip(request)
    if _superuser_limiter.is_limited(ip):
        return templates.TemplateResponse(request, "superuser_login.html",
                                          {"error": "Too many failed attempts. Try again later."}, status_code=429)
    expected_password = os.getenv("SUPERADMIN_PASSWORD")
    # Ensure SUPERADMIN_PASSWORD is set in environment and matches
    if (expected_password and hmac.compare_digest(username, "admin")
            and hmac.compare_digest(password.encode(), expected_password.encode())):
        auth.logout_session(request)
        request.session["is_superuser"] = True
        return RedirectResponse(url="/superuser", status_code=303)
    _superuser_limiter.hit(ip)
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
    if not _is_superuser(request):
        return RedirectResponse(url="/superuser/login", status_code=303)

    all_logs = safe_execute(db, lambda: db.query(UploadLog).order_by(desc(UploadLog.uploaded_at)).all()) or []

    if unique:
        seen = {}
        for log in all_logs:
            key = (log.school_name, log.exam_year, log.class_level)
            if key not in seen:
                seen[key] = log
        all_logs = list(seen.values())
        all_logs.sort(key=lambda l: l.uploaded_at or 0, reverse=True)

    total_records = len(all_logs)

    if per_page == 0:
        logs = all_logs
        total_pages = 1
        page = 1
    else:
        total_pages = max(1, (total_records + per_page - 1) // per_page)
        page = max(1, min(page, total_pages))
        offset = (page - 1) * per_page
        logs = all_logs[offset: offset + per_page]

    pending = db.query(func.count(User.id)).filter(User.status == auth.STATUS_PENDING).scalar() or 0
    pending += len(_reset_requests(db))
    return templates.TemplateResponse(request, "superuser.html", {
        "logs": logs,
        "page": page,
        "per_page": per_page,
        "total_pages": total_pages,
        "total_records": total_records,
        "unique": unique,
        "pending_accounts": pending,
        "su_active": "logs",
    })


@app.get("/superuser/contact_submissions", response_class=HTMLResponse)
async def superuser_contact_submissions(request: Request, db: Session = Depends(get_db)):
    if not _is_superuser(request):
        return RedirectResponse(url="/superuser/login", status_code=303)
    messages = safe_execute(db, lambda: db.query(ContactMessage).order_by(desc(ContactMessage.submitted_at)).all())
    return templates.TemplateResponse(request, "superuser_contacts.html", {"messages": messages,
                                                                            "su_active": "feedback"})


@app.get("/superuser/maintenance", response_class=HTMLResponse)
async def superuser_maintenance(request: Request):
    if not _is_superuser(request):
        return RedirectResponse(url="/superuser/login", status_code=303)
    return templates.TemplateResponse(request, "superuser_maintenance.html", {"su_active": "maintenance"})


@app.get("/superuser/logout")
async def superuser_logout(request: Request):
    request.session.pop("is_superuser", None)
    return RedirectResponse(url="/superuser/login", status_code=303)


# ---------------------------------------------------------------------------
# Superadmin — account management
# ---------------------------------------------------------------------------

def _audit(db, user_id, action, detail=""):
    db.add(AccountAuditLog(user_id=user_id, action=action, detail=detail[:2000], actor="Super Admin"))


def _reset_requests(db):
    """Approved accounts waiting for password help, oldest first: [(user, asked at)]."""
    rows = db.query(PasswordReset).filter(PasswordReset.kind == "REQUEST", PasswordReset.used_at.is_(None)) \
        .order_by(PasswordReset.created_at).limit(200).all()
    users = {u.id: u for u in db.query(User).filter(User.id.in_([r.user_id for r in rows]),
                                                    User.status == auth.STATUS_APPROVED)} if rows else {}
    first = {}
    for r in rows:
        if r.user_id in users:
            first.setdefault(r.user_id, (users[r.user_id], r.created_at))
    return list(first.values())


@app.post("/superuser/accounts/{user_id}/temporary-password")
async def superuser_temporary_password(request: Request, user_id: int, db: Session = Depends(get_db)):
    """New temporary password for the Superadmin to pass on. Shown once; the user must replace it at the next login."""
    if not _is_superuser(request):
        return _api_forbidden("Superadmin login required.")
    user = db.query(User).filter(User.id == user_id, User.status == auth.STATUS_APPROVED).first()
    if not user:
        return JSONResponse({"error": "Approved account not found."}, status_code=404)
    password = auth.temporary_password()
    _set_password(db, user, password, "TEMPORARY_PASSWORD", "Super Admin")
    db.add(PasswordReset(user_id=user.id, kind="TEMP"))
    db.commit()
    auth.login_email_limiter.reset(user.email)      # failed attempts with the forgotten password no longer count
    return JSONResponse({"password": password})


@app.get("/superuser/accounts", response_class=HTMLResponse)
async def superuser_accounts(request: Request, status: str = "PENDING", role: str = "", q: str = "",
                             msg: str = "", err: str = "", db: Session = Depends(get_db)):
    if not _is_superuser(request):
        return RedirectResponse(url="/superuser/login", status_code=303)
    query = db.query(User)
    if status in auth.STATUSES:
        query = query.filter(User.status == status)
    if role in (auth.ROLE_KV, auth.ROLE_RO):
        query = query.filter(User.role == role)
    if q:
        like = f"%{q.strip()[:80]}%"
        query = query.filter(or_(User.name.ilike(like), User.email.ilike(like), User.mobile.ilike(like),
                                 User.claimed_kv_name.ilike(like), User.claimed_kv_code.ilike(like)))
    users = query.order_by(desc(User.created_at)).limit(500).all()
    counts = dict(db.query(User.status, func.count(User.id)).group_by(User.status).all())
    regions = db.query(Region).order_by(Region.name).all()
    audit = db.query(AccountAuditLog).order_by(desc(AccountAuditLog.timestamp)).limit(30).all()
    return templates.TemplateResponse(request, "superuser_accounts.html", {
        "users": users, "status": status, "role": role, "q": q, "counts": counts, "regions": regions,
        "audit": audit, "msg": msg, "err": err, "su_active": "accounts", "reset_requests": _reset_requests(db),
    })


def _accounts_redirect(msg="", err="", status="PENDING"):
    return RedirectResponse(f"/superuser/accounts?status={quote(status)}&msg={quote(msg)}&err={quote(err)}",
                            status_code=303)


@app.post("/superuser/accounts/{user_id}/action")
async def superuser_account_action(request: Request, user_id: int, db: Session = Depends(get_db)):
    if not _is_superuser(request):
        return RedirectResponse(url="/superuser/login", status_code=303)
    form = dict(await request.form())
    action = form.get("action", "")
    back = form.get("back_status", "PENDING")
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        return _accounts_redirect(err="Account not found.", status=back)

    if action == "approve":
        if user.role == auth.ROLE_KV:
            kv_id = form.get("kv_id") or user.kv_id
            if form.get("create_kv") == "1":
                code = (user.claimed_kv_code or "").strip()
                if not code or not user.claimed_kv_name or not user.region_id:
                    return _accounts_redirect(err="Registration lacks KV name/code/region to create a master record.",
                                              status=back)
                existing = db.query(KendriyaVidyalaya).filter(func.lower(KendriyaVidyalaya.kv_code) == code.lower()).first()
                if existing:
                    return _accounts_redirect(err=f"KV Code {code} already exists in the master list; select it instead.",
                                              status=back)
                kv = KendriyaVidyalaya(kv_code=code, name=user.claimed_kv_name, region_id=user.region_id)
                db.add(kv)
                db.flush()
                kv_id = kv.id
                _audit(db, user.id, "KV_MASTER_CREATED", f"{code} {user.claimed_kv_name}")
            kv = db.query(KendriyaVidyalaya).filter(KendriyaVidyalaya.id == int(kv_id)).first() if kv_id else None
            if not kv:
                return _accounts_redirect(err="Select the KV master record before approving a KV account.",
                                          status=back)
            user.kv_id = kv.id
            user.region_id = kv.region_id
        elif user.role == auth.ROLE_RO and not user.region_id:
            return _accounts_redirect(err="RO account has no Regional Office.", status=back)
        user.status = auth.STATUS_APPROVED
        user.approved_at = datetime.utcnow() + timedelta(hours=5, minutes=30)
        user.rejection_reason = ""
        _audit(db, user.id, "APPROVED", user.email)
    elif action == "reject":
        user.status = auth.STATUS_REJECTED
        user.rejection_reason = (form.get("reason") or "").strip()[:500]
        user.auth_version += 1
        _audit(db, user.id, "REJECTED", user.rejection_reason)
    elif action == "suspend":
        user.status = auth.STATUS_SUSPENDED
        user.auth_version += 1  # ends active sessions
        _audit(db, user.id, "SUSPENDED", user.email)
    elif action == "reactivate":
        user.status = auth.STATUS_APPROVED
        _audit(db, user.id, "REACTIVATED", user.email)
    elif action == "ignore_request":
        _close_requests(db, user.id)
        _audit(db, user.id, "PASSWORD_REQUEST_IGNORED", user.email)
    elif action == "update_mapping":
        if user.role == auth.ROLE_KV:
            kv = db.query(KendriyaVidyalaya).filter(KendriyaVidyalaya.id == int(form.get("kv_id") or 0)).first()
            if not kv:
                return _accounts_redirect(err="Select a valid KV.", status=back)
            user.kv_id, user.region_id = kv.id, kv.region_id
            _audit(db, user.id, "MAPPING_UPDATED", f"KV {kv.kv_code}")
        else:
            region = db.query(Region).filter(Region.id == int(form.get("region_id") or 0)).first()
            if not region:
                return _accounts_redirect(err="Select a valid Regional Office.", status=back)
            user.region_id = region.id
            _audit(db, user.id, "MAPPING_UPDATED", f"Region {region.name}")
        user.auth_version += 1  # re-login picks up the new institution
    elif action == "delete":
        _audit(db, user.id, "DELETED", user.email)
        db.query(PasswordReset).filter(PasswordReset.user_id == user.id).delete(synchronize_session=False)
        db.delete(user)
    else:
        return _accounts_redirect(err="Unknown action.", status=back)
    db.commit()
    return _accounts_redirect(msg=f"Action '{action.replace('_', ' ')}' completed.", status=back)


# ---------------------------------------------------------------------------
# Superadmin — institutional master data (Regional Offices & KVs)
# ---------------------------------------------------------------------------

@app.get("/superuser/institutions", response_class=HTMLResponse)
async def superuser_institutions(request: Request, region_id: int = 0, q: str = "", msg: str = "",
                                 err: str = "", db: Session = Depends(get_db)):
    if not _is_superuser(request):
        return RedirectResponse(url="/superuser/login", status_code=303)
    regions = db.query(Region).order_by(Region.name).all()
    counts = dict(db.query(KendriyaVidyalaya.region_id, func.count(KendriyaVidyalaya.id))
                  .group_by(KendriyaVidyalaya.region_id).all())
    query = db.query(KendriyaVidyalaya)
    if region_id:
        query = query.filter(KendriyaVidyalaya.region_id == region_id)
    if q:
        like = f"%{q.strip()[:80]}%"
        query = query.filter(or_(KendriyaVidyalaya.name.ilike(like), KendriyaVidyalaya.kv_code.ilike(like),
                                 KendriyaVidyalaya.cbse_school_code.ilike(like)))
    kvs = query.order_by(KendriyaVidyalaya.name).limit(3000).all()
    return templates.TemplateResponse(request, "superuser_institutions.html", {
        "regions": regions, "region_counts": counts, "kvs": kvs, "region_id": region_id, "q": q,
        "msg": msg, "err": err, "csv_headers": CSV_HEADERS, "su_active": "institutions",
        "total_kvs": db.query(func.count(KendriyaVidyalaya.id)).scalar() or 0,
    })


def _inst_redirect(msg="", err="", region_id=0):
    return RedirectResponse(f"/superuser/institutions?region_id={region_id}&msg={quote(msg)}&err={quote(err)}",
                            status_code=303)


@app.post("/superuser/regions/save")
async def superuser_region_save(request: Request, db: Session = Depends(get_db)):
    if not _is_superuser(request):
        return RedirectResponse(url="/superuser/login", status_code=303)
    form = dict(await request.form())
    name = (form.get("name") or "").strip()[:120]
    code = (form.get("code") or name).strip().upper()[:30]
    if not name or not re.fullmatch(r"[A-Z0-9_\- ]{2,30}", code):
        return _inst_redirect(err="Region name and a valid code are required.")
    rid = int(form.get("id") or 0)
    region = db.query(Region).filter(Region.id == rid).first() if rid else Region()
    clash = db.query(Region).filter(or_(func.lower(Region.name) == name.lower(), Region.code == code),
                                    Region.id != (rid or 0)).first()
    if clash:
        return _inst_redirect(err="A region with this name or code already exists.")
    region.name, region.code = name, code
    region.is_active = form.get("is_active", "1") == "1"
    if not rid:
        db.add(region)
    db.commit()
    return _inst_redirect(msg=f"Regional Office '{name}' saved.")


@app.post("/superuser/kvs/save")
async def superuser_kv_save(request: Request, db: Session = Depends(get_db)):
    if not _is_superuser(request):
        return RedirectResponse(url="/superuser/login", status_code=303)
    form = dict(await request.form())
    kid = int(form.get("id") or 0)
    code = (form.get("kv_code") or "").strip()
    name = (form.get("name") or "").strip()[:255]
    school = (form.get("cbse_school_code") or "").strip() or None
    try:
        region_id = int(form.get("region_id") or 0)
    except ValueError:
        region_id = 0
    if not re.fullmatch(r"[A-Za-z0-9\-/]{1,20}", code) or not name or not db.get(Region, region_id):
        return _inst_redirect(err="KV Code, name and Regional Office are required.", region_id=region_id)
    if school and not re.fullmatch(r"\d{3,10}", school):
        return _inst_redirect(err="CBSE School Code must contain digits only.", region_id=region_id)
    dup = db.query(KendriyaVidyalaya).filter(func.lower(KendriyaVidyalaya.kv_code) == code.lower(),
                                             KendriyaVidyalaya.id != kid).first()
    if dup:
        return _inst_redirect(err=f"KV Code {code} already exists.", region_id=region_id)
    if school:
        dup = db.query(KendriyaVidyalaya).filter(KendriyaVidyalaya.cbse_school_code == school,
                                                 KendriyaVidyalaya.id != kid).first()
        if dup:
            return _inst_redirect(err=f"CBSE School Code {school} is already mapped to {dup.kv_code}.",
                                  region_id=region_id)
    kv = db.query(KendriyaVidyalaya).filter(KendriyaVidyalaya.id == kid).first() if kid else KendriyaVidyalaya()
    kv.kv_code, kv.name, kv.region_id, kv.cbse_school_code = code, name, region_id, school
    kv.state = (form.get("state") or "").strip()[:100]
    kv.is_active = form.get("is_active", "1") == "1"
    if not kid:
        db.add(kv)
    db.commit()
    return _inst_redirect(msg=f"KV {code} saved.", region_id=region_id)


@app.post("/superuser/kvs/{kv_id}/delete")
async def superuser_kv_delete(request: Request, kv_id: int, db: Session = Depends(get_db)):
    if not _is_superuser(request):
        return RedirectResponse(url="/superuser/login", status_code=303)
    kv = db.query(KendriyaVidyalaya).filter(KendriyaVidyalaya.id == kv_id).first()
    if not kv:
        return _inst_redirect(err="KV not found.")
    if db.query(User.id).filter(User.kv_id == kv_id).first():
        return _inst_redirect(err="This KV has registered accounts; deactivate it instead of deleting.",
                              region_id=kv.region_id)
    rid = kv.region_id
    db.delete(kv)
    db.commit()
    return _inst_redirect(msg="KV deleted.", region_id=rid)


@app.post("/superuser/institutions/import")
async def superuser_kv_import(request: Request, file: UploadFile = File(...), db: Session = Depends(get_db)):
    if not _is_superuser(request):
        return RedirectResponse(url="/superuser/login", status_code=303)
    if not (file.filename or "").lower().endswith(".csv"):
        return _inst_redirect(err="Please upload a .csv file.")
    raw = await file.read(_MAX_IMPORT_BYTES + 1)
    if len(raw) > _MAX_IMPORT_BYTES:
        return _inst_redirect(err="CSV is too large.")
    res = import_kv_csv(db, raw)
    if res["errors"]:
        shown = "; ".join(f"line {ln}: {m}" for ln, m in res["errors"][:8])
        more = f" (+{len(res['errors']) - 8} more)" if len(res["errors"]) > 8 else ""
        return _inst_redirect(err=f"Import failed, nothing was changed. {shown}{more}")
    return _inst_redirect(msg=f"Imported KV master list: {res['created']} created, {res['updated']} updated.")


@app.get("/superuser/institutions/export.csv")
async def superuser_kv_export(request: Request, db: Session = Depends(get_db)):
    if not _is_superuser(request):
        return RedirectResponse(url="/superuser/login", status_code=303)
    return Response(export_kv_csv(db), media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=kv_master_list.csv"})


@app.get("/superuser/institutions/template.csv")
async def superuser_kv_template(request: Request):
    if not _is_superuser(request):
        return RedirectResponse(url="/superuser/login", status_code=303)
    body = ",".join(CSV_HEADERS) + "\n1234,Kendriya Vidyalaya Example,Patna,69081,Bihar,1\n"
    return Response(body, media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=kv_master_template.csv"})


# ---------------------------------------------------------------------------
# Maintenance Mode API (Super Admin only)
# ---------------------------------------------------------------------------

@app.get("/api/superuser/maintenance")
async def get_maintenance_settings(request: Request, db: Session = Depends(get_db)):
    if not _is_superuser(request):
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
    if not _is_superuser(request):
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
        new_state = "ENABLED" if row.is_enabled else "DISABLED"
        if was_enabled != row.is_enabled:
            db.add(MaintenanceAuditLog(page_key=pk, action=f"Maintenance {new_state}",
                                       changed_by="Super Admin", timestamp=ist_now))
    try:
        db.commit()
        _invalidate_maint_cache()
        return JSONResponse({"success": True})
    except Exception as e:
        db.rollback()
        return JSONResponse({"error": str(e)}, status_code=500)
