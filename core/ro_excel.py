"""
Excel workbooks of the Regional Office result-analysis set for one academic
year, written from core.ro_reports.build_year_report():

  A  Result analysis overview (Class X and XII per KV)
  B  RO-level result analysis (summary, KV-wise, subject toppers, streams)
  C  Consolidated result tables (10 A … 10 M, 12 A … 12 N)
  D/E  Subject-wise result analysis per KV — Class X / Class XII
  F/G  Subject-wise P.I. ranking of KVs — Class X / Class XII

Every workbook can also be written as PDF (core/sheet_pdf.py), and every section
of the Result Reports page can be downloaded on its own.
"""
import re

from core import result_figures as RF
from core.report_xlsx import (
    TOTAL_FILL,
    Sheet,
    fmt_num,
    index_sheet,
    merge,
    new_workbook,
    report_file,
)

BG = (("B", "B"), ("G", "G"), ("T", "Tot"))
BANDS_ASC = RF.BANDS
BANDS_DESC = list(reversed(RF.BANDS))
BAND_HEAD_ASC = ["33% to 44.9%", "45% to 59.9%", "60% to 74.9%", "75% to 89.9%", "90% & above"]
BAND_HEAD_DESC = ["90 & above", "75 to 89.9", "60 to 74.9", "45 to 59.9", "33 to 44.9"]


def _f(v):
    return fmt_num(v)


def _nil(f):
    return not f or not f.get("registered", f.get("appeared", 0))


def _cls_title(rep, year_label, stream=None):
    base = f"{rep['exam']} : CLASS {rep['roman']}"
    return base + (f" ( {stream.upper()} Stream )" if stream else "")


def _stem(report):
    region = (report.get("region_name") or "REGION").upper().replace(" ", "_")
    return report["exam_year"], f"(RO_{region})"


# ---------------------------------------------------------------------------
# Row builders
# ---------------------------------------------------------------------------

def _result_row(f):            # table 10 A / 12 A
    if _nil(f):
        return ["NIL"]
    return [f["appeared"], f["passed"], f["comp"], f["fail"], _f(f["pass_pct"])] + \
        [f["bands"][b] for b in BANDS_ASC] + [_f(f["pi"])]


def _grade_row(f):             # table 10 B / 12 B
    if _nil(f):
        return ["NIL"]
    return [f["appeared"], f["passed"], _f(f["pass_pct"])] + [f["grades"][g] for g in RF.GRADES] + [_f(f["pi"])]


def _subject_row(f):           # table 10 C, subject-wise sheets
    if not f or not f.get("registered"):
        return ["NIL"]
    return [f["appeared"], f["passed"], _f(f["pass_pct"])] + [f["grades"][g] for g in RF.GRADES] + \
        [f["entries"], _f(f["nxw"]), _f(f["pi"])]


def _kvwise_row(f):            # workbook B KV-wise / stream sheets
    return [f["appeared"], f["passed"], f["comp"], f["fail"], _f(f["pass_pct"]), _f(f["pi"])] + \
        [f["grades"][g] for g in RF.GRADES] + [f["bands"][b] for b in BANDS_DESC]


def _bg_statement_row(fig):    # table 10 D
    b, g, t = fig["B"], fig["G"], fig["T"]
    return [b["appeared"], g["appeared"], t["appeared"], b["passed"], _f(b["pass_pct"]) if b["appeared"] else "-",
            g["passed"], _f(g["pass_pct"]) if g["appeared"] else "-", t["passed"]]


# ---------------------------------------------------------------------------
# Common sheet types
# ---------------------------------------------------------------------------

RESULT_HEAD = [
    [("Sl. No.", 1, 2), ("Sponsoring agency", 1, 2), ("State", 1, 2), ("Name of the KV", 1, 2), ("B/G", 1, 2),
     ("No. of students", 4, 1), ("Pass %", 1, 2), ("Number of passed students securing", 5, 1), ("P.I.", 1, 2)],
    ["Appeared", "Passed", "Compartment", "Failed"] + BAND_HEAD_ASC,
]
RESULT_WIDTHS = [6, 12, 10, 30, 6, 10, 9, 13, 8, 9, 11, 11, 11, 11, 11, 9]

