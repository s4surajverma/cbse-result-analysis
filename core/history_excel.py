"""
Excel reports of the historical (multi-year) comparisons:

  kv_workbook  — one KV, one class, 2–5 academic years (core/historical.py)
  ro_workbook  — one Regional Office, one class, 2–5 academic years (core/ro_history.py)

Both use the report styling of core/report_xlsx.py.
"""
import datetime

from core import result_figures as RF
from core.report_xlsx import Sheet, fmt_num, index_sheet, merge, new_workbook, report_file

BG = (("B", "B"), ("G", "G"), ("T", "Tot"))
BAND_HEAD = ["33% to 44.9%", "45% to 59.9%", "60% to 74.9%", "75% to 89.9%", "90% & above"]
TREND = {"rising": "Rising", "falling": "Falling", "mixed": "Mixed", "flat": "Unchanged", "n/a": "—"}


def _f(v):
    return fmt_num(v)


def _d(v):
    if v is None:
        return "—"
    v = fmt_num(v)
    return f"+{v}" if v > 0 else str(v)


def _delta_fill(v, invert=False):
    if v is None or v == 0:
        return None
    return "good" if (v > 0) != invert else "bad"


def _result_row(f):
    if not f or not f.get("registered"):
        return ["NIL"]
    return [f["appeared"], f["passed"], f["comp"], f["fail"], _f(f["pass_pct"])] + [f["bands"][b] for b in RF.BANDS] + [_f(f["pi"])]


def _grade_row(f):
    if not f or not f.get("registered"):
        return ["NIL"]
    return [f["appeared"], f["passed"], _f(f["pass_pct"])] + [f["grades"][g] for g in RF.GRADES] + [_f(f["pi"])]


def _subject_row(f):
    if not f or not f.get("registered"):
        return ["NIL"]
    return [f["appeared"], f["passed"], _f(f["pass_pct"])] + [f["grades"][g] for g in RF.GRADES] + \
        [f["entries"], _f(f["nxw"]), _f(f["pi"])]


def _sig(sh, lh, widths, freeze=0):
    sh.signature(lh.get("signatories", []))
    sh.finish(widths, freeze_cols=freeze)


def _overview_sheet(wb, lh, title, labels, overview, head):
    ncol = 1 + len(labels) + 3
    sh = Sheet(wb, "Overview", ncol, lh, [head, title])
    sh.header([["Measure"] + labels + [f"Δ vs {labels[-2]}", f"Δ vs {labels[0]}", "Trend"]])
    for m in overview:
        pct = m["kind"] == "pct"
        vals = [(_f(v) if v is not None else "—") for v in m["values"]]
        inv = m.get("invert") or m["key"] in ("comp", "er", "er_rate", "fail")
        neutral = m["key"] in ("registered", "appeared")
        sh.data([m["label"] + (" (%)" if pct else "")] + vals + [_d(m["d_prev"]), _d(m["d_first"]), TREND.get(m["trend"], "—")],
                left_cols=(1,), fills=None if neutral else {len(labels) + 2: _delta_fill(m["d_prev"], inv),
                                                            len(labels) + 3: _delta_fill(m["d_first"], inv)})
    _sig(sh, lh, [36] + [11] * len(labels) + [12, 12, 11], freeze=1)


# ---------------------------------------------------------------------------
# KV historical comparison
# ---------------------------------------------------------------------------

