"""
Excel workbooks of the Regional Office result-analysis set for one academic
year, written from core.ro_reports.build_year_report():

  A  Result analysis overview (Class X and XII per KV)
  B  RO-level result analysis (summary, KV-wise, subject toppers, streams)
  C  Consolidated result tables (10 A … 10 M, 12 A … 12 N)
  D/E  Subject-wise result analysis per KV — Class X / Class XII
  F/G  Subject-wise P.I. ranking of KVs — Class X / Class XII
"""
from core import result_figures as RF
from core.report_xlsx import (
    TOTAL_FILL,
    Sheet,
    fmt_num,
    index_sheet,
    merge,
    new_workbook,
    workbook_bytes,
    zip_bytes,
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


def _kv_list_sheet(wb, lh, code, titles, rows):
    sh = Sheet(wb, code, 3, lh, titles, code=f"TABLE {code}")
    sh.header([["Sl. No.", "Name of the KV", "State"]])
    if not rows:
        sh.full_row("NIL")
    for r in rows:
        sh.data([r["sl"], r["name"], r.get("state", "")], left_cols=(2,))
    return sh


def _toppers_sheet(wb, lh, code, titles, rows):
    sh = Sheet(wb, code, 5, lh, titles, code=f"TABLE {code}")
    sh.header([["Position", "Name of the KV", "Name of the student", "Marks Obtained", "Marks in %"]])
    if not rows:
        sh.full_row("NIL")
    for t in rows:
        sh.data([t["position"], t["kv"], f"{t['name']} [{t['roll_no']}]", t["total"], _f(t["pct"])], left_cols=(2, 3))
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

def _tables_plan(report):
    X, XII = report["classes"]["CLASS_X"], report["classes"]["CLASS_XII"]
    plan = []
    if X:
        plan += [("10 A", "Overall result analysis - X"), ("10 B", "Grade-wise analysis - X"),
                 ("10 C", "Subject-wise analysis - X"), ("10 D", "Number of students (Boys / Girls) - X"),
                 ("10 E", "List of toppers (≥ 90%) - X"), ("10 F", "List of students having all A1 grades - X"),
                 ("10 G", "List of KVs achieving 100% result - X")]
        plan += [(f"10 {c}", f"List of KVs with pass % of {t}% & above - X") for c, t in zip("HIJK", (60, 70, 80, 90))]
        plan += [("10 L", "Comparison of 3 years' result - X"), ("10 M", "Number of KVs achieving 100% (3 years) - X")]
    if XII:
        plan += [("12 A", "Overall result analysis - XII (all streams)")]
        plan += [(f"12 A{i}", f"Overall result analysis - XII {s}") for i, s in enumerate(RF.STREAMS, 1)]
        plan += [("12 B", "Grade-wise analysis - XII (all streams)")]
        plan += [(f"12 B{i}", f"Grade-wise analysis - XII {s}") for i, s in enumerate(RF.STREAMS, 1)]
        plan += [("12 C", "Subject-wise analysis - XII"), ("12 D", "Number of students (Boys / Girls) - XII")]
        plan += [(f"12 D{i}", f"Number of students (Boys / Girls) - XII {s}") for i, s in enumerate(RF.STREAMS, 1)]
        plan += [(f"12 E{i}", f"List of toppers (≥ 90%) - XII {s}") for i, s in enumerate(RF.STREAMS, 1)]
        plan += [("12 F", "List of students having all A1 grades - XII"), ("12 G", "List of KVs achieving 100% result - XII")]
        plan += [(f"12 {c}", f"List of KVs with pass % of {t}% & above - XII") for c, t in zip("HIJK", (60, 70, 80, 90))]
        plan += [("12 L", "Comparison of 3 years' result - XII"), ("12 M", "Number of KVs achieving 100% (3 years) - XII")]
        if X:
            plan += [("12 N", "KVs achieving 100% in both X & XII")]
    return plan


def workbook_tables(report):
    lh = dict(report["letterhead"])
    ay = report["academic_year"]
    region = report["region_label"]
    wb = new_workbook()
    plan = _tables_plan(report)
    idx = index_sheet(wb, lh, [f"ANALYSIS OF CBSE RESULT (AISSE & AISSCE) : {ay}", "CONSOLIDATED RESULT TABLES"],
                      [(f"{code}: {label}", code) for code, label in plan])
    idx.signature(lh.get("signatories", []))
    idx.finish([8, 60, 12])
    head = f"ANALYSIS OF CBSE RESULT : {ay}"

    for rep in (report["classes"]["CLASS_X"], report["classes"]["CLASS_XII"]):
        if not rep:
            continue
        c, r, ex = rep["code"], rep["roman"], rep["exam"]
        streams = rep["streams"]
        # A — overall result
        sh = _result_sheet(wb, lh, f"{c} A", [head, f"OVERALL RESULT OF THE REGION - {ex} : CLASS {r}" +
                                              (" ( ALL Stream )" if c == "12" else "")], rep["kvs"], rep["total"], region)
        _sig(sh, lh, RESULT_WIDTHS, freeze=5)
        for i, s in enumerate(streams, 1):
            sh = _result_sheet(wb, lh, f"{c} A{i}", [head, f"OVERALL RESULT OF THE REGION - {ex} : CLASS {r} ( {s['name'].upper()} Stream )"],
                               s["kvs"], s["total"], region)
            _sig(sh, lh, RESULT_WIDTHS, freeze=5)
        # B — grade-wise
        sh = _grade_sheet(wb, lh, f"{c} B", [head, f"GRADE-WISE RESULT OF THE REGION - {ex} : CLASS {r}"], rep["kvs"], rep["total"], region)
        _sig(sh, lh, GRADE_WIDTHS, freeze=3)
        for i, s in enumerate(streams, 1):
            sh = _grade_sheet(wb, lh, f"{c} B{i}", [head, f"GRADE-WISE RESULT OF THE REGION - {ex} : CLASS {r} ( {s['name'].upper()} Stream )"],
                              s["kvs"], s["total"], region)
            _sig(sh, lh, GRADE_WIDTHS, freeze=3)
        # C — subject-wise result of the region
        sh = Sheet(wb, f"{c} C", 18, lh, [head, f"SUBJECT-WISE RESULT ANALYSIS OF THE REGION - {ex} : CLASS {r}"], code=f"TABLE {c} C")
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
        _sig(sh, lh, SUBJECT_WIDTHS, freeze=3)
        # D — boys / girls statement
        sh = _bg_sheet(wb, lh, f"{c} D", [head, f"Statement of number of students appeared and passed (Boys/Girls) - Class {r}"],
                       rep["kvs"], rep["total"], region)
        _sig(sh, lh, [6, 30, 9, 9, 9, 9, 8, 9, 8, 9], freeze=2)
        for i, s in enumerate(streams, 1):
            sh = _bg_sheet(wb, lh, f"{c} D{i}", [head, f"Statement of number of students appeared & passed (Boys/Girls) - {r} {s['name'].upper()} stream"],
                           s["kvs"], s["total"], region)
            _sig(sh, lh, [6, 30, 9, 9, 9, 9, 8, 9, 8, 9], freeze=2)
        # E — toppers (≥ 90%)
        if c == "10":
            sh = _toppers_sheet(wb, lh, "10 E", [head, "LIST OF TOPPERS IN CBSE EXAM - Class X (>= 90% only)"], rep["toppers"])
            _sig(sh, lh, [9, 30, 40, 10, 10])
        else:
            for i, s in enumerate(RF.STREAMS, 1):
                sh = _toppers_sheet(wb, lh, f"12 E{i}", [head, f"LIST OF TOPPERS IN CBSE EXAM - Class XII {s.upper()} stream (>= 90% only)"],
                                    rep["toppers_by_stream"].get(s, []))
                _sig(sh, lh, [9, 30, 40, 10, 10])
        # F — all A1
        sh = Sheet(wb, f"{c} F", 4, lh, [head, f"LIST OF STUDENTS WHO SECURED A1 GRADE IN ALL SUBJECTS - CLASS {r}"], code=f"TABLE {c} F")
        sh.header([["Sl. No.", "Name of the KV", "Student Name", "Grade"]])
        if not rep["all_a1"]:
            sh.full_row("NIL")
        for a in rep["all_a1"]:
            sh.data([a["sl"], a["kv"], f"{a['name']} [{a['roll_no']}]", "A1"], left_cols=(2, 3))
        _sig(sh, lh, [8, 32, 40, 8])
        # G … K — lists by pass %
        sh = _kv_list_sheet(wb, lh, f"{c} G", [head, f"List of KVs achieving 100% result in Class {r} ({ex})"], rep["lists"]["100"])
        _sig(sh, lh, [8, 40, 16])
        for code, t in zip("HIJK", (60, 70, 80, 90)):
            sh = _kv_list_sheet(wb, lh, f"{c} {code}", [head, f"List of KVs with pass percentage of {t}% & above - {ex} (Class {r})"],
                                rep["lists"][str(t)])
            _sig(sh, lh, [8, 40, 16])
        # L — 3-year comparison
        cmp_ = rep["comparison"]
        sh = Sheet(wb, f"{c} L", 5, lh, [head, f"COMPARISON WITH LAST THREE YEARS - {ex} (Class {r})"], code=f"TABLE {c} L")
        sh.header([[("Sl. No.", 1, 2), ("Name of the KV", 1, 2), ("Pass %", 3, 1)], cmp_["years"]])
        for row in cmp_["rows"]:
            sh.data([row["sl"], row["name"]] + [_f(v) if v is not None else "-" for v in row["values"]], left_cols=(2,))
        sh.data([region, None] + [_f(v) if v is not None else "-" for v in cmp_["region"]], bold=True, fill=TOTAL_FILL)
        merge(sh.ws, sh.row - 1, 1, sh.row - 1, 2)
        sh.note("“-” : no data stored on this device for that year.")
        _sig(sh, lh, [8, 40, 12, 12, 12], freeze=2)
        # M — number of KVs with 100%
        sh = Sheet(wb, f"{c} M", 5, lh, [head, f"NUMBER OF KVs WITH 100% PASS PERCENTAGE - {ex} (Class {r})"], code=f"TABLE {c} M")
        sh.header([[("Sl. No.", 1, 3), ("Name of the Region", 1, 3), (f"Class {r}", 3, 1)],
                   [("No. of KVs with 100% pass %", 3, 1)], cmp_["years"]])
        sh.data([1, region] + [v if v is not None else "-" for v in cmp_["kvs_100"]], left_cols=(2,))
        sh.data([None, "KVs with data stored"] + cmp_["kvs_with_data"], left_cols=(2,), size=9)
        _sig(sh, lh, [8, 34, 12, 12, 12])

    if report["classes"]["CLASS_X"] and report["classes"]["CLASS_XII"]:
        sh = _kv_list_sheet(wb, lh, "12 N", [head, "LIST OF KVs WITH PASS PERCENTAGE 100 IN CLASS 10th & 12th BOTH"], report["both_100"])
        _sig(sh, lh, [8, 40, 16])
    return wb


# ---------------------------------------------------------------------------
# D/E, F/G — subject-wise workbooks
# ---------------------------------------------------------------------------

def workbook_subjectwise(report, class_level):
    rep = report["classes"][class_level]
    if not rep:
        return None
    lh = report["letterhead"]
    ay = report["academic_year"]
    wb = new_workbook()
    idx = index_sheet(wb, lh, [f"ANALYSIS OF CBSE RESULT ({rep['exam']}) {ay} : CLASS {rep['roman']}",
                               f"SUBJECT-WISE RESULT ANALYSIS OF THE REGION - CLASS {rep['roman']}"],
                      [(s["subject"].upper(), s["code"]) for s in rep["subjects"]],
                      ncols=3, columns=("Sl. No.", "Subject Name", "Subject Code"))
    idx.signature(lh.get("signatories", []))
    idx.finish([8, 40, 14])
    for s in rep["subjects"]:
        sh = Sheet(wb, s["code"], 18, lh, [f"ANALYSIS OF CBSE RESULT ({rep['exam']}) {ay} : CLASS {rep['roman']}",
                                            f"SUBJECT-WISE RESULT ANALYSIS OF THE REGION - {s['label']}"],
                   code=f"TABLE {rep['code']} P")
        sh.header([["Sl. No.", "Name of the KV", "B/G", "Total Appeared", "Total Passed", "Pass %"] + RF.GRADES +
                   ["Total Grades", "N x W", "P.I."]])
        for r in s["kvs"]:
            sh.group([r["sl"], r["name"]], [[lab] + _subject_row(r["fig"][k]) for k, lab in BG], lead_left=(2,))
        sh.group([report["region_label"], None], [[lab] + _subject_row(s["total"][k]) for k, lab in BG], total=True, lead_block=True)
        _sig(sh, lh, [6, 30, 6, 10, 10, 9] + [7] * 9 + [9, 10, 9], freeze=3)
    return wb


def workbook_subject_pi(report, class_level):
    rep = report["classes"][class_level]
    if not rep:
        return None
    lh = report["letterhead"]
    ay = report["academic_year"]
    wb = new_workbook()
    idx = index_sheet(wb, lh, [f"ANALYSIS OF CBSE RESULT ({rep['exam']}) {ay} : CLASS {rep['roman']}",
                               f"SUBJECT-WISE P.I. ANALYSIS OF THE REGION - CLASS {rep['roman']}"],
                      [(s["subject"].upper(), s["code"]) for s in rep["subjects"]],
                      ncols=3, columns=("Sl. No.", "Subject Name", "Subject Code"))
    idx.signature(lh.get("signatories", []))
    idx.finish([8, 40, 14])
    for s in rep["subjects"]:
        sh = Sheet(wb, s["code"], 17, lh, [f"ANALYSIS OF CBSE RESULT ({rep['exam']}) {ay} : CLASS {rep['roman']}",
                                            f"SUBJECT-WISE P.I. ANALYSIS OF THE REGION - {s['label']}"],
                   code=f"TABLE {rep['code']} Q")
        sh.header([["Rank", "Name of the KV", "Total Appeared", "Total Passed", "Pass %"] + RF.GRADES +
                   ["Total Grades", "N x W", "P.I."]])
        for r in s["ranking"]:
            sh.data([r["position"], r["name"]] + _subject_row(r["fig"]), left_cols=(2,))
        sh.data([report["region_label"], None] + _subject_row(s["total"]["T"]), bold=True, fill=TOTAL_FILL)
        merge(sh.ws, sh.row - 1, 1, sh.row - 1, 2)
        sh.note("KVs are ranked by subject P.I. (equal P.I. share a rank).")
        _sig(sh, lh, [6, 30, 10, 10, 9] + [7] * 9 + [9, 10, 9], freeze=2)
    return wb


# ---------------------------------------------------------------------------
# Download entry point
# ---------------------------------------------------------------------------

def report_files(report, which="all"):
    """Returns (filename, bytes). which: overview|analysis|tables|subject_X|subject_XII|pi_X|pi_XII|all."""
    year, region = _stem(report)
    builders = [
        ("overview", f"A_{year}_Result_Analysis_Overview_{region}.xlsx", lambda: workbook_overview(report)),
        ("analysis", f"B_{year}_RO_Level_Result_Analysis_{region}.xlsx", lambda: workbook_analysis(report)),
        ("tables", f"C_{year}_Consolidated_Result_Tables_{region}.xlsx", lambda: workbook_tables(report)),
        ("subject_X", f"D_{year}_X_Subject_wise_Analysis_{region}.xlsx", lambda: workbook_subjectwise(report, "CLASS_X")),
        ("subject_XII", f"E_{year}_XII_Subject_wise_Analysis_{region}.xlsx", lambda: workbook_subjectwise(report, "CLASS_XII")),
        ("pi_X", f"F_{year}_X_Subject_wise_PI_Analysis_{region}.xlsx", lambda: workbook_subject_pi(report, "CLASS_X")),
        ("pi_XII", f"G_{year}_XII_Subject_wise_PI_Analysis_{region}.xlsx", lambda: workbook_subject_pi(report, "CLASS_XII")),
    ]
    if which != "all":
        for key, name, fn in builders:
            if key == which:
                wb = fn()
                if wb is None:
                    raise ValueError("No data for this class in the selected year.")
                return name, workbook_bytes(wb)
        raise ValueError(f"Unknown report: {which}")
    files = []
    for key, name, fn in builders:
        wb = fn()
        if wb is not None:
            files.append((name, workbook_bytes(wb)))
    return f"{year}_Result_Analysis_{region}.zip", zip_bytes(files)