GRADE_HEAD = [["Sl. No.", "Name of the KV", "B/G", "Total Appeared", "Total Qualified", "Pass %"] + RF.GRADES + ["P.I."]]
GRADE_WIDTHS = [6, 30, 6, 10, 10, 9] + [7] * 9 + [9]

SUBJECT_HEAD = [["Sl. No.", "Subject", "B/G", "Total Appeared", "Total Passed", "Pass %"] + RF.GRADES +
                ["Total Grades", "N x W", "P.I."]]
SUBJECT_WIDTHS = [6, 34, 6, 10, 10, 9] + [7] * 9 + [9, 10, 9]


def _result_sheet(wb, lh, code, titles, rows, total, region_label):
    sh = Sheet(wb, code, 16, lh, titles, code=f"TABLE {code}")
    sh.header(RESULT_HEAD)
    if not rows:
        sh.full_row("NOT APPLICABLE")
    for r in rows:
        sh.group([r["sl"], r.get("agency", ""), r.get("state", ""), r["name"]],
                 [[lab] + _result_row(r["fig"][k]) for k, lab in BG], lead_left=(4,))
    if total:
        sh.group([region_label, None, None, None], [[lab] + _result_row(total[k]) for k, lab in BG], total=True, lead_block=True)
    return sh


def _grade_sheet(wb, lh, code, titles, rows, total, region_label):
    sh = Sheet(wb, code, 16, lh, titles, code=f"TABLE {code}")
    sh.header(GRADE_HEAD)
    if not rows:
        sh.full_row("NOT APPLICABLE")
    for r in rows:
        sh.group([r["sl"], r["name"]], [[lab] + _grade_row(r["fig"][k]) for k, lab in BG], lead_left=(2,))
    if total:
        sh.group([region_label, None], [[lab] + _grade_row(total[k]) for k, lab in BG], total=True, lead_block=True)
    return sh


def _bg_sheet(wb, lh, code, titles, rows, total, region_label):
    sh = Sheet(wb, code, 10, lh, titles, code=f"TABLE {code}")
    sh.header([[("Sl. No.", 1, 2), ("Name of the KV", 1, 2), ("Appeared", 3, 1), ("Passed", 5, 1)],
               ["Boys", "Girls", "Total", "Boys", "%", "Girls", "%", "Total"]])
    if not rows:
        sh.full_row("NOT APPLICABLE")
    for r in rows:
        sh.data([r["sl"], r["name"]] + _bg_statement_row(r["fig"]), left_cols=(2,))
    if total:
        sh.data([region_label, None] + _bg_statement_row(total), bold=True, fill=TOTAL_FILL)
        merge(sh.ws, sh.row - 1, 1, sh.row - 1, 2)
    return sh


def _kv_list_sheet(wb, lh, code, titles, rows, pct=False):
    sh = Sheet(wb, code, 4 if pct else 3, lh, titles, code=f"TABLE {code}")
    sh.header([["Sl. No.", "Name of the KV", "State"] + (["Pass %"] if pct else [])])
    if not rows:
        sh.full_row("NIL")
    for r in rows:
        sh.data([r["sl"], r["name"], r.get("state", "")] + ([_f(r["pass_pct"])] if pct else []), left_cols=(2,))
    return sh


def _toppers_sheet(wb, lh, code, titles, rows, stream=False):
    sh = Sheet(wb, code, 6 if stream else 5, lh, titles, code=f"TABLE {code}")
    sh.header([["Position", "Name of the KV", "Name of the student"] + (["Stream"] if stream else []) + ["Marks Obtained", "Marks in %"]])
    if not rows:
        sh.full_row("NIL")
    for t in rows:
        sh.data([t["position"], t["kv"], f"{t['name']} [{t['roll_no']}]"] + ([t.get("stream") or ""] if stream else []) +
                [t["total"], _f(t["pct"])], left_cols=(2, 3))
    return sh


def _sig(sh, lh, widths, freeze=0):
    sh.signature(lh.get("signatories", []))
    sh.finish(widths, freeze_cols=freeze)


# ---------------------------------------------------------------------------
# A — overview
# ---------------------------------------------------------------------------