def kv_workbook(c, kv_name, class_label, calc_mode="main_5", region="", fmt="xlsx"):
    labels = c["labels"]
    years = c["years"]
    span = f"{labels[0]} – {labels[-1]}"
    lh = {"org": "KENDRIYA VIDYALAYA SANGATHAN", "office": str(kv_name or "").upper(),
          "address": f"Regional Office {region}" if region else "",
          "signatories": ["Examination In-charge", "Principal"]}
    head = f"HISTORICAL COMPARISON OF CBSE RESULTS : {class_label.upper()} : {span}"
    mode = "Main 5 subjects" if calc_mode == "main_5" else "Best 5 subjects"
    wb = new_workbook()
    plan = [("Overview of results by year", "Overview"), ("Year-wise result (Boys / Girls / Total)", "Year-wise Result"),
            ("Grade-wise result", "Grade-wise"), ("Students appeared and passed (Boys / Girls)", "Boys-Girls"),
            ("Subject-wise P.I. by year", "Subject PI"), ("Subject-wise pass % by year", "Subject Pass %"),
            ("Subject-wise failures by year", "Subject Failures"), ("Subject-wise detail", "Subject Detail")]
    plan += [(f"Subject-wise result {y}", f"Subjects {y}") for y in labels]
    if c.get("stream_bgt"):
        plan.append(("Stream-wise comparison", "Streams"))
    plan += [("Top 10 of each year", "Toppers"), ("Observations and focus areas", "Observations")]
    idx = index_sheet(wb, lh, [head, f"{mode} · each academic year is an independent cohort"], plan)
    idx.signature(lh["signatories"])
    idx.finish([8, 52, 22])

    _overview_sheet(wb, lh, "OVERVIEW OF RESULTS BY YEAR", labels, c["overview"], head)

    sh = Sheet(wb, "Year-wise Result", 13, lh, [head, "YEAR-WISE RESULT (BOYS / GIRLS / TOTAL)"])
    sh.header([[("Year", 1, 2), ("B/G", 1, 2), ("No. of students", 4, 1), ("Pass %", 1, 2),
                ("Number of passed students securing", 5, 1), ("P.I.", 1, 2)],
               ["Appeared", "Passed", "Compartment", "Failed"] + BAND_HEAD])
    for y in years:
        sh.group([y["exam_year"]], [[lab] + _result_row(y["bgt"][k]) for k, lab in BG])
    sh.note("Pass % = passed ÷ appeared. Marks bands count passed students by main-5 percentage. P.I. = N×W ÷ (main-5 grades × 8) × 100.")
    _sig(sh, lh, [9, 6, 10, 9, 12, 8, 9, 11, 11, 11, 11, 11, 9], freeze=2)

    sh = Sheet(wb, "Grade-wise", 15, lh, [head, "GRADE-WISE RESULT (MAIN-5 SUBJECT GRADES)"])
    sh.header([["Year", "B/G", "Total Appeared", "Total Qualified", "Pass %"] + RF.GRADES + ["P.I."]])
    for y in years:
        sh.group([y["exam_year"]], [[lab] + _grade_row(y["bgt"][k]) for k, lab in BG])
    _sig(sh, lh, [9, 6, 10, 10, 9] + [7] * 9 + [9], freeze=2)

    sh = Sheet(wb, "Boys-Girls", 11, lh, [head, "STUDENTS APPEARED AND PASSED (BOYS / GIRLS)"])
    sh.header([[("Year", 1, 2), ("Appeared", 3, 1), ("Passed", 5, 1), ("P.I.", 2, 1)],
               ["Boys", "Girls", "Total", "Boys", "%", "Girls", "%", "Total", "Boys", "Girls"]])
    for y in years:
        o = y["bgt"]
        sh.data([y["exam_year"], o["B"]["appeared"], o["G"]["appeared"], o["T"]["appeared"], o["B"]["passed"],
                 _f(o["B"]["pass_pct"]) if o["B"]["appeared"] else "-", o["G"]["passed"],
                 _f(o["G"]["pass_pct"]) if o["G"]["appeared"] else "-", o["T"]["passed"],
                 _f(o["B"]["pi"]) if o["B"]["appeared"] else "-", _f(o["G"]["pi"]) if o["G"]["appeared"] else "-"])
    _sig(sh, lh, [9] + [10] * 10, freeze=1)

    def matrix(name, title, value, extra_delta=True, invert=False):
        ncol = 2 + len(labels) + (3 if extra_delta else 0)
        s = Sheet(wb, name, ncol, lh, [head, title])
        s.header([["Subject", "Code"] + labels + ([f"Δ vs {labels[-2]}", "Status", "Trend"] if extra_delta else [])])
        for sub in c["subjects"]:
            vals = [value(p) if p else "—" for p in sub["per_year"]]
            row = [sub["name"], sub["code"]] + vals
            fills = None
            if extra_delta:
                d = sub["d_pi"] if name == "Subject PI" else sub["d_pass"]
                row += [_d(d), sub["status"].capitalize() if name == "Subject PI" and sub["status"] != "n/a" else "—",
                        TREND.get(sub["trend"] if name == "Subject PI" else _trend_of(vals), "—")]
                fills = {len(labels) + 3: _delta_fill(d, invert)}
            s.data(row, left_cols=(1,), fills=fills)
        s.note("“—” = subject not offered or no candidates that year." +
               (" Grouped lines combine related subject codes." if c.get("grouped") else ""))
        _sig(s, lh, [34, 14] + [10] * len(labels) + ([11, 11, 11] if extra_delta else []), freeze=2)

    matrix("Subject PI", "SUBJECT-WISE P.I. BY YEAR", lambda p: _f(p["pi"]))
    matrix("Subject Pass %", "SUBJECT-WISE PASS % BY YEAR", lambda p: _f(p["pass_pct"]))
    matrix("Subject Failures", "SUBJECT-WISE FAILURES BY YEAR (failure rate %)",
           lambda p: f"{p['fail']} ({_f(p['fail_rate'])}%)", extra_delta=False)

    # Subject detail — one block per subject
    ncol = 1 + len(labels)
    sh = Sheet(wb, "Subject Detail", ncol, lh, [head, "SUBJECT-WISE DETAIL BY YEAR"])
    measures = [("appeared", "Appeared"), ("boys_app", "  Boys appeared"), ("girls_app", "  Girls appeared"),
                ("passed", "Passed"), ("pass_pct", "Pass %"), ("fail", "Failures"), ("fail_rate", "Failure rate %"),
                ("pi", "P.I."), ("boys_pi", "  P.I. — Boys"), ("girls_pi", "  P.I. — Girls"), ("avg_marks", "Average marks"),
                ("max_marks", "Highest marks"), ("a1", "A1 grades"), ("n90", "Marks ≥ 90")]
    for sub in c["subjects"]:
        sh.full_row(f"{sub['name']}  [{sub['code']}]", fill="subhead", left=True)
        sh.header([["Measure"] + labels], fill="subhead")
        for key, label in measures:
            sh.data([label] + [(_f(p.get(key)) if p else "—") for p in sub["per_year"]], left_cols=(1,))
        for g in RF.GRADES:
            sh.data([f"Grade {g}"] + [(p["grades"][g] if p else "—") for p in sub["per_year"]], left_cols=(1,), size=9)
        sh.data(["Subject topper(s)"] + [(f"{p['toppers']['marks']} — " + "; ".join(p["toppers"]["names"])
                                         if p and p["toppers"]["names"] else "—") for p in sub["per_year"]], left_cols=tuple(range(1, ncol + 1)), size=9)
        sh.blank()
    sh.header_rows = None
    _sig(sh, lh, [30] + [24] * len(labels))

    for sy in c["subject_years"]:
        s = Sheet(wb, f"Subjects {sy['exam_year']}", 18, lh, [head, f"SUBJECT-WISE RESULT : {sy['exam_year']}"])
        s.header([["Sl. No.", "Subject", "B/G", "Total Appeared", "Total Passed", "Pass %"] + RF.GRADES +
                  ["Total Grades", "N x W", "P.I."]])
        for i, row in enumerate(sy["rows"], 1):
            s.group([i, f"{row['name']} [{', '.join(row['codes'])}]"], [[lab] + _subject_row(row["bg"][k]) for k, lab in BG], lead_left=(2,))
        _sig(s, lh, [6, 34, 6, 10, 10, 9] + [7] * 9 + [9, 10, 9], freeze=3)

    if c.get("stream_bgt"):
        s = Sheet(wb, "Streams", 15, lh, [head, "STREAM-WISE COMPARISON"])
        s.header([[("Stream", 1, 2), ("Year", 1, 2), ("No. of students", 4, 1), ("Pass %", 1, 2),
                   ("Number of passed students securing", 5, 1), ("P.I.", 1, 2), ("P.I. Boys", 1, 2), ("P.I. Girls", 1, 2)],
                  ["Appeared", "Passed", "Comp", "Failed"] + BAND_HEAD])
        for st in c["stream_bgt"]:
            first = s.row
            for lab, p in zip(labels, st["per_year"]):
                if p and p["T"]["registered"]:
                    s.data([st["name"] if s.row == first else None, lab] + _result_row(p["T"]) +
                           [_f(p["B"]["pi"]) if p["B"]["appeared"] else "-", _f(p["G"]["pi"]) if p["G"]["appeared"] else "-"], left_cols=(1,))
                else:
                    s.data([st["name"] if s.row == first else None, lab, "No candidates"], left_cols=(1,))
            s.merge_down((1,), first, len(labels))
        _sig(s, lh, [14, 8, 10, 9, 9, 9, 9, 11, 11, 11, 11, 11, 9, 9, 9], freeze=2)

    s = Sheet(wb, "Toppers", 5, lh, [head, "TOP 10 OF EACH YEAR (MAIN 5 SUBJECTS)"])
    s.header([["Year", "Position", "Name of the student", "Marks", "%"]])
    for y in reversed(years):
        first = s.row
        rows = y.get("toppers") or []
        for t in rows:
            s.data([y["exam_year"] if s.row == first else None, t["position"], f"{t['name']} [{t['roll_no']}]", t["total"], _f(t["pct"])], left_cols=(3,))
        if not rows:
            s.data([y["exam_year"], "—"])
        s.merge_down((1,), first, max(1, len(rows)))
    _sig(s, lh, [9, 9, 40, 9, 9], freeze=1)

    s = Sheet(wb, "Observations", 2, lh, [head, "OBSERVATIONS AND SUGGESTED FOCUS AREAS"])
    s.header([["Sl.", "Observation (from the data)"]])
    for i, o in enumerate(c["observations"], 1):
        s.data([i, o], left_cols=(2,))
    s.blank()
    s.header([["Sl.", "Suggested focus area (rule-based interpretation)"]])
    for i, f in enumerate(c["focus"], 1):
        s.data([i, f"{f['subject']}: " + "; ".join(f["reasons"])], left_cols=(2,))
    if not c["focus"]:
        s.data(["—", "No subject meets the focus rules for the latest year."], left_cols=(2,))
    s.note(f"Focus rules (subjects with at least {c['thresholds']['min_n']} candidates): latest PI ≥ {c['thresholds']['gap']:g} points below the KV PI "
           f"and lower than the previous year; failure rate ≥ {c['thresholds']['fail']:g}%; or PI falling in every consecutive year (3+ years).")
    s.header_rows = None
    _sig(s, lh, [6, 120])
    safe = "".join(ch if ch.isalnum() else "_" for ch in str(kv_name or "KV"))[:40].strip("_") or "KV"
    return report_file(wb, f"Historical_Comparison_{safe}_{class_label.replace(' ', '_')}_{labels[0]}-{labels[-1]}", fmt,
                       footer=f"{str(kv_name or '').upper() + ' · ' if kv_name else ''}prepared on {datetime.date.today():%d-%m-%Y}")


