"""
Canonicalisation helpers for the single-year regression goldens.

The goldens in ``tests/golden/single_year_golden.json`` were captured from the
ORIGINAL server-side implementation (before local processing was introduced)
using the synthetic gazettes in ``tests/fixtures``. The local engine must
reproduce them exactly, except for the entries listed under ``_revised`` in the
JSON file: those were re-captured when the figures were deliberately corrected
(one definition of Pass % and P.I., ranks of tied toppers, complete Combined
workbook, real sections in the mapping template, no total or rank for absent
candidates, plain headings in the failure list, address, signatories and choice
of parts and Excel or PDF on the export page, red only for a lowest mark that fails). The corrected figures are
checked independently in ``tests/test_report_consistency.py``.
"""
import hashlib
import io
import json
import re

from core.subject_master import get_subject_name

GOLDEN_SCHOOL = [{"code": "99001", "name": "KENDRIYA VIDYALAYA TEST ONE", "n": 46, "absent": 2,
                  "ufm": 1, "comp_rate": 0.12, "er_rate": 0.06, "mean": 74, "sd": 14}]
GOLDEN_SEED = 11

_WS = re.compile(r"\s+")
_STUDENTS_DATA = re.compile(r"const studentsData = (\[.*?\]);(?=\s*const totalStudents)", re.S)


def _sha(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def norm_html(s):
    return _WS.sub(" ", s or "").strip()


def canon_scripts(s):
    """Normalise whitespace; canonicalise the embedded studentsData JSON (key order only)."""
    def repl(m):
        try:
            data = json.loads(m.group(1))
        except ValueError:
            return m.group(0)
        return "const studentsData = " + json.dumps(data, sort_keys=True) + ";"
    return norm_html(_STUDENTS_DATA.sub(repl, s or ""))


def page_hash(main_html):
    return _sha(norm_html(main_html))


def scripts_hash(scripts):
    return _sha(canon_scripts(scripts))


def json_hash(obj):
    return _sha(json.dumps(obj, sort_keys=True, ensure_ascii=False))


def xlsx_canonical(data):
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(data))
    res = {}
    for ws in wb.worksheets:
        rows = [[None if v is None else str(v) for v in row] for row in ws.iter_rows(values_only=True)]
        res[ws.title] = {"rows": rows, "merged": sorted(str(r) for r in ws.merged_cells.ranges)}
    return res


def xlsx_hash_from_values(values):
    return {sheet: json_hash(v) for sheet, v in values.items()}


# Deliberate edits to existing templates made when processing moved on-device.
# The regression test applies exactly these substitutions to the ORIGINAL
# server output and requires the new output to match it.
INTENTIONAL_PAGES = ["/advanced-analysis", "/advanced-analysis?tab=mapping"]
INTENTIONAL_TEMPLATE_CHANGES = [
    # Downloads are generated in the browser instead of fetched from the server.
    ("window.location.href = url;", "KVSLocal.download(url);"),
    # Dashboard privacy statement now describes on-device processing.
    ("""<strong>Your data never leaves your network.</strong>
        All uploaded CBSE Text files and Excel Templates are parsed and processed entirely within your local server session.
        <strong>No result data is stored in any database or sent to any external server.</strong>
        Data is held in volatile in-memory session storage and is automatically cleared when the server restarts or your session expires.
        <div class="chip-row">
            <span class="chip chip-success"><i class="bi bi-check2"></i>Zero server-side persistence</span>
            <span class="chip chip-success"><i class="bi bi-check2"></i>No external data transfer</span>
            <span class="chip chip-success"><i class="bi bi-check2"></i>Volatile in-memory session only</span>
            <span class="chip chip-success"><i class="bi bi-check2"></i>Auto-cleared on session end</span>
        </div>""",
     """<strong>Your result data is processed locally on your device and is never uploaded to our servers.</strong>
        CBSE result text files and Excel templates are read and analysed inside your browser.
        Datasets are saved only in this browser on this device &mdash; they do not synchronise to other devices, browsers or accounts &mdash;
        and remain until you delete them from the Upload page.
        <div class="chip-row">
            <span class="chip chip-success"><i class="bi bi-check2"></i>Processed in your browser</span>
            <span class="chip chip-success"><i class="bi bi-check2"></i>Never uploaded to the server</span>
            <span class="chip chip-success"><i class="bi bi-check2"></i>Stored only on this device</span>
            <span class="chip chip-success"><i class="bi bi-check2"></i>Delete anytime</span>
        </div>"""),
    # Upload form can no longer be natively submitted to the server.
    ('<form id="resultForm" method="POST" action="/api/upload/result" enctype="multipart/form-data" onsubmit=',
     '<form id="resultForm" onsubmit='),
    ('<div class="upload-hint">CBSE gazette text file only</div>',
     '<div class="upload-hint">CBSE gazette text file only</div>\n<div class="upload-hint mt-1"><i class="bi bi-shield-lock me-1"></i>'
     'The file is read and analysed inside your browser &mdash; it is never uploaded to the server.</div>'),
    ('<p class="page-hero-subtitle">Upload CBSE gazette result files</p>',
     '<p class="page-hero-subtitle">Upload CBSE gazette result files &middot; processed on this device</p>'),
    # Corrected student and mapping files now update what is stored.
    ("Existing roll numbers will be intelligently skipped to prevent duplicates.",
     "Upload a corrected file at any time: students already stored are updated, and blank cells keep the stored value."),
    ("to generate Teacher-wise Analysis.</p>",
     "to generate Teacher-wise Analysis. A corrected file replaces the teacher of each filled cell; "
     "if two teachers share a section, write both names separated by a semicolon (;).</p>"),
    # Sections and teachers can also be edited on screen.
    ("""onclick="downloadTemplate('student')"> <i class="bi bi-download me-1"></i> Download Template </button>""",
     """onclick="downloadTemplate('student')"> <i class="bi bi-download me-1"></i> Download Template </button>
        <a class="btn-outline-custom" href="/setup#sections"><i class="bi bi-pencil-square me-1"></i> Edit on Screen</a>"""),
    ("""onclick="downloadTemplate('mapping')"> <i class="bi bi-download me-1"></i> Download Template </button>""",
     """onclick="downloadTemplate('mapping')"> <i class="bi bi-download me-1"></i> Download Template </button>
        <a class="btn-outline-custom" href="/setup#teachers"><i class="bi bi-pencil-square me-1"></i> Edit on Screen</a>"""),
    ("<th>Shift</th><th>Subject Code</th><th>Teacher</th>", "<th>Shift</th><th>Subject</th><th>Teacher</th>"),
]

# The teacher mapping table shows the subject name with the code.
_MAPPED = re.compile(r'(<td>(CLASS_XI*)</td>(?:(?!</tr>).)*?<strong style="color:var\(--text-primary\)">)(\w+)(</strong>)', re.S)


def _with_name(m):
    name = get_subject_name(m[2], m[3])
    return m[0] if name == "UNKNOWN" else f"{m[1]}{name} ({m[3]}){m[4]}"


def apply_intentional_changes(text):
    out = norm_html(text)
    for old, new in INTENTIONAL_TEMPLATE_CHANGES:
        out = out.replace(norm_html(old), norm_html(new))
    return norm_html(_MAPPED.sub(_with_name, out))