def workbook_overview(report):
    lh = report["letterhead"]
    wb = new_workbook()
    sh = Sheet(wb, "CBSE Result Analysis", 16, lh,
               [f"OVERVIEW OF CBSE RESULT ANALYSIS (AISSE & AISSCE) : {report['academic_year']}"], index_link=False)
    sh.header([[("Sl. No.", 1, 3), report["academic_year"], ("AISSE - Class X", 7, 1), ("AISSCE - Class XII", 7, 1)],
               [("Name of KV", 1, 2), ("Number of students", 5, 1), ("Pass %", 1, 2), ("P.I.", 1, 2),
                ("Number of students", 5, 1), ("Pass %", 1, 2), ("P.I.", 1, 2)],
               ["REGD.", "APPD.", "PASS", "COMP", "FAIL", "REGD.", "APPD.", "PASS", "COMP", "FAIL"]])

    def part(f):
        if not f:
            return [None] * 7
        return [f["registered"], f["appeared"], f["passed"], f["comp"], f["fail"], _f(f["pass_pct"]), _f(f["pi"])]

    for r in report["overview"]:
        sh.data([r["sl"], r["name"]] + part(r["CLASS_X"]) + part(r["CLASS_XII"]), left_cols=(2,))
    t = report["overview_total"]
    sh.data([report["region_label"], None] + part(t["CLASS_X"]) + part(t["CLASS_XII"]), bold=True, fill=TOTAL_FILL)
    merge(sh.ws, sh.row - 1, 1, sh.row - 1, 2)
    _sig(sh, lh, [6, 30] + [8, 8, 8, 8, 8, 9, 9] * 2, freeze=2)
    return wb


# ---------------------------------------------------------------------------
# B — RO-level analysis
# ---------------------------------------------------------------------------

KVWISE_HEAD = [[("Sl. No.", 1, 2), ("KV Name", 1, 2), ("Number of students", 4, 1), ("Pass %", 1, 2), ("P.I.", 1, 2),
                ("Number of Grades (considering only 5 main subjects)", 9, 1),
                ("Number of students securing marks % between", 5, 1)],
               ["Appd.", "Pass", "Comp", "Fail"] + RF.GRADES + BAND_HEAD_DESC]
KVWISE_WIDTHS = [6, 30, 8, 8, 8, 8, 9, 9] + [7] * 9 + [10] * 5


def _kvwise_sheet(wb, lh, name, titles, rows, total, region_label):
    sh = Sheet(wb, name, 22, lh, titles)
    sh.header(KVWISE_HEAD)
    if not rows:
        sh.full_row("NOT APPLICABLE")
    for r in rows:
        sh.data([r["sl"], r["name"]] + _kvwise_row(r["fig"]["T"]), left_cols=(2,))
    if total:
        sh.data([region_label, None] + _kvwise_row(total["T"]), bold=True, fill=TOTAL_FILL)
        merge(sh.ws, sh.row - 1, 1, sh.row - 1, 2)
    _sig(sh, lh, KVWISE_WIDTHS, freeze=2)
    return sh


def _subject_toppers_sheet(wb, lh, name, titles, rep):
    sh = Sheet(wb, name, 5, lh, titles)
    sh.header([["Subject", "Marks", "Name of the student", "KV Name", "Class"]])
    if not rep["subject_toppers"]:
        sh.full_row("NIL")
    for t in rep["subject_toppers"]:
        first = sh.row
        for s in t["students"]:
            sh.data([t["label"], t["marks"], f"{s['name']} [{s['roll_no']}]", s["kv"], rep["roman"] +
                     (f" ({s['stream']})" if s.get("stream") else "")], left_cols=(1, 3, 4))
        sh.merge_down((1, 2), first, len(t["students"]))
    _sig(sh, lh, [34, 8, 36, 30, 16])
    return sh


