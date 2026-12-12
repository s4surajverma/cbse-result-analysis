"""
Shift-wise split of a school's results (Shift-1 / Shift-2).

A CBSE gazette lists every candidate of a school under one CBSE School Code,
even when the Vidyalaya runs two shifts. The Regional Office therefore sends
the concerned KV a mapping workbook (prepared on the RO's device from the
gazette file), the KV enters the shift of every student, and the RO adds the
returned workbook together with the gazette file. The school is then stored
as two units, "(S1)" and "(S2)".

The workbook uses the same layout as the KV's Advanced Analysis student
master (sheet "CLASS X" / "CLASS XII", header in row 4, students from row 5:
roll no., name, gender, section, [stream,] shift), so the KV can also load the
same file into its own section- and shift-wise analysis. A hidden sheet holds
the school code, class and year so the returned file is matched automatically.

The roll-number → shift mapping is used only while the files are processed;
it is never stored.
"""
import datetime
import io

from core.result_figures import stream_of

# openpyxl is imported inside the workbook functions only: splitting runs in the on-device
# engine during normal file processing, where the spreadsheet library is not loaded.

TEMPLATE_TYPE = "shift-mapping"
TEMPLATE_VERSION = 1
SHEETS = {"CLASS_X": "CLASS X", "CLASS_XII": "CLASS XII"}
SHIFT_COL = {"CLASS_X": 5, "CLASS_XII": 6}          # same columns as the KV student master
MIN_MATCH = 0.5                                      # share of the school's roll numbers that must be in the mapping



