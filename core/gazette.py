"""
Gazette file validation and identification.

Runs on the user's device (inside the browser's Python engine) and in tests.
It wraps the existing ``parse_cbse_file_content`` parser without changing it,
and adds the checks needed before a file is accepted into local storage:

* text / binary detection
* class detection (header text first, subject codes as fallback)
* exam year detection
* per-school split (a gazette may contain more than one school)
* footer cross-check ("TOTAL CANDIDATES : N") to detect truncated files

IMPORTANT: The CBSE School Code read from the file is NOT the registered KVS
KV Code. Association with a registered KV always happens through the
institutional master list and an explicit user confirmation.
"""
import re

from core.parser import parse_cbse_file_content
from core.subject_master import detect_class_level

MAX_FILE_BYTES = 15 * 1024 * 1024
_FOOTER_RE = re.compile(r"TOTAL\s+CANDIDATES\s*:\s*(\d+)", re.IGNORECASE)


def decode_bytes(raw: bytes) -> str:
    """Decode exactly like the original upload endpoint (utf-8, latin-1 fallback)."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def detect_class_from_text(raw_text: str):
    """Identical to the original server-side detection."""
    upper_text = raw_text.upper()
    if "SECONDARY SCHOOL EXAMINATION" in upper_text or "AISSE" in upper_text:
        return "CLASS_X"
    if "SENIOR SCHOOL CERTIFICATE" in upper_text or "AISSCE" in upper_text:
        return "CLASS_XII"
    return None


def looks_binary(text: str) -> bool:
    if "\x00" in text:
        return True
    sample = text[:4096]
    if not sample:
        return False
    bad = sum(1 for ch in sample if ord(ch) < 9 or (13 < ord(ch) < 32))
    return bad / len(sample) > 0.02


def academic_year_label(exam_year):
    """2025 -> '2024-25' (the session in which the board exam was held)."""
    try:
        y = int(exam_year)
    except (TypeError, ValueError):
        return ""
    return f"{y - 1}-{str(y)[-2:]}"


def inspect_gazette(text: str, filename: str = "", size_bytes=None):
    """
    Validate and parse a gazette. Never raises for bad input; returns a dict:

    {
      ok: bool, errors: [str], warnings: [str],
      class_level, class_source ('header'|'subjects'|None),
      exam_year, academic_year, format_version,
      students: [...parsed records...],
      schools: [{school_code, school_name, count}],
      footer_total: int|None,
      status_counts: {...},
    }
    """
    res = {
        "ok": False, "errors": [], "warnings": [], "filename": filename,
        "class_level": None, "class_source": None, "exam_year": None,
        "academic_year": "", "format_version": None, "students": [],
        "schools": [], "footer_total": None, "status_counts": {},
    }
    name_l = (filename or "").lower()
    if filename and not name_l.endswith(".txt"):
        res["errors"].append("Unsupported file type. Only CBSE gazette .txt files are accepted.")
        return res
    if size_bytes is not None and size_bytes > MAX_FILE_BYTES:
        res["errors"].append("File is too large to be a CBSE gazette text file (limit 15 MB).")
        return res
    if not text or not text.strip():
        res["errors"].append("The file is empty.")
        return res
    if looks_binary(text):
        res["errors"].append("This does not appear to be a plain-text CBSE gazette file.")
        return res

    students, metadata = parse_cbse_file_content(text)
    if not students:
        res["errors"].append("No student records could be read from this file. "
                             "Please upload the CBSE gazette (.txt) result file.")
        return res

    cls = detect_class_from_text(text)
    if cls:
        res["class_source"] = "header"
    else:
        codes = [s["subject_code"] for st in students for s in st.get("subjects", [])]
        cls = detect_class_level(codes)
        if cls:
            res["class_source"] = "subjects"
            res["warnings"].append("Class was identified from subject codes because the file header "
                                   "does not name the examination. Please confirm the class.")
    if not cls:
        res["errors"].append("Could not determine whether this is a Class X or Class XII result file.")
    res["class_level"] = cls

    year = metadata.get("exam_year")
    if not year:
        res["warnings"].append("Examination year was not found in the file header. Please select it.")
    res["exam_year"] = year
    res["academic_year"] = academic_year_label(year)
    res["format_version"] = metadata.get("format_version")

    schools = {}
    order = []
    for st in students:
        code = st.get("school_code") or ""
        if code not in schools:
            schools[code] = {"school_code": code, "school_name": st.get("school_name") or "", "count": 0}
            order.append(code)
        schools[code]["count"] += 1
    res["schools"] = [schools[c] for c in order]
    if any(not c for c in order):
        res["warnings"].append("Some student records appear before any SCHOOL line; "
                               "their school could not be identified.")

    footers = [int(m.group(1)) for m in _FOOTER_RE.finditer(text)]
    if footers:
        # Multi-school gazettes repeat the footer per school; a single grand
        # total may also be present. Accept either interpretation.
        total = sum(footers)
        res["footer_total"] = total
        if len(students) not in (total, footers[-1]):
            res["warnings"].append(
                f"The file footer reports {footers[-1] if len(footers) == 1 else total} candidates but "
                f"{len(students)} records were read. The file may be incomplete or modified.")
    else:
        res["warnings"].append("No 'TOTAL CANDIDATES' footer was found. "
                               "If the file was copied partially, the analysis will be incomplete.")

    counts = {}
    no_marks = 0
    for st in students:
        rs = str(st.get("result_status", "")).upper() or "UNKNOWN"
        counts[rs] = counts.get(rs, 0) + 1
        if rs not in ("ABSENT", "AB", "ABST", "UFM") and all(
                not str(s.get("marks", "")).strip() for s in st.get("subjects", [])):
            no_marks += 1
    res["status_counts"] = counts
    if no_marks:
        res["warnings"].append(f"{no_marks} candidate(s) have no marks line in the file.")

    res["students"] = students
    res["ok"] = not res["errors"]
    return res


def split_by_school(students):
    """Group parsed student records by CBSE school code (order preserved)."""
    groups = {}
    for st in students:
        groups.setdefault(st.get("school_code") or "", []).append(st)
    return groups