def workbook_analysis(report):
    lh = report["letterhead"]
    ay = report["academic_year"]
    X, XII = report["classes"]["CLASS_X"], report["classes"]["CLASS_XII"]
    wb = new_workbook()
    plan = [("Summary", "Summary")]
    if X:
        plan += [("KV-wise Result Analysis (X)", "X KV-wise"), ("Subject-wise Toppers (X)", "X Subject Toppers")]
    if XII:
        plan += [("KV-wise Result Analysis (XII)", "XII KV-wise"), ("Subject-wise Toppers (XII)", "XII Subject Toppers")]
        plan += [(f"{s.upper()} stream Analysis", s) for s in RF.STREAMS]
    idx = index_sheet(wb, lh, [f"ANALYSIS OF CBSE RESULT (AISSE & AISSCE) : {ay}", "REGIONAL LEVEL RESULT ANALYSIS"], plan)
    idx.signature(lh.get("signatories", []))
    idx.finish([8, 46, 26])

    sh = Sheet(wb, "Summary", 22, lh, [f"ANALYSIS OF CBSE RESULT (AISSE & AISSCE) : {ay}"])
    head = [[("Class", 1, 2), ("No. of students", 4, 1), ("Pass %", 1, 2), ("P.I.", 1, 2),
             ("Number of Grades (considering only 5 main subjects)", 9, 1),
             ("Number of students securing marks % between", 5, 1), ("", 1, 2)],
            ["App", "Pass", "Comp", "Fail"] + RF.GRADES + BAND_HEAD_DESC]
    if X:
        sh.full_row("AISSE - Class X - Result Analysis", fill=TOTAL_FILL)
        sh.header(head)
        sh.data(["Class X"] + _kvwise_row(X["total"]["T"]), bold=True, left_cols=(1,))
        sh.blank()
    if XII:
        sh.full_row("AISSCE - Class XII - Result Analysis", fill=TOTAL_FILL)
        sh.header(head)
        sh.data(["Class XII - All"] + _kvwise_row(XII["total"]["T"]), bold=True, left_cols=(1,))
        for s in XII["streams"]:
            if s["total"]:
                sh.data([s["name"]] + _kvwise_row(s["total"]["T"]), left_cols=(1,))
            else:
                sh.data([s["name"], "NOT APPLICABLE"], left_cols=(1,))
    sh.header_rows = None
    _sig(sh, lh, [18, 8, 8, 8, 8, 9, 9] + [7] * 9 + [10] * 5 + [2])

    for rep in (X, XII):
        if not rep:
            continue
        r = rep["roman"]
        _kvwise_sheet(wb, lh, f"{r} KV-wise", [f"ANALYSIS OF CBSE RESULT ({rep['exam']}) {ay} : CLASS {r}"],
                      rep["kvs"], rep["total"], report["region_label"])
        _subject_toppers_sheet(wb, lh, f"{r} Subject Toppers",
                               [f"ANALYSIS OF CBSE RESULT ({rep['exam']}) {ay}", f"CLASS {r} Subject-wise toppers"], rep)
    if XII:
        for s in XII["streams"]:
            _kvwise_sheet(wb, lh, s["name"], [f"ANALYSIS OF CBSE RESULT (AISSCE) {ay} : CLASS XII {s['name'].upper()} stream"],
                          s["kvs"], s["total"], report["region_label"])
    return wb


# ---------------------------------------------------------------------------
# C — Consolidated result tables
# ---------------------------------------------------------------------------

BG_WIDTHS = [6, 30, 9, 9, 9, 9, 8, 9, 8, 9]


def _subjects_sheet(wb, lh, code, titles, rep):
    sh = Sheet(wb, code, 18, lh, titles, code=f"TABLE {code}")
    sh.header(SUBJECT_HEAD)
    merged = {k: RF.empty_subject_stats() for k in RF.GENDERS}
    for i, s in enumerate(rep["subjects"], 1):
        sh.group([i, s["label"]], [[lab] + _subject_row(s["total"][k]) for k, lab in BG], lead_left=(2,))
    for s in rep["subjects"]:
        for k in RF.GENDERS:
            st = s["total"][k]
            merged[k] = RF.merge_subject_stats(merged[k], {"appeared": st["appeared"], "passed": st["passed"],
                                                          "registered": st["registered"], "grades": st["grades"],
                                                          "nxw": st["nxw"], "entries": st["entries"]})
    sh.group(["ALL SUBJECTS", None], [[lab] + _subject_row(RF.subject_figures(merged[k])) for k, lab in BG], total=True, lead_block=True)
    return sh


def _all_a1_sheet(wb, lh, code, titles, rows, pct):
    sh = Sheet(wb, code, 5 if pct else 4, lh, titles, code=f"TABLE {code}")
    sh.header([["Sl. No.", "Name of the KV", "Student Name", "Grade"] + (["Marks in %"] if pct else [])])
    if not rows:
        sh.full_row("NIL")
    for a in rows:
        sh.data([a["sl"], a["kv"], f"{a['name']} [{a['roll_no']}]", "A1"] + ([_f(a["pct"])] if pct else []), left_cols=(2, 3))
    return sh