def _roll(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def parse_shift(v):
    """1 / 2 from 1, 2, "1", "S1", "Shift-2", "I", "II" …; None when blank; "?" when unrecognised."""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return int(v) if v in (1, 2) else "?"
    s = str(v).strip().upper()
    if not s:
        return None
    for token in ("SHIFT", "S-", "S"):
        if s.startswith(token):
            s = s[len(token):].strip(" -.:")
    return {"1": 1, "2": 2, "I": 1, "II": 2, "1.0": 1, "2.0": 2}.get(s, "?")


# ---------------------------------------------------------------------------
# Template
# ---------------------------------------------------------------------------

def build_template(students, school_code, school_name, class_level, exam_year):
    """Mapping workbook for one school (bytes)."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Protection, Side
    from openpyxl.worksheet.datavalidation import DataValidation
    _NAVY = PatternFill("solid", start_color="1F3864", end_color="1F3864")
    _YELLOW = PatternFill("solid", start_color="FFF2CC", end_color="FFF2CC")
    _GREY = PatternFill("solid", start_color="F2F2F2", end_color="F2F2F2")
    _thin = Side(style="thin", color="808080")
    _BORDER = Border(left=_thin, right=_thin, top=_thin, bottom=_thin)
    cls_label = SHEETS[class_level]
    roman = cls_label.replace("CLASS ", "")
    year = str(exam_year or "")
    session = f"{int(year) - 1}-{year[-2:]}" if year.isdigit() else ""
    xii = class_level == "CLASS_XII"
    cols = ["CBSE Roll Number", "Name of the student", "Gender", "Section"] + (["Stream"] if xii else []) + ["Shift (1/2)"]
    shift_col = SHIFT_COL[class_level]
    rows = sorted(students, key=lambda s: _roll(s.get("roll_no")))
    n = len(rows)
    last = 4 + max(n, 1)

    wb = Workbook()
    ws = wb.active
    ws.title = cls_label
    # Header block (rows 1–3) in the KV student-master layout
    for r, (k, v) in enumerate((("CLASS:", roman), ("SESSION:", session), ("EXAM NAME:", "AISSCE" if xii else "AISSE")), start=1):
        ws.cell(r, 1, k).font = Font(bold=True)
        c = ws.cell(r, 2, v)
        c.font = Font(bold=True)
        c.fill = _YELLOW
    title = ws.cell(1, 4, f"Shift mapping — {school_name} (CBSE School Code {school_code})")
    title.font = Font(bold=True, size=12, color="1F3864")
    ws.cell(2, 4, "Enter 1 (Shift-1) or 2 (Shift-2) in the Shift column for EVERY student, then return this file to the Regional Office.").font = Font(color="C00000", bold=True)
    ws.cell(3, 4, "Do not change roll numbers or add / delete rows. Section and stream are optional.").font = Font(italic=True, color="404040")
    # Live counts (outside the student-master columns, so the file still loads in Advanced Analysis)
    sc = 8 + (1 if xii else 0)
    letter = "EF"[1 if xii else 0]
    rng = f"{letter}5:{letter}{last}"
    for r, (label, formula) in enumerate((("Shift-1", f"=COUNTIF({rng},1)+COUNTIF({rng},\"1\")"),
                                          ("Shift-2", f"=COUNTIF({rng},2)+COUNTIF({rng},\"2\")"),
                                          ("Not filled", f"=COUNTBLANK({rng})")), start=1):
        a = ws.cell(r, sc, label)
        a.font = Font(bold=True)
        a.border = _BORDER
        b = ws.cell(r, sc + 1, formula)
        b.font = Font(bold=True, color="C00000" if label == "Not filled" else "000000")
        b.border = _BORDER
        b.alignment = Alignment(horizontal="center")
    ws.cell(4, sc, "Students").font = Font(bold=True)
    ws.cell(4, sc + 1, n).alignment = Alignment(horizontal="center")

    for i, name in enumerate(cols, start=1):
        c = ws.cell(4, i, name)
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = _NAVY
        c.border = _BORDER
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for r, s in enumerate(rows, start=5):
        g = str(s.get("gender", "")).upper()
        vals = [_roll(s.get("roll_no")), str(s.get("name") or "").strip(),
                "Boy" if g == "M" else "Girl" if g == "F" else "", ""]
        if xii:
            vals.append(stream_of(s))
        vals.append(None)
        for c_idx, v in enumerate(vals, start=1):
            c = ws.cell(r, c_idx, v)
            c.border = _BORDER
            if c_idx == 1:
                c.number_format = "@"
            if c_idx <= 2:
                c.fill = _GREY
            else:
                c.protection = Protection(locked=False)
            if c_idx == shift_col:
                c.fill = _YELLOW
                c.alignment = Alignment(horizontal="center")

    def _dv(formula, ref):
        dv = DataValidation(type="list", formula1=formula, allow_blank=True, showErrorMessage=True,
                            errorTitle="Invalid entry", error="Choose a value from the list.")
        ws.add_data_validation(dv)
        dv.add(ref)

    _dv('"1,2"', f"{letter}5:{letter}{last}")
    _dv('"Boy,Girl"', f"C5:C{last}")
    _dv('"A,B,C,D,E,F,G,H"', f"D5:D{last}")
    if xii:
        _dv('"Science,Humanities,Commerce,Vocational"', f"E5:E{last}")

    for i, w in enumerate([18, 34, 9, 9] + ([13] if xii else []) + [12], start=1):
        ws.column_dimensions[chr(64 + i)].width = w
    ws.column_dimensions[chr(64 + sc)].width = 12
    ws.freeze_panes = "A5"
    ws.auto_filter.ref = f"A4:{chr(64 + len(cols))}{last}"
    ws.protection.sheet = True                    # roll no. / name locked against accidental edits (no password)
    ws.protection.autoFilter = False
    ws.protection.sort = False
    ws.protection.formatColumns = False
    ws.page_setup.orientation = "portrait"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = "4:4"

    ins = wb.create_sheet("Instructions")
    lines = [
        ("Shift mapping — what to do", True),
        (f"School: {school_name}  ·  CBSE School Code {school_code}  ·  {cls_label.title()}  ·  Examination {year}", False),
        ("", False),
        (f"1. Open the sheet “{cls_label}”. It lists all {n} candidates of the school in this result.", False),
        ("2. In the yellow Shift column, select 1 for Shift-1 or 2 for Shift-2 for every student.", False),
        ("3. The counts at the top right show how many students are in each shift and how many are still blank.", False),
        ("4. Save the file and return it to the Regional Office. Do not rename the sheet or change roll numbers.", False),
        ("", False),
        ("Optional: fill Section (and Stream for Class XII). The same file can be loaded in the KV's own", False),
        ("Advanced Analysis → Student master, for section-wise and shift-wise analysis of the Vidyalaya.", False),
        ("", False),
        ("This file contains student names and roll numbers — share it only with the concerned Vidyalaya.", True),
    ]
    for r, (t, bold) in enumerate(lines, start=1):
        c = ins.cell(r, 1, t)
        c.font = Font(bold=bold, size=12 if r == 1 else 11, color="1F3864" if r == 1 else "000000")
    ins.column_dimensions["A"].width = 110

    meta = wb.create_sheet("_meta")
    for r, (k, v) in enumerate((("type", TEMPLATE_TYPE), ("version", TEMPLATE_VERSION), ("school_code", str(school_code)),
                                ("school_name", school_name), ("class_level", class_level), ("exam_year", year),
                                ("students", n), ("generated_on", datetime.date.today().isoformat())), start=1):
        meta.cell(r, 1, k)
        meta.cell(r, 2, v)
    meta.sheet_state = "veryHidden"
    wb.active = 0
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def template_filename(school_code, class_level, exam_year):
    return f"Shift_Mapping_{school_code}_{'X' if class_level == 'CLASS_X' else 'XII'}_{exam_year}.xlsx"


# ---------------------------------------------------------------------------
# Reading a filled workbook
# ---------------------------------------------------------------------------

def read_mapping(raw):
    """
    Read a returned mapping workbook (or a KV student-master workbook).
    Returns {ok, errors, warnings, meta, maps: {class: {roll: 1|2}}, stats: {class: {...}}}.
    """
    from openpyxl import load_workbook
    out = {"ok": False, "errors": [], "warnings": [], "meta": None, "maps": {}, "stats": {}}
    try:
        wb = load_workbook(io.BytesIO(raw), data_only=True)
    except Exception:
        out["errors"].append("This file could not be read as an Excel workbook (.xlsx).")
        return out
    if "_meta" in wb.sheetnames:
        m = wb["_meta"]
        meta = {str(m.cell(r, 1).value): m.cell(r, 2).value for r in range(1, m.max_row + 1) if m.cell(r, 1).value}
        if meta.get("type") == TEMPLATE_TYPE:
            out["meta"] = {"school_code": _roll(meta.get("school_code")), "school_name": str(meta.get("school_name") or ""),
                           "class_level": meta.get("class_level"), "exam_year": _roll(meta.get("exam_year")),
                           "students": meta.get("students")}
    classes = [out["meta"]["class_level"]] if out["meta"] and out["meta"]["class_level"] in SHEETS else list(SHEETS)
    for cls in classes:
        name = SHEETS[cls]
        if name not in wb.sheetnames:
            continue
        ws = wb[name]
        col = SHIFT_COL[cls]
        mp, blank, invalid, dupes = {}, [], [], []
        for r in range(5, ws.max_row + 1):
            roll = _roll(ws.cell(r, 1).value)
            if not roll:
                continue
            sh = parse_shift(ws.cell(r, col).value)
            if roll in mp:
                dupes.append(roll)
            if sh is None:
                blank.append(roll)
            elif sh == "?":
                invalid.append(f"{roll} → {ws.cell(r, col).value!r}")
            else:
                mp[roll] = sh
        if not (mp or blank or invalid):
            continue
        out["maps"][cls] = mp
        out["stats"][cls] = {"rows": len(mp) + len(blank) + len(invalid), "s1": sum(1 for v in mp.values() if v == 1),
                             "s2": sum(1 for v in mp.values() if v == 2), "blank": len(blank), "invalid": invalid[:10],
                             "invalid_count": len(invalid), "duplicates": dupes[:10]}
        if invalid:
            out["warnings"].append(f"{SHEETS[cls].title()}: {len(invalid)} shift value(s) are not 1 or 2 and were ignored "
                                   f"(e.g. {', '.join(invalid[:3])}).")
        if dupes:
            out["warnings"].append(f"{SHEETS[cls].title()}: {len(dupes)} roll number(s) appear more than once.")
    if not out["maps"]:
        out["errors"].append("No shift entries were found. Expected a sheet named “CLASS X” or “CLASS XII” with roll numbers "
                             "from row 5 and the shift in the Shift (1/2) column.")
        return out
    out["ok"] = True
    return out


# ---------------------------------------------------------------------------
# Splitting
# ---------------------------------------------------------------------------

def split_students(students, shift_map, blank_as=None):
    """
    Split a school's students by shift. Returns (groups {1: [...], 2: [...]}, report).
    Students without a shift are assigned blank_as (1 or 2) when given, otherwise left unmapped.
    """
    groups = {1: [], 2: []}
    unmapped = []
    rolls = set()
    for s in students:
        roll = _roll(s.get("roll_no"))
        rolls.add(roll)
        sh = shift_map.get(roll)
        if sh not in (1, 2):
            if blank_as in (1, 2):
                sh = blank_as
            else:
                unmapped.append(roll)
                continue
        groups[sh].append(s)
    matched = sum(1 for r in rolls if r in shift_map)
    extra = [r for r in shift_map if r not in rolls]
    n = len(students)
    report = {"students": n, "s1": len(groups[1]), "s2": len(groups[2]), "matched": matched,
              "match_pct": round(matched * 100.0 / n, 1) if n else 0.0,
              "unmapped": len(unmapped), "unmapped_rolls": sorted(unmapped)[:12], "extra": len(extra),
              "blank_as": blank_as if blank_as in (1, 2) else None}
    if n and matched / n < MIN_MATCH:
        report["error"] = (f"Only {matched} of {n} roll numbers of this school are in the mapping file — "
                           "it does not appear to belong to this school's result.")
    elif unmapped:
        report["needs_blank"] = True
    elif not groups[1] or not groups[2]:
        report["single"] = 1 if groups[1] else 2
    return groups, report