def _trend_of(vals):
    from core.historical import _trend
    nums = []
    for v in vals:
        try:
            nums.append(float(v))
        except (TypeError, ValueError):
            nums.append(None)
    return _trend(nums)


# ---------------------------------------------------------------------------
# Regional Office historical comparison
# ---------------------------------------------------------------------------

def ro_workbook(h, letterhead=None, fmt="xlsx"):
    labels = h["labels"]
    lh = dict(letterhead or {})
    lh.setdefault("org", "KENDRIYA VIDYALAYA SANGATHAN")
    lh.setdefault("office", f"REGIONAL OFFICE {h['region_name'].upper()}".strip())
    lh.setdefault("signatories", ["Assistant Commissioner", "Deputy Commissioner"])
    span = f"{labels[0]} – {labels[-1]}"
    head = f"HISTORICAL COMPARISON OF CBSE RESULTS : {h['class_label'].upper()} : {span}"
    wb = new_workbook()
    plan = [("Overview of regional results by year", "Overview"), ("Regional result by year (Boys / Girls / Total)", "Region Year-wise"),
            ("Grade-wise result of the region by year", "Region Grade-wise"), ("KV-wise pass % by year", "KV Pass %"),
            ("KV-wise P.I. and rank by year", "KV PI & Rank"), ("Subject-wise regional P.I. by year", "Subject PI"),
            ("Subject-wise regional pass % by year", "Subject Pass %")]
    if h["streams"]:
        plan.append(("Stream-wise comparison", "Streams"))
    plan.append(("Observations", "Observations"))
    idx = index_sheet(wb, lh, [head, "Each academic year is analysed independently; coverage may differ between years"], plan)
    idx.signature(lh["signatories"])
    idx.finish([8, 52, 22])

    _overview_sheet(wb, lh, "OVERVIEW OF REGIONAL RESULTS BY YEAR", labels, h["overview"], head)

    sh = Sheet(wb, "Region Year-wise", 14, lh, [head, "REGIONAL RESULT BY YEAR (BOYS / GIRLS / TOTAL)"])
    sh.header([[("Year", 1, 2), ("KVs", 1, 2), ("B/G", 1, 2), ("No. of students", 4, 1), ("Pass %", 1, 2),
                ("Number of passed students securing", 5, 1), ("P.I.", 1, 2)],
               ["Appeared", "Passed", "Compartment", "Failed"] + BAND_HEAD])
    for p in h["years"]:
        sh.group([p["exam_year"], p["kvs"]], [[lab] + _result_row(p["region"][k]) for k, lab in BG])
    _sig(sh, lh, [9, 7, 6, 10, 9, 12, 8, 9, 11, 11, 11, 11, 11, 9], freeze=3)

    sh = Sheet(wb, "Region Grade-wise", 15, lh, [head, "GRADE-WISE RESULT OF THE REGION BY YEAR (MAIN-5 GRADES)"])
    sh.header([["Year", "B/G", "Total Appeared", "Total Qualified", "Pass %"] + RF.GRADES + ["P.I."]])
    for p in h["years"]:
        sh.group([p["exam_year"]], [[lab] + _grade_row(p["region"][k]) for k, lab in BG])
    _sig(sh, lh, [9, 6, 10, 10, 9] + [7] * 9 + [9], freeze=2)

    def kv_matrix(name, title, value, dkey, extra=()):
        ncol = 3 + len(labels) + 2
        s = Sheet(wb, name, ncol, lh, [head, title])
        s.header([["Sl.", "Name of the KV", "School Code"] + labels + [f"Δ vs {labels[-2]}", "Trend"]])
        for i, r in enumerate(h["kv_rows"], 1):
            d = r[dkey]
            s.data([i, r["name"], r["kv_code"]] + [value(c) if c else "-" for c in r["cells"]] + [_d(d), TREND.get(r["trend"], "—")],
                   left_cols=(2,), fills={3 + len(labels) + 1: _delta_fill(d)})
        s.data([h["region_label"], None, None] + [(_f(p["region"]["T"]["pass_pct" if name == "KV Pass %" else "pi"]) if p["kvs"] else "-")
                                                  for p in h["years"]] + ["", ""], bold=True, fill="total")
        merge(s.ws, s.row - 1, 1, s.row - 1, 3)
        s.note("“-” : no data stored for that KV and year." + (" " + extra[0] if extra else ""))
        _sig(s, lh, [6, 34, 10] + [11] * len(labels) + [11, 11], freeze=3)

    kv_matrix("KV Pass %", "KV-WISE PASS % BY YEAR", lambda c: _f(c["pass_pct"]), "d_pass")
    kv_matrix("KV PI & Rank", "KV-WISE P.I. (RANK IN REGION) BY YEAR", lambda c: f"{_f(c['pi'])} ({c['rank']}/{c['of']})", "d_pi",
              ("Rank = position by P.I. among KVs with data that year (equal P.I. share a rank).",))

    def subj_matrix(name, title, key):
        ncol = 2 + len(labels) + 2
        s = Sheet(wb, name, ncol, lh, [head, title])
        s.header([["Subject", "Code"] + labels + [f"Δ vs {labels[-2]}", "Trend"]])
        for sub in h["subjects"]:
            vals = [f"{_f(f[key])} ({f['appeared']})" if f else "—" for f in sub["figs"]]
            d = sub["d_pi"] if key == "pi" else sub["d_pass"]
            s.data([sub["name"], sub["code"]] + vals + [_d(d), TREND.get(sub["trend"], "—") if key == "pi" else "—"],
                   left_cols=(1,), fills={2 + len(labels) + 1: _delta_fill(d)})
        s.note("Figures in brackets: candidates appeared in the region." +
               (" Grouped lines combine related subject codes." if h.get("grouped") else ""))
        _sig(s, lh, [34, 14] + [14] * len(labels) + [11, 11], freeze=2)

    subj_matrix("Subject PI", "SUBJECT-WISE REGIONAL P.I. BY YEAR", "pi")
    subj_matrix("Subject Pass %", "SUBJECT-WISE REGIONAL PASS % BY YEAR", "pass_pct")

    if h["streams"]:
        s = Sheet(wb, "Streams", 14, lh, [head, "STREAM-WISE COMPARISON OF THE REGION"])
        s.header([[("Stream", 1, 2), ("Year", 1, 2), ("KVs", 1, 2), ("No. of students", 4, 1), ("Pass %", 1, 2),
                   ("Number of passed students securing", 5, 1), ("P.I.", 1, 2)],
                  ["Appeared", "Passed", "Comp", "Failed"] + BAND_HEAD])
        for st in h["streams"]:
            first = s.row
            for lab, cell in zip(labels, st["cells"]):
                s.data([st["name"] if s.row == first else None, lab] + ([cell["kvs"]] + _result_row(cell["T"]) if cell else ["-", "No candidates"]),
                       left_cols=(1,))
            s.merge_down((1,), first, len(labels))
        _sig(s, lh, [14, 8, 7, 10, 9, 9, 9, 9, 11, 11, 11, 11, 11, 9], freeze=2)

    s = Sheet(wb, "Observations", 2, lh, [head, "OBSERVATIONS"])
    s.header([["Sl.", "Observation (from the data)"]])
    for i, o in enumerate(h["observations"], 1):
        s.data([i, o], left_cols=(2,))
    if h["review"]:
        s.blank()
        s.header([["Sl.", "Patterns that may warrant academic review"]])
        for i, o in enumerate(h["review"], 1):
            s.data([i, o], left_cols=(2,))
    s.header_rows = None
    _sig(s, lh, [6, 120])
    region = (h["region_name"] or "REGION").upper().replace(" ", "_")
    return report_file(wb, f"RO_{region}_Historical_Comparison_{h['class_label'].replace(' ', '_')}_{labels[0]}-{labels[-1]}", fmt,
                       footer=f"{h['region_name'] + ' region · ' if h['region_name'] else ''}prepared on {datetime.date.today():%d-%m-%Y}",
                       names={r["name"]: f"KV {r['kv_code']}" for r in h["kv_rows"]})