def _comparison_sheet(wb, lh, code, titles, cmp_, region):
    sh = Sheet(wb, code, 5, lh, titles, code=f"TABLE {code}")
    sh.header([[("Sl. No.", 1, 2), ("Name of the KV", 1, 2), ("Pass %", 3, 1)], cmp_["years"]])
    for row in cmp_["rows"]:
        sh.data([row["sl"], row["name"]] + [_f(v) if v is not None else "-" for v in row["values"]], left_cols=(2,))
    sh.data([region, None] + [_f(v) if v is not None else "-" for v in cmp_["region"]], bold=True, fill=TOTAL_FILL)
    merge(sh.ws, sh.row - 1, 1, sh.row - 1, 2)
    sh.note("“-” : no data stored on this device for that year.")
    return sh


def _count_100_sheet(wb, lh, code, titles, cmp_, region, roman):
    sh = Sheet(wb, code, 5, lh, titles, code=f"TABLE {code}")
    sh.header([[("Sl. No.", 1, 3), ("Name of the Region", 1, 3), (f"Class {roman}", 3, 1)],
               [("No. of KVs with 100% pass %", 3, 1)], cmp_["years"]])
    sh.data([1, region] + [v if v is not None else "-" for v in cmp_["kvs_100"]], left_cols=(2,))
    sh.data([None, "KVs with data stored"] + cmp_["kvs_with_data"], left_cols=(2,), size=9)
    return sh


def _class_tables(report, rep, single):
    """
    [(section of the page, sheet, line of the contents, column widths, frozen columns, function that writes the sheet)]
    for one class. single: the table is downloaded on its own and holds every column shown on the page, for example
    the percentages in the lists; workbook C keeps the layout of the consolidated tables.
    """
    lh, region = report["letterhead"], report["region_label"]
    head = f"ANALYSIS OF CBSE RESULT : {report['academic_year']}"
    c, r, ex, streams = rep["code"], rep["roman"], rep["exam"], rep["streams"]
    out = []

    def add(section, letter, line, widths, freeze, make, title, *args):
        code = f"{c} {letter}"
        out.append((section, code, f"{line} - {r}" if "{" not in line else line.format(r), widths, freeze,
                    lambda wb: make(wb, lh, code, [head, title], *args)))

    result = f"OVERALL RESULT OF THE REGION - {ex} : CLASS {r}"
    add("ov", "A", "Overall result analysis - {} (all streams)" if c == "12" else "Overall result analysis", RESULT_WIDTHS, 5,
        _result_sheet, result + (" ( ALL Stream )" if c == "12" else ""), rep["kvs"], rep["total"], region)
    for i, s in enumerate(streams, 1):
        add("st", f"A{i}", "Overall result analysis - {} " + s["name"], RESULT_WIDTHS, 5,
            _result_sheet, f"{result} ( {s['name'].upper()} Stream )", s["kvs"], s["total"], region)
    result = f"GRADE-WISE RESULT OF THE REGION - {ex} : CLASS {r}"
    add("gr", "B", "Grade-wise analysis - {} (all streams)" if c == "12" else "Grade-wise analysis", GRADE_WIDTHS, 3,
        _grade_sheet, result, rep["kvs"], rep["total"], region)
    for i, s in enumerate(streams, 1):
        add("st", f"B{i}", "Grade-wise analysis - {} " + s["name"], GRADE_WIDTHS, 3,
            _grade_sheet, f"{result} ( {s['name'].upper()} Stream )", s["kvs"], s["total"], region)
    add("sb", "C", "Subject-wise analysis", SUBJECT_WIDTHS, 3, _subjects_sheet, f"SUBJECT-WISE RESULT ANALYSIS OF THE REGION - {ex} : CLASS {r}", rep)
    add("bg", "D", "Number of students (Boys / Girls)", BG_WIDTHS, 2,
        _bg_sheet, f"Statement of number of students appeared and passed (Boys/Girls) - Class {r}", rep["kvs"], rep["total"], region)
    for i, s in enumerate(streams, 1):
        add("st", f"D{i}", "Number of students (Boys / Girls) - {} " + s["name"], BG_WIDTHS, 2,
            _bg_sheet, f"Statement of number of students appeared & passed (Boys/Girls) - {r} {s['name'].upper()} stream", s["kvs"], s["total"], region)
    toppers = "LIST OF TOPPERS IN CBSE EXAM - Class {} (>= 90% only)"
    if c == "10" or single:
        add("tp", "E", "List of toppers (≥ 90%) - {} (all streams)" if c == "12" else "List of toppers (≥ 90%)", [9, 30, 40] + ([14] if c == "12" else []) + [10, 10], 0,
            _toppers_sheet, toppers.format(f"{r} all streams" if c == "12" else r), rep["toppers"], c == "12")
    if c == "12":
        for i, s in enumerate(RF.STREAMS, 1):
            add("tp st", f"E{i}", "List of toppers (≥ 90%) - {} " + s, [9, 30, 40, 10, 10], 0,
                _toppers_sheet, toppers.format(f"{r} {s.upper()} stream"), rep["toppers_by_stream"].get(s, []))
    add("a1", "F", "List of students having all A1 grades", [8, 32, 40, 8, 10] if single else [8, 32, 40, 8], 0,
        _all_a1_sheet, f"LIST OF STUDENTS WHO SECURED A1 GRADE IN ALL SUBJECTS - CLASS {r}", rep["all_a1"], single)
    widths = [8, 40, 16, 10] if single else [8, 40, 16]
    add("ls", "G", "List of KVs achieving 100% result", widths, 0,
        _kv_list_sheet, f"List of KVs achieving 100% result in Class {r} ({ex})", rep["lists"]["100"], single)
    for letter, t in zip("HIJK", (60, 70, 80, 90)):
        add("ls", letter, f"List of KVs with pass % of {t}% & above", widths, 0,
            _kv_list_sheet, f"List of KVs with pass percentage of {t}% & above - {ex} (Class {r})", rep["lists"][str(t)], single)
    add("cm", "L", "Comparison of 3 years' result", [8, 40, 12, 12, 12], 2,
        _comparison_sheet, f"COMPARISON WITH LAST THREE YEARS - {ex} (Class {r})", rep["comparison"], region)
    add("cm", "M", "Number of KVs achieving 100% (3 years)", [8, 34, 12, 12, 12], 0,
        _count_100_sheet, f"NUMBER OF KVs WITH 100% PASS PERCENTAGE - {ex} (Class {r})", rep["comparison"], region, r)
    return out


def _both_100(report):
    return ("ls", "12 N", "KVs achieving 100% in both X & XII", [8, 40, 16], 0,
            lambda wb: _kv_list_sheet(wb, report["letterhead"], "12 N", [f"ANALYSIS OF CBSE RESULT : {report['academic_year']}",
                                      "LIST OF KVs WITH PASS PERCENTAGE 100 IN CLASS 10th & 12th BOTH"], report["both_100"]))


def _write_tables(report, plan, titles):
    """A workbook of the planned tables; the contents come first when there is more than one."""
    lh = report["letterhead"]
    wb = new_workbook()
    if len(plan) > 1:
        idx = index_sheet(wb, lh, titles, [(f"{code}: {line}", code) for _, code, line, *_ in plan])
        idx.signature(lh.get("signatories", []))
        idx.finish([8, 60, 12])
    for _, _, _, widths, freeze, make in plan:
        _sig(make(wb), lh, widths, freeze=freeze)
    return wb


def workbook_tables(report):
    classes = [rep for rep in report["classes"].values() if rep]
    plan = [t for rep in classes for t in _class_tables(report, rep, False)]
    if len(classes) == 2:
        plan.append(_both_100(report))
    return _write_tables(report, plan, [f"ANALYSIS OF CBSE RESULT (AISSE & AISSCE) : {report['academic_year']}", "CONSOLIDATED RESULT TABLES"])


# ---------------------------------------------------------------------------
# D/E, F/G — subject-wise workbooks
# ---------------------------------------------------------------------------

def _per_kv_sheet(wb, report, rep, s):
    """Table P: boys, girls and total of every KV in one subject."""
    lh = report["letterhead"]
    sh = Sheet(wb, s["code"], 18, lh, [f"ANALYSIS OF CBSE RESULT ({rep['exam']}) {report['academic_year']} : CLASS {rep['roman']}",
                                        f"SUBJECT-WISE RESULT ANALYSIS OF THE REGION - {s['label']}"],
               code=f"TABLE {rep['code']} P")
    sh.header([["Sl. No.", "Name of the KV", "B/G", "Total Appeared", "Total Passed", "Pass %"] + RF.GRADES +
               ["Total Grades", "N x W", "P.I."]])
    for r in s["kvs"]:
        sh.group([r["sl"], r["name"]], [[lab] + _subject_row(r["fig"][k]) for k, lab in BG], lead_left=(2,))
    sh.group([report["region_label"], None], [[lab] + _subject_row(s["total"][k]) for k, lab in BG], total=True, lead_block=True)
    _sig(sh, lh, [6, 30, 6, 10, 10, 9] + [7] * 9 + [9, 10, 9], freeze=3)


def _ranking_sheet(wb, report, rep, s, name=None):
    """Table Q: the KVs ranked by P.I. in one subject."""
    lh, single, pi = report["letterhead"], bool(name), s["total"]["T"]["pi"]        # alone in a file: also the difference to the region, as on screen
    sh = Sheet(wb, name or s["code"], 18 if single else 17, lh, [f"ANALYSIS OF CBSE RESULT ({rep['exam']}) {report['academic_year']} : CLASS {rep['roman']}",
                                               f"SUBJECT-WISE P.I. ANALYSIS OF THE REGION - {s['label']}"],
               code=f"TABLE {rep['code']} Q")
    sh.header([["Rank", "Name of the KV", "Total Appeared", "Total Passed", "Pass %"] + RF.GRADES +
               ["Total Grades", "N x W", "P.I."] + (["vs region"] if single else [])])
    for r in s["ranking"]:
        d = round(r["pi"] - pi, 2)
        sh.data([r["position"], r["name"]] + _subject_row(r["fig"]) + ([f"{d:+.2f}" if d else "0"] if single else []), left_cols=(2,),
                fills={18: "good" if d > 0 else "bad"} if single and d else None)
    sh.data([report["region_label"], None] + _subject_row(s["total"]["T"]), bold=True, fill=TOTAL_FILL)
    merge(sh.ws, sh.row - 1, 1, sh.row - 1, 2)
    sh.note("KVs are ranked by subject P.I. (equal P.I. share a rank).")
    _sig(sh, lh, [6, 30, 10, 10, 9] + [7] * 9 + [9, 10, 9] + ([10] if single else []), freeze=2)


def _subject_book(report, class_level, title, sheet):
    rep = report["classes"][class_level]
    if not rep:
        return None
    lh = report["letterhead"]
    wb = new_workbook()
    idx = index_sheet(wb, lh, [f"ANALYSIS OF CBSE RESULT ({rep['exam']}) {report['academic_year']} : CLASS {rep['roman']}",
                               f"{title} OF THE REGION - CLASS {rep['roman']}"],
                      [(s["subject"].upper(), s["code"]) for s in rep["subjects"]],
                      ncols=3, columns=("Sl. No.", "Subject Name", "Subject Code"))
    idx.signature(lh.get("signatories", []))
    idx.finish([8, 40, 14])
    for s in rep["subjects"]:
        sheet(wb, report, rep, s)
    return wb


def workbook_subjectwise(report, class_level):
    return _subject_book(report, class_level, "SUBJECT-WISE RESULT ANALYSIS", _per_kv_sheet)


def workbook_subject_pi(report, class_level):
    return _subject_book(report, class_level, "SUBJECT-WISE P.I. ANALYSIS", _ranking_sheet)


# ---------------------------------------------------------------------------
# One section of the page, one subject
# ---------------------------------------------------------------------------

SECTION_NAMES = {"ov": "Overall_Result", "gr": "Grade_wise_Result", "sb": "Subject_wise_Result", "bg": "Boys_and_Girls", "tp": "Toppers",
                 "a1": "All_A1_Students", "ls": "KVs_by_Pass_Percentage", "cm": "Three_Year_Comparison", "st": "Stream_wise_Result",
                 "stp": "Subject_Toppers"}


def workbook_section(report, class_level, section):
    """The tables of one section of the Result Reports page."""
    rep = report["classes"][class_level]
    if section == "stp":
        wb = new_workbook()
        _subject_toppers_sheet(wb, report["letterhead"], f"{rep['roman']} Subject Toppers",
                               [f"ANALYSIS OF CBSE RESULT ({rep['exam']}) {report['academic_year']}", f"CLASS {rep['roman']} Subject-wise toppers"], rep)
        return wb
    plan = [t for t in _class_tables(report, rep, True) if section in t[0].split()]
    if section == "ls" and all(report["classes"].values()):
        plan.append(_both_100(report))
    if not plan:
        raise ValueError("Unknown report section.")
    return _write_tables(report, plan, [f"ANALYSIS OF CBSE RESULT ({rep['exam']}) : {report['academic_year']}",
                                        f"{SECTION_NAMES[section].replace('_', ' ').upper()} : CLASS {rep['roman']}"])


def workbook_subject(report, class_level, code):
    """Tables P and Q of one subject."""
    rep = report["classes"][class_level]
    s = next((x for x in rep["subjects"] if x["code"] == code), None)
    if not s:
        raise ValueError("This subject has no candidates in the selected class and year.")
    wb = new_workbook()
    _ranking_sheet(wb, report, rep, s, name=f"{code} PI ranking")
    _per_kv_sheet(wb, report, rep, s)
    return s, wb


# ---------------------------------------------------------------------------
# Download entry points
# ---------------------------------------------------------------------------

def _out(report, wb, stem, fmt):
    """The workbook as Excel or PDF."""
    kvs = [k for rep in report["classes"].values() if rep for k in rep["kvs"]]
    region = report.get("region_name")
    return report_file(wb, stem, fmt, footer=f"{region + ' region · ' if region else ''}prepared on {report['generated_on']}",
                       names={k["name"]: f"KV {k['kv_code']}".strip() for k in kvs})


def section_file(report, class_level, section, fmt="xlsx", code=None):
    """(filename, bytes) of one section of the page; section "kvs" with a subject code: that subject in every KV."""
    rep = report["classes"].get(class_level)
    if not rep:
        raise ValueError("No data for this class in the selected year.")
    year, region = _stem(report)
    if section == "kvs":
        s, wb = workbook_subject(report, class_level, str(code))
        name = f"Subject_{re.sub('[^A-Za-z0-9]+', '_', s['subject']).strip('_')}_{s['code']}"
    else:
        wb, name = workbook_section(report, class_level, section), SECTION_NAMES.get(section)
    return _out(report, wb, f"{year}_{rep['roman']}_{name}_{region}", fmt)


REPORTS = ("overview", "analysis", "tables", "subject_X", "subject_XII", "pi_X", "pi_XII")       # A – G


def report_files(report, which, fmt="xlsx"):
    """(filename, bytes) of one of the reports A – G (which: a key of REPORTS); fmt: xlsx|pdf."""
    year, region = _stem(report)
    builders = [
        ("overview", f"A_{year}_Result_Analysis_Overview_{region}", lambda: workbook_overview(report)),
        ("analysis", f"B_{year}_RO_Level_Result_Analysis_{region}", lambda: workbook_analysis(report)),
        ("tables", f"C_{year}_Consolidated_Result_Tables_{region}", lambda: workbook_tables(report)),
        ("subject_X", f"D_{year}_X_Subject_wise_Analysis_{region}", lambda: workbook_subjectwise(report, "CLASS_X")),
        ("subject_XII", f"E_{year}_XII_Subject_wise_Analysis_{region}", lambda: workbook_subjectwise(report, "CLASS_XII")),
        ("pi_X", f"F_{year}_X_Subject_wise_PI_Analysis_{region}", lambda: workbook_subject_pi(report, "CLASS_X")),
        ("pi_XII", f"G_{year}_XII_Subject_wise_PI_Analysis_{region}", lambda: workbook_subject_pi(report, "CLASS_XII")),
    ]
    for key, stem, fn in builders:
        if key == which:
            wb = fn()
            if wb is None:
                raise ValueError("No data for this class in the selected year.")
            return _out(report, wb, stem, fmt)
    raise ValueError(f"Unknown report: {which}")
